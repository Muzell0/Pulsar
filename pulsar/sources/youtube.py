"""YouTube Music: search with ytmusicapi, resolve playable audio with yt-dlp.

yt-dlp is used as a Python library (no spawning binaries), so a fix for a
YouTube change is just `pip install -U yt-dlp`.

Stream URLs from YouTube expire after a few hours and are tied to the IP that
asked for them, so they're cached in memory until shortly before they expire
and always proxied through Pulsar (the browser never talks to googlevideo).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

from ..models import Track

log = logging.getLogger("pulsar.youtube")

FORMATS = {
    # AAC first: plays in every browser, including iPhone Safari.
    "compat": "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio",
    "best": "bestaudio/best",
}
EXPIRY_MARGIN = 10 * 60  # re-resolve 10 minutes before YouTube's own expiry
DEFAULT_TTL = 5 * 60 * 60


class SourceError(Exception):
    pass


def _short(e: Exception) -> str:
    """yt-dlp and requests errors can be paragraphs long; keep the useful bit for the UI."""
    text = str(e).replace("ERROR: ", "").strip().splitlines()[0] if str(e).strip() else type(e).__name__
    if "Max retries exceeded" in text or "NameResolution" in text or "ConnectError" in text:
        return "can't reach YouTube. Check your internet connection"
    return text if len(text) <= 140 else text[:137] + "..."


@dataclass
class ResolvedStream:
    url: str
    headers: dict[str, str]
    mime: str
    expires_at: float


def _yt_id(track_id: str) -> str:
    if not track_id.startswith("yt:"):
        raise SourceError(f"Not a YouTube track: {track_id}")
    vid = track_id[3:]
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
        raise SourceError(f"Bad YouTube id: {vid!r}")
    return vid


def _big_thumb(thumbs: list[dict] | None, video_id: str) -> str:
    if thumbs:
        url = max(thumbs, key=lambda t: t.get("width", 0)).get("url", "")
        # googleusercontent thumbnails can be requested at any size
        url = re.sub(r"=w\d+-h\d+", "=w544-h544", url)
        if url:
            return url
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def _seconds(item: dict) -> float | None:
    if item.get("duration_seconds"):
        return float(item["duration_seconds"])
    text = item.get("duration") or item.get("length")
    if not text or not isinstance(text, str):
        return None
    total = 0
    for part in text.split(":"):
        if not part.isdigit():
            return None
        total = total * 60 + int(part)
    return float(total)


def to_track(item: dict) -> Track | None:
    vid = item.get("videoId")
    if not vid:
        return None
    album = item.get("album")
    return Track(
        id=f"yt:{vid}",
        source="youtube",
        title=item.get("title") or "Untitled",
        artists=[a["name"] for a in (item.get("artists") or []) if a.get("name")],
        album=album.get("name") if isinstance(album, dict) else None,
        duration=_seconds(item),
        cover=_big_thumb(item.get("thumbnails") or item.get("thumbnail"), vid),
    )


class YouTubeSource:
    def __init__(self, quality: str = "compat"):
        self.format = FORMATS.get(quality, FORMATS["compat"])
        self._ytm = None
        self._cache: dict[str, ResolvedStream] = {}
        self._inflight: dict[str, asyncio.Task] = {}

    # ---- search ----------------------------------------------------------
    @property
    def ytm(self):
        if self._ytm is None:
            from ytmusicapi import YTMusic

            self._ytm = YTMusic()
        return self._ytm

    async def search(self, query: str, kind: str = "songs", limit: int = 20) -> list[Track]:
        kind = kind if kind in ("songs", "videos") else "songs"
        try:
            items = await asyncio.to_thread(self.ytm.search, query, filter=kind, limit=limit)
        except Exception as e:
            log.warning("Search failed: %s", e)
            raise SourceError(f"Search failed: {_short(e)}.") from e
        return [t for t in (to_track(i) for i in items) if t][:limit]

    async def radio(self, track_id: str, limit: int = 25) -> list[Track]:
        """Endless-radio style 'up next' list seeded from one song."""
        vid = _yt_id(track_id)
        try:
            data = await asyncio.to_thread(self.ytm.get_watch_playlist, videoId=vid, limit=limit, radio=True)
        except Exception as e:
            log.warning("Radio failed: %s", e)
            raise SourceError(f"Couldn't start a radio from that song: {_short(e)}.") from e
        tracks = [t for t in (to_track(i) for i in data.get("tracks", [])) if t]
        return [t for t in tracks if t.id != track_id]

    # ---- streams ---------------------------------------------------------
    async def resolve(self, track_id: str, force: bool = False) -> ResolvedStream:
        cached = self._cache.get(track_id)
        if cached and not force and cached.expires_at > time.time():
            return cached
        # Browsers often fire two range requests at once; resolve only once.
        task = self._inflight.get(track_id)
        if task is None:
            task = asyncio.create_task(asyncio.to_thread(self._resolve_blocking, track_id))
            self._inflight[track_id] = task
        try:
            stream = await task
        finally:
            self._inflight.pop(track_id, None)
        self._cache[track_id] = stream
        return stream

    def prefetch(self, track_id: str) -> None:
        """Warm the cache for a track we expect to play soon. Fire and forget."""
        if not track_id.startswith("yt:"):
            return
        cached = self._cache.get(track_id)
        if cached and cached.expires_at > time.time():
            return

        async def _go():
            try:
                await self.resolve(track_id)
            except Exception as e:
                log.debug("Prefetch failed for %s: %s", track_id, e)

        asyncio.create_task(_go())

    def forget(self, track_id: str) -> None:
        self._cache.pop(track_id, None)

    def _resolve_blocking(self, track_id: str) -> ResolvedStream:
        import yt_dlp

        vid = _yt_id(track_id)
        opts = {
            "format": self.format,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            # Deno is yt-dlp's default; Node 22+ also works if that's what's installed.
            "js_runtimes": {"deno": {}, "node": {}},
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
        except Exception as e:
            log.warning("Resolve failed for %s: %s", vid, e)
            raise SourceError(f"Couldn't get audio for that song: {_short(e)}.") from e

        url = info.get("url")
        if not url:
            raise SourceError(f"No playable audio stream found for {vid}")
        ext = info.get("ext") or ""
        mime = {"m4a": "audio/mp4", "mp4": "audio/mp4", "webm": "audio/webm", "opus": "audio/ogg"}.get(ext, "audio/mp4")

        expires_at = time.time() + DEFAULT_TTL
        exp = parse_qs(urlparse(url).query).get("expire")
        if exp and exp[0].isdigit():
            expires_at = min(expires_at, int(exp[0]) - EXPIRY_MARGIN)

        return ResolvedStream(url=url, headers=dict(info.get("http_headers") or {}), mime=mime, expires_at=expires_at)
