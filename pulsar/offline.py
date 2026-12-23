"""Playlists kept downloaded, like Spotify's download button.

Turn it on for a playlist or Liked Songs and its songs are saved on this PC, and stay that way:
songs added later download too, and a song that's no longer in any downloaded playlist is
deleted after a while. A song in three playlists is saved once.

Easy on the PC: everything to do lives in the database and is picked up a song at a time, so
there's no big list in memory, two songs download at once at most, and a restart carries on
where it stopped. Easy on the disk: an optional limit, an option for smaller files, and it always
leaves some of the drive free.
"""
from __future__ import annotations

import asyncio
import logging
import re
import shutil
import time
from collections import deque
from typing import Callable

from .cache import DownloadError, Downloads
from .models import Track

log = logging.getLogger("pulsar.offline")

GB = 10 ** 9
AT_ONCE = 2
KEEP_FREE = 2 * GB            # never fill the drive further than this
REMOVE_AFTER = 10 * 60        # a song taken out of a playlist is deleted this much later (Undo, sync hiccups)
RETRY_AFTER = 60 * 60         # a song that wouldn't download is tried again after this
GIVE_UP_AFTER = 3             # ...and one you picked by itself is dropped after this many tries
FAILS_IN_A_ROW = 5            # this many different songs failing means it isn't the songs: wait
WAIT_WHEN_FAILING = 5 * 60
CHECK_EVERY = 60
LIMITS = (0, 2, 5, 10, 25, 50, 100)  # GB; 0 is no limit
KEY = re.compile(r"^(liked|playlist:[\w-]+)$")
OUR_FILE = re.compile(r"^(yt|sc)_[\w-]+\.\w+(\.part|\.ytdl)?$")
# Bytes per second of music, for the "about 430 MB" before anything is downloaded.
RATE = {"small": 8_500, "compat": 16_500, "best": 18_000}
TYPICAL_SECONDS = 225         # when a song's length isn't known


def clean_prefs(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    limit = raw.get("limit_gb")
    return {"limit_gb": limit if limit in LIMITS else 0, "small": raw.get("small") is True}


class Offline:
    def __init__(self, db, downloads: Downloads, quality: Callable[[], str], prefs: dict | None = None,
                 save_prefs: Callable[[dict], None] | None = None, playing: Callable[[], str | None] = lambda: None):
        self.db = db
        self.others: Callable[[], list] = list       # the other profiles' databases: they share the files
        self.downloads = downloads
        self.quality = quality
        self.prefs = clean_prefs(prefs)
        self.save_prefs = save_prefs
        self.playing = playing                       # id of the song on now: its file is left alone
        self.stopped: str | None = None              # why it isn't going on: limit | disk | failing
        self.finished: deque[tuple[int, str]] = deque(maxlen=300)  # (number, song id), for open pages
        self.count = 0
        self._failed: dict[str, tuple[float, int]] = {}  # song id -> (when, how many times)
        self._row = 0                                # failures in a row
        self._resume_at = 0.0
        self._unwanted: dict[str, float] = {}        # song id -> since when no playlist has it
        self._task: asyncio.Task | None = None
        self._again = False

    # ---- what you can turn on and off ------------------------------------------------
    def turn_on(self, key: str) -> dict:
        self.db.add_offline_list(key)
        self._resume_at = 0.0
        songs, seconds, unknown = self.db.offline_missing_size(key)
        size = self.estimate(seconds + unknown * TYPICAL_SECONDS)
        self.wake()
        return {"songs": songs, "bytes": size, "room": self.room(), **self.status()}

    async def turn_off(self, key: str) -> dict:
        self.db.remove_offline_list(key)
        removed, freed = await asyncio.to_thread(self.sweep, True)
        self.wake()
        return {"removed": removed, "freed": freed, "kept": self.db.offline_kept(key), **self.status()}

    async def remove_all(self) -> dict:
        self.db.clear_offline()

        def go():
            return sum(self.downloads.remove(t) for t in self.db.downloaded_ids() - self._theirs())
        before = self.db.downloads_size()
        removed = await asyncio.to_thread(go)
        return {"removed": removed, "freed": before - self.db.downloads_size(), **self.status()}

    def set_prefs(self, changes: dict) -> dict:
        self.prefs.update(clean_prefs({**self.prefs, **changes}))  # one set of prefs, shared by every profile
        if self.save_prefs:
            self.save_prefs({"offline": self.prefs})
        self.wake()
        return self.status()

    # ---- room ------------------------------------------------------------------------
    def estimate(self, seconds: float) -> int:
        q = "small" if self.prefs["small"] else self.quality()
        return int(seconds * RATE.get(q, RATE["compat"]))

    def _rooms(self) -> tuple[int, int | None]:
        """Bytes left on the drive (after what's kept free) and under your limit (None: no limit)."""
        try:
            disk = shutil.disk_usage(self.downloads.folder).free - KEEP_FREE
        except OSError:
            disk = 0
        limit = self.prefs["limit_gb"]
        return max(0, disk), max(0, limit * GB - self.db.downloads_size()) if limit else None

    def room(self) -> int:
        disk, limit = self._rooms()
        return disk if limit is None else min(disk, limit)

    def _no_room_for(self, need: int) -> str | None:
        disk, limit = self._rooms()
        return "limit" if limit is not None and need > limit else "disk" if need > disk else None

    def status(self, since: int | None = None) -> dict:
        out = {"lists": self.db.offline_progress(), "left": self.db.offline_left(), "stopped": self.stopped,
               "used": self.db.downloads_size(), "free": self.room(), "count": self.count, **self.prefs}
        if since is not None:
            out["saved"] = [tid for n, tid in self.finished if n > since]
        return out

    # ---- the work ----------------------------------------------------------------------
    def wake(self) -> None:
        """Something may have changed: look for songs to get or delete. Cheap to call often."""
        self._again = True
        if self._task is None or self._task.done():
            try:
                self._task = asyncio.get_running_loop().create_task(self._run())
            except RuntimeError:
                pass  # no event loop (scripts); the next check does it

    async def _run(self) -> None:
        while self._again:
            self._again = False
            try:
                if self.db.offline_idle():
                    self.stopped = None
                    return
                await asyncio.to_thread(self.sweep)
                await self._fill()
            except Exception:
                log.exception("Keeping playlists downloaded failed; trying again later")
                return

    async def _fill(self) -> None:
        running: dict[asyncio.Task, Track] = {}
        needs: dict[str, int] = {}
        self.stopped = None
        try:
            while True:
                while len(running) < AT_ONCE and not self.stopped:
                    now = time.time()
                    if now < self._resume_at:
                        self.stopped = "failing"
                        break
                    skip = {t.id for t in running.values()} | {i for i, (at, _) in self._failed.items() if now - at < RETRY_AFTER}
                    found = self.db.offline_next(skip)
                    if found is None:
                        break
                    track, picked = found
                    need = self.estimate(track.duration or TYPICAL_SECONDS)
                    self.stopped = self._no_room_for(need + sum(needs.values()))
                    if self.stopped:
                        break
                    needs[track.id] = need
                    running[asyncio.create_task(self._get(track, picked))] = track
                if not running:
                    return
                done, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    needs.pop(running.pop(task).id, None)
                    task.result()
        finally:
            for task in running:
                task.cancel()

    async def _get(self, track: Track, picked: bool) -> None:
        try:
            await self.downloads.ensure(track, pin=True, by_list=not picked, small=self.prefs["small"])
        except (DownloadError, OSError) as e:
            if time.time() < self._resume_at:  # already waiting: this one was just still on its way
                return
            tries = self._failed.get(track.id, (0, 0))[1] + 1
            self._failed[track.id] = (time.time(), tries)
            log.info("Couldn't download %s: %s", track.id, e)
            if picked and tries >= GIVE_UP_AFTER:
                self.db.offline_unpick(track.id)
            self._row += 1
            if self._row >= FAILS_IN_A_ROW:  # no internet, or YouTube wants a break: these songs are fine
                self._row, self._resume_at = 0, time.time() + WAIT_WHEN_FAILING
                self._failed.clear()
            return
        self._row = 0
        self._failed.pop(track.id, None)
        if picked:
            self.db.offline_unpick(track.id)
        self.count += 1
        self.finished.append((self.count, track.id))

    def _theirs(self) -> set[str]:
        """Songs another profile keeps downloaded: they stay, whatever this one does."""
        return set().union(*(db.offline_wanted() for db in self.others()))

    def sweep(self, now: bool = False) -> tuple[int, int]:
        """Delete songs that were only here for a playlist and aren't in one anymore."""
        unwanted = self.db.offline_unwanted()
        if unwanted:
            theirs = self._theirs()
            unwanted = [u for u in unwanted if u[0] not in theirs]
        ids, t = {i for i, _ in unwanted}, time.time()
        self._unwanted = {i: self._unwanted.get(i, t) for i in ids}
        removed = freed = 0
        for tid, size in unwanted:
            if tid == self.playing() or (not now and t - self._unwanted[tid] < REMOVE_AFTER):
                continue
            if self.downloads.remove(tid):
                removed, freed = removed + 1, freed + size
                self._unwanted.pop(tid, None)
        return removed, freed

    def clean_leftovers(self) -> int:
        """Half-finished files from when Pulsar was closed mid-download. Nothing points at them."""
        known = self.db.download_files()
        gone = 0
        for f in self.downloads.folder.iterdir():
            try:
                if f.is_file() and OUR_FILE.match(f.name) and f.name not in known and time.time() - f.stat().st_mtime > 3600:
                    f.unlink()
                    gone += 1
            except OSError:
                continue
        return gone

    async def background(self) -> None:
        try:
            await asyncio.to_thread(self.clean_leftovers)
        except OSError:
            pass
        while True:
            self.wake()
            await asyncio.sleep(CHECK_EVERY)
