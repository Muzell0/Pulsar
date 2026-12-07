"""Audio delivery: local files straight off disk, YouTube through a range proxy.

Security note: this endpoint only ever fetches URLs that yt-dlp resolved for a
validated YouTube id, and only serves local paths that are in the library
index. Clients can't make Pulsar fetch arbitrary URLs or read arbitrary files.
"""
from __future__ import annotations

import logging
import re

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from starlette.background import BackgroundTask

from ..cache import DownloadError
from ..cache import mime_for as cache_mime
from ..models import Track, source_of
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
        if getattr(app.youtube, "download_mode", False):
            return await _via_download(request, track_id)
        return await _proxy_youtube(request, track_id)
    if track_id.startswith("sc:") and track_id[3:].isdigit():
        track = _known_track(app, track_id)
        try:
            path = await app.downloads.ensure(track)
        except DownloadError as e:
            raise HTTPException(502, str(e))
        return FileResponse(path, media_type=cache_mime(path))
    raise HTTPException(400, "Unknown track source")


async def _via_download(request: Request, track_id: str):
    app = request.app.state
    try:
        path = await app.downloads.ensure(_known_track(app, track_id))
    except DownloadError as e:
        raise HTTPException(502, str(e))
    return FileResponse(path, media_type=cache_mime(path))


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
            s = await yt.resolve(track_id, force=attempt == 2)
        except SourceError as e:
            raise HTTPException(502, str(e))
        headers = dict(s.headers)
        if upstream_range:
            headers["Range"] = upstream_range
        upstream = await http.send(http.build_request("GET", s.url, headers=headers), stream=True)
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
async def cover(track_id: str, request: Request):
    from pathlib import Path

    path = request.app.state.db.local_path(track_id)
    if not path:
        raise HTTPException(404)
    art = local.find_cover(Path(path))
    if not art:
        raise HTTPException(404)
    data, mime = art
    return Response(data, media_type=mime, headers={"Cache-Control": "max-age=86400"})
