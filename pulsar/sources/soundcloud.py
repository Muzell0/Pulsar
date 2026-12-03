"""SoundCloud through yt-dlp (SoundCloud closed its API to new developers).

SoundCloud now only serves HLS streams, which browsers can't play as a plain
file, so playback goes through the download cache (see cache.py): the song is
fetched whole, then served like a local file. That takes a second or two, and the
next song in the queue is fetched ahead of time.
"""
from __future__ import annotations

import asyncio
import logging
import re

from ..models import Track
from .tools import ydl_base_options

log = logging.getLogger("pulsar.soundcloud")


class SoundCloudError(Exception):
    pass


def _cover(entry: dict) -> str | None:
    thumbs = entry.get("thumbnails") or []
    best = None
    for t in thumbs:
        if t.get("id") == "t500x500" or (t.get("width") or 0) >= 500:
            return t.get("url")
        best = t.get("url") or best
    url = entry.get("thumbnail") or best
    return re.sub(r"-(large|t\d+x\d+)\.", "-t500x500.", url) if url else None


def to_track(entry: dict) -> Track | None:
    sc_id = entry.get("id")
    if not sc_id or not str(sc_id).isdigit():
        return None
    return Track(
        id=f"sc:{sc_id}",
        source="soundcloud",
        title=entry.get("title") or "Untitled",
        artists=[entry["uploader"]] if entry.get("uploader") else [],
        duration=float(entry["duration"]) if entry.get("duration") else None,
        cover=_cover(entry),
        url=entry.get("webpage_url") or None,
    )


class SoundCloudSource:
    async def search(self, query: str, limit: int = 20) -> list[Track]:
        def run():
            import yt_dlp

            opts = {**ydl_base_options(), "extract_flat": "in_playlist", "noplaylist": False}
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(f"scsearch{limit}:{query}", download=False)

        try:
            info = await asyncio.to_thread(run)
        except Exception as e:
            from .youtube import _short

            log.warning("SoundCloud search failed: %s", e)
            raise SoundCloudError(f"SoundCloud search failed: {_short(e)}.") from e
        return [t for t in (to_track(e) for e in (info or {}).get("entries") or []) if t]

    async def from_url(self, url: str) -> tuple[str | None, list[Track]]:
        """A track or set link -> (set name or None, tracks)."""
        def run():
            import yt_dlp

            opts = {**ydl_base_options(), "extract_flat": "in_playlist", "noplaylist": False}
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                # Big sets only include full details for the first few songs; fill in the rest.
                for i, e in enumerate(info.get("entries") or []):
                    if not e.get("title") and e.get("url"):
                        try:
                            info["entries"][i] = ydl.extract_info(e["url"], download=False, process=False)
                        except Exception:
                            pass
                return info

        try:
            info = await asyncio.to_thread(run)
        except Exception as e:
            from .youtube import _short

            raise SoundCloudError(f"Couldn't open that SoundCloud link: {_short(e)}.") from e
        if info.get("_type") == "playlist":
            tracks = [t for t in (to_track(e) for e in info.get("entries") or []) if t]
            return info.get("title"), tracks
        t = to_track(info)
        return None, [t] if t else []
