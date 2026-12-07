"""Downloads: songs saved to disk.

Two kinds live in the same folder:
- pinned: songs you chose to download. They play offline and are never removed.
- temporary: SoundCloud songs (which only come as HLS) get fetched whole before
  playing. Those are kept as a cache and the oldest are cleared past a size cap.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from pathlib import Path

from .db import Database
from .models import Track
from .sources.tools import ydl_base_options

log = logging.getLogger("pulsar.cache")

TEMP_CACHE_LIMIT = 1024 * 1024 * 1024  # 1 GB of temporary SoundCloud audio

MIME = {".m4a": "audio/mp4", ".mp4": "audio/mp4", ".webm": "audio/webm", ".opus": "audio/ogg",
        ".ogg": "audio/ogg", ".mp3": "audio/mpeg", ".aac": "audio/aac"}


class DownloadError(Exception):
    pass


def source_url(track: Track) -> str:
    if track.id.startswith("yt:"):
        return f"https://www.youtube.com/watch?v={track.id[3:]}"
    if track.id.startswith("sc:"):
        return track.url or f"https://api.soundcloud.com/tracks/{track.id[3:]}"
    raise DownloadError("Local files are already on your computer")


class Downloads:
    def __init__(self, db: Database, folder: Path, quality: str = "compat"):
        self.db = db
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.format = "bestaudio[ext=m4a]/bestaudio" if quality == "compat" else "bestaudio/best"
        self._inflight: dict[str, asyncio.Task] = {}
        self.active: dict[str, float] = {}  # track id -> progress 0..1, for the UI

    def path_for(self, track_id: str) -> str | None:
        path = self.db.download_path(track_id)
        if path and os.path.isfile(path):
            return path
        if path:  # file was deleted behind our back
            self.db.forget_download(track_id)
        return None

    async def ensure(self, track: Track, pin: bool = False) -> str:
        """Return a local file for this track, downloading it if needed."""
        existing = self.path_for(track.id)
        if existing:
            if pin:  # keep it for good, and store the full song details
                self.db.save_download(track, existing, os.path.getsize(existing), pinned=True)
            return existing
        task = self._inflight.get(track.id)
        if task is None:
            task = asyncio.create_task(asyncio.to_thread(self._download_blocking, track))
            self._inflight[track.id] = task
        try:
            path, size = await task
        finally:
            self._inflight.pop(track.id, None)
            self.active.pop(track.id, None)
        self.db.save_download(track, path, size, pinned=pin)
        if not pin:
            self._evict()
        return path

    def remove(self, track_id: str) -> bool:
        path = self.db.forget_download(track_id)
        if path:
            try:
                os.remove(path)
            except OSError:
                pass
        return bool(path)

    def _download_blocking(self, track: Track) -> tuple[str, int]:
        import yt_dlp

        safe = re.sub(r"[^A-Za-z0-9_-]", "_", track.id)
        from .sources.youtube import _Collect

        collect = _Collect()
        opts = {
            **ydl_base_options(),
            "logger": collect,
            "no_warnings": False,
            "format": self.format,
            "outtmpl": str(self.folder / f"{safe}.%(ext)s"),
            "overwrites": True,
            "progress_hooks": [lambda d: self._progress(track.id, d)],
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(source_url(track), download=True)
                path = info.get("filepath") or (info.get("requested_downloads") or [{}])[0].get("filepath")
                path = path or ydl.prepare_filename(info)
        except Exception as e:
            log.warning("Download failed for %s: %s | yt-dlp said: %s", track.id, e, " / ".join(collect.warnings))
            from .sources.youtube import _short

            raise DownloadError(f"Couldn't download that song: {_short(e)}.") from e
        if not path or not os.path.isfile(path):
            raise DownloadError("The download finished but no audio file showed up")
        return path, os.path.getsize(path)

    def _progress(self, track_id: str, d: dict) -> None:
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if d.get("status") == "downloading" and total:
            self.active[track_id] = min(1.0, d.get("downloaded_bytes", 0) / total)
        elif d.get("fragment_count"):
            self.active[track_id] = min(1.0, (d.get("fragment_index") or 0) / d["fragment_count"])

    def _evict(self) -> None:
        total, files = self.db.evictable()
        for track_id, path, size in files:
            if total <= TEMP_CACHE_LIMIT:
                break
            self.remove(track_id)
            total -= size


def mime_for(path: str) -> str:
    return MIME.get(Path(path).suffix.lower(), "application/octet-stream")
