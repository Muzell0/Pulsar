"""Even out the volume between songs (like Spotify's "Normalize volume").

Each song is measured once with ffmpeg's EBU R128 meter: how loud it sounds overall
(integrated loudness, in LUFS) and its loudest instant (true peak, in dBFS). The numbers
are kept in the database, so a song is only ever measured once. The device that plays
the music turns each song up or down so they all land on the same level (see
web/js/loudness.js). Measuring takes a second or two and runs in the background, one
song at a time, for the song that's playing and the next ones in the queue.

Where the audio comes from:
- your own files and downloads: straight off the disk
- SoundCloud: the copy Pulsar keeps after fetching it to play
- YouTube: fetched in slices the way the player gets it, into a temporary file
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from .sources.tools import ffmpeg_path

log = logging.getLogger("pulsar.loudness")

RETRY_FAILED_AFTER = 7 * 86400  # a song that couldn't be measured is tried again after a week
YT_SLICE = 4 * 1024 * 1024
YT_MAX = 60 * 1024 * 1024       # an hour-long mix is ~60 MB; longer things aren't worth it
MEASURE_TIMEOUT = 180

_INTEGRATED = re.compile(r"Integrated loudness:\s*\n\s*I:\s*(-?[\d.]+|-inf)\s*LUFS")
_PEAK = re.compile(r"True peak:\s*\n\s*Peak:\s*(-?[\d.]+|-inf)\s*dBFS")


def parse_ebur128(text: str) -> tuple[float, float] | None:
    """(loudness in LUFS, true peak in dBFS) from ffmpeg's ebur128 summary, or None."""
    i = _INTEGRATED.search(text)
    if not i:
        return None
    lufs = -70.0 if i.group(1) == "-inf" else float(i.group(1))
    p = _PEAK.search(text)
    peak = -70.0 if not p or p.group(1) == "-inf" else float(p.group(1))
    return lufs, peak


def measure_file(path: str, ffmpeg: str | None = None) -> tuple[float, float] | None:
    ffmpeg = ffmpeg or ffmpeg_path()
    if not ffmpeg:
        return None
    try:
        r = subprocess.run(
            [ffmpeg, "-nostats", "-hide_banner", "-i", path, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
            capture_output=True, text=True, errors="replace", timeout=MEASURE_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # no console flashing up on Windows
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        log.info("Couldn't measure %s: %s", path, e)
        return None
    return parse_ebur128(r.stderr)


class Loudness:
    def __init__(self, db, downloads, youtube, http, data_dir: Path):
        self.db = db
        self.downloads = downloads
        self.youtube = youtube
        self.http = http          # () -> httpx.AsyncClient (it only exists once the app runs)
        self.tmp = Path(data_dir) / "tmp"
        self._queue: list[str] = []
        self._queued: set[str] = set()
        self._worker: asyncio.Task | None = None
        self.measured = 0         # for Troubleshooting

    # ---- reading ---------------------------------------------------------------------
    def lookup(self, track_id: str) -> dict:
        """What the player needs: {"lufs", "peak"} once measured, {"pending": True} while it
        waits its turn, {"unknown": True} when it can't be measured."""
        row = self.db.get_loudness(track_id)
        if row and row["lufs"] is not None:
            return {"id": track_id, "lufs": row["lufs"], "peak": row["peak"]}
        if row and time.time() - row["measured_at"] < RETRY_FAILED_AFTER:
            return {"id": track_id, "unknown": True}
        if not self._can_measure(track_id):
            return {"id": track_id, "unknown": True}
        self.request(track_id)
        return {"id": track_id, "pending": True}

    # ---- measuring -------------------------------------------------------------------
    def request(self, track_id: str, first: bool = True) -> None:
        """Measure this song soon, unless it already was. Safe to call often."""
        if track_id in self._queued:
            if first and self._queue and self._queue[0] != track_id and track_id in self._queue:
                self._queue.remove(track_id)
                self._queue.insert(0, track_id)  # the song that's playing goes first
            return
        row = self.db.get_loudness(track_id)
        if row and (row["lufs"] is not None or time.time() - row["measured_at"] < RETRY_FAILED_AFTER):
            return
        self._queued.add(track_id)
        if first:
            self._queue.insert(0, track_id)
        else:
            self._queue.append(track_id)
        if self._worker is None or self._worker.done():
            try:
                self._worker = asyncio.get_running_loop().create_task(self._run())
            except RuntimeError:  # no event loop (a script): measure later
                self._queued.discard(track_id)
                self._queue.remove(track_id)

    def _can_measure(self, track_id: str) -> bool:
        if not ffmpeg_path():
            return False
        if track_id.startswith("local:") or self.downloads.path_for(track_id):
            return True
        if track_id.startswith("yt:"):
            return True
        return False  # SoundCloud: measured once its copy is on disk

    async def _run(self) -> None:
        while self._queue:
            track_id = self._queue.pop(0)
            try:
                await self._measure(track_id)
            except Exception as e:  # never let one song stop the rest
                log.warning("Measuring %s failed: %s", track_id, e)
            finally:
                self._queued.discard(track_id)

    async def _measure(self, track_id: str) -> None:
        path = self.db.local_path(track_id) if track_id.startswith("local:") else None
        path = path or self.downloads.path_for(track_id)
        temp = None
        if not path and track_id.startswith("yt:") and not getattr(self.youtube, "download_mode", False):
            temp = await self._fetch_youtube(track_id)
            path = temp
        if not path:
            return  # not on disk yet (SoundCloud, or YouTube in download mode): try again later
        try:
            result = await asyncio.to_thread(measure_file, path)
        finally:
            if temp:
                try:
                    os.remove(temp)
                except OSError:
                    pass
        if result is None:
            self.db.save_loudness(track_id, None, None)
            return
        lufs, peak = result
        self.db.save_loudness(track_id, lufs, peak)
        self.measured += 1
        log.info("Loudness of %s: %.1f LUFS, peak %.1f dBFS", track_id, lufs, peak)

    async def _fetch_youtube(self, track_id: str) -> str | None:
        """The song's audio, the same way the player streams it, in a temporary file."""
        try:
            s = await self.youtube.resolve(track_id)
        except Exception as e:
            log.info("No stream to measure for %s: %s", track_id, e)
            return None
        http = self.http()
        self.tmp.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix="measure-", dir=self.tmp)
        ok = False
        try:
            with os.fdopen(fd, "wb") as f:
                start = 0
                while start < YT_MAX:
                    headers = {**s.headers, "Range": f"bytes={start}-{start + YT_SLICE - 1}"}
                    r = await http.get(s.url, headers=headers)
                    if r.status_code not in (200, 206) or not r.content:
                        break
                    f.write(r.content)
                    start += len(r.content)
                    total = _total_size(r.headers.get("content-range"))
                    if r.status_code == 200 or len(r.content) < YT_SLICE or (total and start >= total):
                        ok = True
                        break
            return name if ok else None
        except Exception as e:
            log.info("Couldn't fetch %s to measure it: %s", track_id, e)
            return None
        finally:
            if not ok:
                try:
                    os.remove(name)
                except OSError:
                    pass


def _total_size(content_range: str | None) -> int | None:
    m = re.search(r"/(\d+)\s*$", content_range or "")
    return int(m.group(1)) if m else None
