"""Audio delivery: local files straight off disk, YouTube through a range proxy.

Security note: this endpoint only ever fetches URLs that yt-dlp resolved for a
validated YouTube id, and only serves local paths that are in the library
index. Clients can't make Pulsar fetch arbitrary URLs or read arbitrary files.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from starlette.background import BackgroundTask

from .. import covers, pc, webfetch
from ..cache import DownloadError
from ..cache import mime_for as cache_mime
from ..models import Track, source_of
from ..plugins import PluginError
from ..sources import local
from ..sources.youtube import SourceError

log = logging.getLogger("pulsar.stream")
router = APIRouter()

CHUNK = 4 * 1024 * 1024  # serve YouTube audio in 4 MB slices; browsers ask for more as needed
RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


@router.get("/api/stream/{track_id}")
async def stream(track_id: str, request: Request):
    app = request.app.state
    if track_id.startswith("local:"):
        path = app.db.local_path(track_id)
        if not path:
            raise HTTPException(404, "Not in your library")
        return FileResponse(path, media_type=local.mime_for(path))

    # Downloaded songs play from disk, whatever service they came from.
    saved = app.downloads.path_for(track_id)
    if saved:
        return FileResponse(saved, media_type=cache_mime(saved))

    if track_id.startswith("yt:"):
        if other := app.tidy.standing.get(track_id):
            try:
                return await _other_copy(request, other)
            except HTTPException:
                app.tidy.standing.pop(track_id, None)  # that one stopped working too: start over
                if _from_later(request):
                    raise
        try:
            return await _youtube(request, track_id)
        except HTTPException as e:
            if e.status_code != 502 or _from_later(request):  # halfway a song, another copy would be at another spot
                raise
            t = _known_track(app, track_id)
            app.tidy.note_dead(track_id, str(e.detail))
            if not pc.load(app.settings.data_dir).get("stand_in", True):
                raise
            other = await app.tidy.stand_in(t)
            if not other:
                if await app.spotify_playback.take_over(t):
                    app.tidy.changed({"type": "stand-in", "title": t.title, "where": "Spotify"})
                raise
        return await _other_copy(request, other)
    if track_id.startswith("sc:") and track_id[3:].isdigit():
        track = _known_track(app, track_id)
        try:
            path = await app.downloads.ensure(track)
        except DownloadError as e:
            raise HTTPException(502, str(e))
        return FileResponse(path, media_type=cache_mime(path))
    if track_id.startswith("pod:"):
        return await _episode(request, track_id)
    if track_id.startswith("plug:"):
        try:
            got = await app.plugins.where(track_id)
        except PluginError as e:
            raise HTTPException(502, str(e))
        if not isinstance(got, str):
            return FileResponse(got, media_type=local.mime_for(got))
        return await _elsewhere(request, got)
    raise HTTPException(400, "Unknown track source")


def _from_later(request: Request) -> bool:
    """The browser asks for a part after the beginning."""
    m = RANGE_RE.fullmatch((request.headers.get("range") or "").strip())
    return bool(m and int(m.group(1) or 1) > 0)


async def _episode(request: Request, track_id: str):
    """A podcast episode, from the address its show's feed gave."""
    app = request.app.state
    url = app.podcasts.audio(track_id)
    if not url:
        raise HTTPException(404, "That episode isn't in its show's feed anymore")
    return await _elsewhere(request, url)


async def _elsewhere(request: Request, url: str):
    """Audio from an address outside Pulsar (a show's feed, a plugin): only ever public ones."""
    app = request.app.state
    wanted = _clamp_range(request.headers.get("range"))
    try:
        r = await webfetch.get(app.http, url, {"Accept-Encoding": "identity", **({"Range": wanted} if wanted else {})})
    except (httpx.HTTPError, webfetch.NotPublic):
        raise HTTPException(502, "The site it comes from isn't answering right now")
    if r.status_code >= 400:
        await r.aclose()
        raise HTTPException(502, f"The site it comes from answered {r.status_code}")
    kind = (r.headers.get("content-type") or "").split(";")[0]
    headers = {"Cache-Control": "no-store", **({"Accept-Ranges": "bytes"} if r.status_code == 206 or r.headers.get("accept-ranges") == "bytes" else {})}
    for h in ("Content-Length", "Content-Range"):
        if h.lower() in r.headers:
            headers[h] = r.headers[h.lower()]
    return StreamingResponse(r.aiter_raw(), status_code=r.status_code, media_type=kind if kind.startswith("audio/") else "audio/mpeg",
                             headers=headers, background=BackgroundTask(r.aclose))


async def _youtube(request: Request, track_id: str):
    if getattr(request.app.state.youtube, "download_mode", False):
        return await _via_download(request, track_id)
    return await _proxy_youtube(request, track_id)


async def _other_copy(request: Request, t: Track):
    """The same song from somewhere else, under the name of the one that wouldn't start (tidy.py)."""
    app = request.app.state
    if t.id.startswith("local:"):
        path = app.db.local_path(t.id)
        if not path:
            raise HTTPException(502, "That file isn't there anymore")
        return FileResponse(path, media_type=local.mime_for(path))
    if t.id.startswith("yt:"):
        return await _youtube(request, t.id)
    try:
        path = await app.downloads.ensure(t)
    except DownloadError as e:
        raise HTTPException(502, str(e))
    return FileResponse(path, media_type=cache_mime(path))


async def _via_download(request: Request, track_id: str):
    """Play through yt-dlp's downloader, starting as soon as the first bytes arrive."""
    app = request.app.state
    track = _known_track(app, track_id)

    async def register():  # files it under downloads (temporary) once it's complete
        try:
            await app.downloads.ensure(track)
            how, words = "ok", ""
        except DownloadError as e:
            how, words = "bad", str(e)
        if track.source == "youtube":
            app.health.note(how, words)
    asyncio.get_running_loop().create_task(register())

    path, task = await app.downloads.growing(track)
    seeking = _from_later(request) or request.query_params.get("whole") == "1"  # the player wants to jump around
    if path is None or task.done() or seeking:
        # finished already, failed, or the browser wants a later part: use the whole file
        try:
            path = await app.downloads.ensure(track)
        except DownloadError as e:
            raise HTTPException(502, str(e))
        return FileResponse(path, media_type=cache_mime(path))
    return StreamingResponse(_follow(path, task), media_type=cache_mime(path), headers={"Cache-Control": "no-store"})


async def _follow(path: str, task: asyncio.Task):
    """Send a file that's still being written, waiting for more until the download ends."""
    with open(path, "rb") as f:
        while True:
            chunk = f.read(256 * 1024)
            if chunk:
                yield chunk
                continue
            if task.done():
                if not task.cancelled() and task.exception() is None:
                    rest = f.read()
                    if rest:
                        yield rest
                return
            await asyncio.sleep(0.05)


MODE_FILE = "youtube_mode.json"
MODE_DAYS = 3  # after that, try the direct stream again (YouTube changes often)


def remember_download_mode(data_dir) -> None:
    """Skip the doomed direct attempt next launch too (it costs seconds per first song)."""
    try:
        with open(os.path.join(data_dir, MODE_FILE), "w") as f:
            json.dump({"download_mode": True, "since": time.time()}, f)
    except OSError:
        pass


def recall_download_mode(data_dir) -> bool:
    try:
        with open(os.path.join(data_dir, MODE_FILE)) as f:
            d = json.load(f)
        return bool(d.get("download_mode")) and time.time() - float(d.get("since", 0)) < MODE_DAYS * 86400
    except (OSError, ValueError):
        return False


def _known_track(app, track_id: str) -> Track:
    """Full details if the song is queued, otherwise just enough to fetch it."""
    for t in app.player.queue:
        if t.id == track_id:
            return t
    return Track(id=track_id, source=source_of(track_id), title=track_id)


async def _proxy_youtube(request: Request, track_id: str):
    yt = request.app.state.youtube
    http: httpx.AsyncClient = request.app.state.http
    upstream_range = _clamp_range(request.headers.get("range"))

    for attempt in (1, 2):
        try:
            small = request.query_params.get("small")
            s = await yt.resolve(track_id, force=attempt == 2, **({"small": small} if small in ("aac", "opus") else {}))
        except SourceError as e:
            raise HTTPException(502, str(e))
        headers = dict(s.headers)
        if upstream_range:
            headers["Range"] = upstream_range
        try:
            upstream = await http.send(http.build_request("GET", s.url, headers=headers), stream=True)
        except httpx.HTTPError as e:  # it didn't answer, or broke off
            yt.forget(track_id)
            if attempt == 1 and not isinstance(e, httpx.TimeoutException):  # that took long enough already
                continue
            log.info("No sound from YouTube for %s: %s", track_id, e.__class__.__name__)
            raise HTTPException(502, "YouTube's sound didn't arrive")
        if upstream.status_code in (403, 410) and attempt == 1:
            # The link expired or got blocked: throw it away and resolve a fresh one.
            await upstream.aclose()
            yt.forget(track_id)
            continue
        break

    if upstream.status_code in (403, 410):
        # YouTube refuses our direct requests (it does this on some networks and
        # YouTube versions). yt-dlp's own downloader knows how to ask: use it for
        # the rest of this session.
        await upstream.aclose()
        log.warning("YouTube refused the direct stream for %s (%s); switching to download mode. yt-dlp said: %s",
                    track_id, upstream.status_code, " / ".join(getattr(s, "warnings", [])) or "nothing")
        yt.download_mode = True
        remember_download_mode(request.app.state.settings.data_dir)
        return await _via_download(request, track_id)
    if upstream.status_code >= 400:
        await upstream.aclose()
        raise HTTPException(502, f"YouTube answered {upstream.status_code}")

    out_headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-store"}
    for h in ("Content-Length", "Content-Range"):
        if h.lower() in upstream.headers:
            out_headers[h] = upstream.headers[h.lower()]
    return StreamingResponse(
        upstream.aiter_raw(),
        status_code=upstream.status_code,
        media_type=s.mime,
        headers=out_headers,
        background=BackgroundTask(upstream.aclose),
    )


def _clamp_range(header: str | None) -> str | None:
    """Turn the browser's (often open-ended) range into a bounded slice."""
    if not header:
        return None
    m = RANGE_RE.fullmatch(header.strip())
    if not m or (not m.group(1) and not m.group(2)):
        return None
    if not m.group(1):  # suffix range "bytes=-500": pass through as-is
        return header.strip()
    start = int(m.group(1))
    end = int(m.group(2)) if m.group(2) else start + CHUNK - 1
    end = min(end, start + CHUNK - 1)
    return f"bytes={start}-{end}"


@router.get("/api/cover/{track_id}")
async def cover(track_id: str, request: Request, s: int = 0):
    """The picture of one of your own files. s: 120, 300 or 600, for one no wider than that."""
    from pathlib import Path

    path = request.app.state.db.local_path(track_id)
    if not path:
        raise HTTPException(404)
    art = await request.app.state.covers.get(Path(path), s) if s in covers.SIZES else await asyncio.to_thread(local.find_cover, Path(path))
    if not art:
        raise HTTPException(404)
    data, mime = art
    return Response(data, media_type=mime, headers={"Cache-Control": "max-age=86400"})


# Covers from these hosts can be fetched through Pulsar, so the page may read their colors
# (browsers only let a page look at an image's pixels when it comes from the same place).
ART_HOSTS = ("ytimg.com", "googleusercontent.com", "ggpht.com", "scdn.co", "spotifycdn.com", "sndcdn.com")
ART_MAX = 5 * 1024 * 1024


@router.get("/api/art")
async def art(u: str, request: Request):
    """A cover image from YouTube, Spotify or SoundCloud, passed through as-is."""
    from urllib.parse import urlsplit

    parts = urlsplit(u)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not any(host == h or host.endswith("." + h) for h in ART_HOSTS):
        raise HTTPException(400, "Not a cover image Pulsar knows")
    try:
        res = await request.app.state.http.get(u, follow_redirects=False)  # never off to somewhere else
    except httpx.HTTPError:
        raise HTTPException(502, "Couldn't fetch that cover")
    mime = res.headers.get("content-type", "").split(";")[0].strip()
    if res.status_code != 200 or not mime.startswith("image/") or mime == "image/svg+xml" or len(res.content) > ART_MAX:
        raise HTTPException(502, "Couldn't fetch that cover")
    return Response(res.content, media_type=mime, headers={"Cache-Control": "max-age=604800"})
