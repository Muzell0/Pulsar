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
import time
from pathlib import Path

from .db import Database
from .models import Track
from .sources.tools import ydl_base_options

log = logging.getLogger("pulsar.cache")

TEMP_CACHE_LIMIT = 1024 * 1024 * 1024  # 1 GB of temporary SoundCloud audio

# About 64 kbps Opus: half the size, and still sounds good.
SMALL_FORMAT = "bestaudio[abr<=80]/bestaudio[ext=m4a]/bestaudio"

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
        self._small: set[str] = set()  # songs to get as smaller files (Settings > Downloads)
        self.podcasts = lambda: None  # app.py: the profile's Podcasts
        self._growing: dict[str, str] = {}  # track id -> file being written right now (YouTube only)

    def path_for(self, track_id: str) -> str | None:
        path = self.db.download_path(track_id)
        if path and os.path.isfile(path):
            return path
        if path:  # file was deleted behind our back
            self.db.forget_download(track_id)
        return None

    async def ensure(self, track: Track, pin: bool = False, by_list: bool = False, small: bool = False) -> str:
        """Return a local file for this track, downloading it if needed.
        pin: keep it for good. by_list: because a downloaded playlist has it. small: a smaller file."""
        existing = self.path_for(track.id)
        if existing:
            if pin:  # keep it for good, and store the full song details
                self.db.save_download(track, existing, os.path.getsize(existing), pinned=True, by_list=by_list)
            return existing
        if small and track.id not in self._inflight:
            self._small.add(track.id)
        task = self.start(track)
        path, size = await asyncio.shield(task)  # a closed browser tab doesn't cancel the download
        self.db.save_download(track, path, size, pinned=pin, by_list=by_list)
        if not pin:
            self._evict()
        return path

    def start(self, track: Track) -> asyncio.Task:
        """Begin downloading (or join the download already running). Doesn't wait."""
        task = self._inflight.get(track.id)
        if task is None:
            task = asyncio.create_task(self._episode(track) if track.id.startswith("pod:") else self._plugin(track) if track.id.startswith("plug:") else asyncio.to_thread(self._download_blocking, track))
            self._inflight[track.id] = task

            def done(t: asyncio.Task, tid: str = track.id) -> None:
                if self._inflight.get(tid) is t:
                    self._inflight.pop(tid, None)
                    self.active.pop(tid, None)
                    self._growing.pop(tid, None)
                    self._small.discard(tid)
                if not t.cancelled():
                    t.exception()  # mark it seen; whoever awaits it gets the error
            task.add_done_callback(done)
        return task

    async def growing(self, track: Track, wait: float = 45.0) -> tuple[str | None, asyncio.Task]:
        """Start a YouTube download and hand back the file as soon as bytes land in it,
        so playback can begin while the rest downloads. (None, task) if it never started."""
        task = self.start(track)
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline and not task.done():
            path = self._growing.get(track.id)
            if path and os.path.isfile(path) and os.path.getsize(path) > 64 * 1024:
                return path, task
            await asyncio.sleep(0.05)
        return None, task

    def remove(self, track_id: str) -> bool:
        path = self.db.download_path(track_id)
        if not path:
            return False
        try:
            os.remove(path)
        except OSError:
            if os.path.isfile(path):  # Windows won't delete a file that's playing: it goes with the cache later
                return self.db.pin_download(track_id, False)
        self.db.forget_download(track_id)
        return True

    async def _episode(self, track: Track) -> tuple[str, int]:
        """Podcasts come straight from the show's own site (podcasts.py)."""
        from .podcasts import PodcastError
        try:
            path = await self.podcasts().download(track.id, self.folder, lambda x: self.active.__setitem__(track.id, x))
        except PodcastError as e:
            raise DownloadError(str(e)) from e
        return str(path), path.stat().st_size

    async def _plugin(self, track: Track) -> tuple[str, int]:
        from .plugins import PluginError
        try:
            path = await self.plugins().download(track.id, self.folder)
        except PluginError as e:
            raise DownloadError(str(e)) from e
        return str(path), path.stat().st_size

    def _download_blocking(self, track: Track) -> tuple[str, int]:
        import yt_dlp

        safe = re.sub(r"[^A-Za-z0-9_-]", "_", track.id)
        from .sources.youtube import _Collect

        collect = _Collect()
        opts = {
            **ydl_base_options(),
            "logger": collect,
            "no_warnings": False,
            "format": SMALL_FORMAT if track.id in self._small else self.format,
            "outtmpl": str(self.folder / f"{safe}.%(ext)s"),
            "overwrites": True,
            "progress_hooks": [lambda d: self._progress(track.id, d)],
        }
        if track.id.startswith("yt:"):
            # Write straight to the final file and leave it as YouTube sent it (browsers play
            # it fine), so Pulsar can start playing it while it's still downloading.
            opts.update(nopart=True, fixup="never")
        started = time.monotonic()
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
        log.info("Downloaded %s in %.1fs", track.id, time.monotonic() - started)
        return path, os.path.getsize(path)

    def _progress(self, track_id: str, d: dict) -> None:
        if d.get("status") == "downloading" and track_id.startswith("yt:"):
            f = d.get("tmpfilename") or d.get("filename")
            if f and track_id not in self._growing:
                self._growing[track_id] = f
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
            if self.remove(track_id) and not self.db.download_path(track_id):
                total -= size


def mime_for(path: str) -> str:
    return MIME.get(Path(path).suffix.lower(), "application/octet-stream")
