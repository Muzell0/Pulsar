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

While it has a song's audio, it also reads the song's shape (WAVE_BARS numbers from 0 to 100
that the SoundCloud design draws as a waveform) and what it sounds like (sound.py).
"""
from __future__ import annotations

import asyncio
import logging
import operator
import os
import re
import subprocess
import sys
import tempfile
import time
from array import array
from pathlib import Path

from . import sound
from .sources.tools import ffmpeg_path

log = logging.getLogger("pulsar.loudness")

RETRY_FAILED_AFTER = 7 * 86400  # a song that couldn't be measured is tried again after a week
YT_SLICE = 4 * 1024 * 1024
YT_MAX = 60 * 1024 * 1024       # an hour-long mix is ~60 MB; longer things aren't worth it
MEASURE_TIMEOUT = 180
WAVE_BARS = 300
WAVE_RATE = 4000                # samples a second: plenty for a shape
QUIET = 100                     # of 32768 (about -50 dB): anything under this is silence
QUIET_START, QUIET_END = 0.4, 0.8  # seconds of silence worth skipping at the start and the end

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


def wave_bars(samples: array, bars: int = WAVE_BARS) -> list[int] | None:
    """How loud each slice of the song is, 0 to 100, with the loudest slice at 100."""
    n = len(samples)
    if n < bars:
        return None
    levels = []
    for i in range(bars):
        part = samples[n * i // bars:n * (i + 1) // bars]
        levels.append((sum(map(operator.mul, part, part)) / len(part)) ** 0.5)
    top = max(levels)
    return [round(100 * v / top) for v in levels] if top else [0] * bars


def sound_edges(samples: array, rate: int = WAVE_RATE) -> tuple[float, float]:
    """(start, end) in seconds: where the sound starts and stops. 0 for one with nothing to skip."""
    step = rate // 20
    loud = lambda i: max(samples[i:i + step], default=0) > QUIET or min(samples[i:i + step], default=0) < -QUIET  # noqa: E731
    spots = range(0, len(samples), step)
    first = next((i for i in spots if loud(i)), None)
    if first is None:
        return 0.0, 0.0  # all silence: play it as it is
    last = next(i for i in reversed(spots) if loud(i))
    start, end, whole = first / rate, (last + step) / rate, len(samples) / rate
    return (round(start - 0.05, 2) if start >= QUIET_START else 0.0,
            round(end + 0.2, 2) if whole - end >= QUIET_END else 0.0)


def wave_file(path: str, ffmpeg: str | None = None) -> list[int] | None:
    samples = read_samples(path, ffmpeg)
    return None if samples is None else wave_bars(samples)


def shape_file(path: str, ffmpeg: str | None = None) -> tuple[list[int] | None, tuple[float, float] | None, dict | None]:
    """The waveform, where the sound starts and stops, and what it sounds like (sound.py)."""
    samples = read_samples(path, ffmpeg)
    return (None, None, None) if samples is None else (wave_bars(samples), sound_edges(samples), sound.analyse(samples, WAVE_RATE))


def read_samples(path: str, ffmpeg: str | None = None) -> array | None:
    ffmpeg = ffmpeg or ffmpeg_path()
    if not ffmpeg:
        return None
    try:
        r = subprocess.run(
            [ffmpeg, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(WAVE_RATE), "-f", "s16le", "-"],
            capture_output=True, timeout=MEASURE_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        log.info("Couldn't read the waveform of %s: %s", path, e)
        return None
    samples = array("h", r.stdout[:len(r.stdout) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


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
        self.want_edges = lambda: False       # Skip silence is on: songs measured before it need another look
        self.on_edges = lambda track_id: None
        self.on_sound = lambda track_id: None
        self._listen: list[str] = []          # songs you asked Pulsar to listen through (sorting by sound, the mood picker)
        self.job: dict | None = None          # {"total", "done", "running"} for those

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

    def waveform(self, track_id: str) -> dict:
        """The song's shape: {"peaks": [...]}, {"pending": True} while it's being read (or its
        audio isn't here yet), or {"unknown": True} when it can't be."""
        row = self.db.waveform(track_id)
        if row and row["peaks"]:
            return {"id": track_id, "peaks": row["peaks"]}
        if not ffmpeg_path() or not self._wants_wave(track_id):
            return {"id": track_id, "unknown": True}
        if self._can_measure(track_id):
            self.request(track_id, wave=True)
        return {"id": track_id, "pending": True}

    def _wants_wave(self, track_id: str) -> bool:
        row = self.db.waveform(track_id)
        if row and row["peaks"] is not None and row["edges"] is None and self.want_edges():
            return True
        return not row or (row["peaks"] is None and time.time() - row["made_at"] >= RETRY_FAILED_AFTER)

    def _wants_level(self, track_id: str) -> bool:
        row = self.db.get_loudness(track_id)
        return not row or (row["lufs"] is None and time.time() - row["measured_at"] >= RETRY_FAILED_AFTER)

    # ---- measuring -------------------------------------------------------------------
    def request(self, track_id: str, first: bool = True, wave: bool = False) -> None:
        """Measure this song soon, unless it already was. Safe to call often.
        wave: also when only its waveform is missing (songs measured before there were any)."""
        if track_id in self._queued:
            if first and self._queue and self._queue[0] != track_id and track_id in self._queue:
                self._queue.remove(track_id)
                self._queue.insert(0, track_id)  # the song that's playing goes first
            return
        if not self._wants_level(track_id) and not self._wants_sound(track_id) \
                and not ((wave or self.want_edges()) and self._wants_wave(track_id)):
            return
        self._queued.add(track_id)
        if first:
            self._queue.insert(0, track_id)
        else:
            self._queue.append(track_id)
        try:
            self._go()
        except RuntimeError:  # no event loop (a script): measure later
            self._queued.discard(track_id)
            self._queue.remove(track_id)

    def _go(self) -> None:
        if self._worker is None or self._worker.done():
            self._worker = asyncio.get_running_loop().create_task(self._run())

    def _wants_sound(self, track_id: str) -> bool:
        r = sound.row(self.db, track_id)
        return not r or (r["energy"] is None and time.time() - r["made_at"] >= RETRY_FAILED_AFTER)

    def unheard(self, ids: list[str]) -> list[str]:
        """The ones of these Pulsar could listen to and hasn't."""
        with self.db.conn() as c:
            seen = {r["track_id"] for r in c.execute("SELECT track_id FROM sounds WHERE energy IS NOT NULL OR made_at > ?",
                                                     (time.time() - RETRY_FAILED_AFTER,))}
        saved = self.db.downloaded_ids()
        return [i for i in dict.fromkeys(ids) if i not in seen and (not i.startswith(("sc:", "pod:")) or i in saved)] if ffmpeg_path() else []

    def listen(self, ids: list[str]) -> dict:
        """Work out what all of these sound like, one after the other, behind whatever is playing."""
        have = set(self._listen)
        new = [i for i in self.unheard(ids) if i not in have]
        busy = self.job if self.job and self.job["running"] else {"total": 0, "done": 0}
        self._listen += new
        self.job = {"total": busy["total"] + len(new), "done": busy["done"], "running": bool(self._listen)}
        if self._listen:
            self._go()
        return self.job

    def stop_listening(self) -> None:
        self._listen.clear()
        if self.job:
            self.job["running"] = False

    def _can_measure(self, track_id: str) -> bool:
        if not ffmpeg_path():
            return False
        if track_id.startswith("local:") or self.downloads.path_for(track_id):
            return True
        if track_id.startswith("yt:"):
            return True
        return False  # SoundCloud: measured once its copy is on disk

    async def _run(self) -> None:
        while self._queue or self._listen:
            asked = not self._queue
            track_id = self._listen.pop(0) if asked else self._queue.pop(0)
            try:
                await self._measure(track_id)
            except Exception as e:  # never let one song stop the rest
                log.warning("Measuring %s failed: %s", track_id, e)
            finally:
                self._queued.discard(track_id)
                if asked and self.job and self.job["running"]:
                    self.job["done"] += 1
                    self.job["running"] = bool(self._listen)

    async def audio(self, t) -> tuple[str | None, bool]:
        """A song's audio as a file: (path, whether it's a temporary one to delete afterwards)."""
        path = (self.db.local_path(t.id) if t.id.startswith("local:") else None) or self.downloads.path_for(t.id)
        if path:
            return str(path), False
        if t.id.startswith("yt:") and not getattr(self.youtube, "download_mode", False):
            temp = await self._fetch_youtube(t.id)
            return temp, bool(temp)
        return None, False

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
            want_level, want_wave, want_sound = self._wants_level(track_id), self._wants_wave(track_id), self._wants_sound(track_id)
            jobs = [asyncio.to_thread(fn, path) for fn, want in ((measure_file, want_level), (shape_file, want_wave or want_sound)) if want]
            found = await asyncio.gather(*jobs)
        finally:
            if temp:
                try:
                    os.remove(temp)
                except OSError:
                    pass
        if want_wave or want_sound:
            peaks, edges, heard = found.pop()
            if want_wave:
                self.db.save_waveform(track_id, peaks, edges)
                if edges and any(edges):
                    self.on_edges(track_id)
            sound.save(self.db, track_id, heard)
            self.on_sound(track_id)
        if want_level:
            self._save_level(track_id, found.pop())

    def _save_level(self, track_id: str, result: tuple[float, float] | None) -> None:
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
