"""The queue, kept on disk, so a restart or an update brings it back: paused, at the same spot.

Two small files in the profile's own folder. queue.json has the songs (this queue and the one put aside)
and is only written when they change. queue_at.json has the spot, written more often: it's tiny. A queue
made or changed in a private session is never written down.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import threading
import time
from pathlib import Path
from typing import Callable

from .models import Track

log = logging.getLogger("pulsar.leftoff")
SONGS, SPOT = "queue.json", "queue_at.json"
SOON = 1.5      # seconds after a change, so a burst of them is one write
WHILE = 20.0    # and this often while a song plays, for the spot in it


def _put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _pack(kept: dict) -> dict:
    source = kept["source"]
    return {"queue": [t.model_dump(exclude_none=True) for t in kept["queue"]], "keys": kept["keys"], "index": kept["index"],
            "source": [source[0], sorted(source[1])] if source else None, "suggested": kept["suggested"],
            "position": round(kept["position"], 1), "finish": kept["finish"], "once": kept["once"]}


def _unpack(d: dict) -> dict:
    """ValueError, KeyError or TypeError when it makes no sense."""
    queue, keys, index = [Track.model_validate(t) for t in d["queue"]], [float(k) for k in d["keys"]], int(d["index"])
    position, source = float(d["position"]), d.get("source")
    if len(keys) != len(queue) or not -1 <= index < len(queue) or not math.isfinite(position):
        raise ValueError("a queue that doesn't add up")
    return {"queue": queue, "keys": keys, "index": index, "position": max(0.0, position), "source": (dict(source[0]), frozenset(source[1])) if source else None,
            "suggested": dict(d.get("suggested") or {}), "finish": d.get("finish"), "once": d.get("once"), "unwritten": False, "private": False, "other": None}


class LeftOff:
    def __init__(self, player, folder: Path, instead: Callable[[], dict | None] = lambda: None):
        """instead: your own queue while something else borrows the player (gaming.py)."""
        self.player, self.folder, self.instead = player, Path(folder), instead
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ready = False        # nothing is written before the old queue was read, or it would be lost
        self._timer: asyncio.TimerHandle | None = None
        self._due = math.inf
        self._songs: tuple | None = None   # which songs are in queue.json now
        self._spot: dict = {}
        self._stamp = 0.0
        self._lock, self._turn = threading.Lock(), 0
        self._last = {SONGS: 0, SPOT: 0}   # the newest turn on disk: writes can overtake each other
        player.on_keep = self.touch

    # ---- reading ----
    def read(self) -> dict | None:
        """What was playing when this profile was last on, in put_away()'s shape."""
        try:
            d = json.loads((self.folder / SONGS).read_text(encoding="utf-8"))
            try:
                at = json.loads((self.folder / SPOT).read_text(encoding="utf-8"))
                d |= at if at["stamp"] == d["stamp"] else {}
            except (OSError, ValueError, KeyError, TypeError):
                pass  # it starts from where the songs were last written then
            kept = _unpack(d)
            kept["other"] = _unpack(d["other"]) if d.get("other") else None
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            return None
        return kept if kept["queue"] or kept["other"] else None

    async def start(self) -> None:
        """Reads it in the background, so Pulsar opens as quickly as ever."""
        self._loop, folder = asyncio.get_running_loop(), self.folder
        try:
            kept = await asyncio.to_thread(self.read)
        finally:
            self._ready = True
        p = self.player
        if kept and folder == self.folder and not p.queue and not p._play_gen:  # nothing was played meanwhile
            p.bring_back({**kept, "private": p.private})
            p.drop_blocked()
        else:
            self.touch()

    # ---- writing ----
    def touch(self, songs: bool = True) -> None:
        """The player changed (songs), or only got further in the song."""
        if self._ready and self._loop and not self._loop.is_closed():
            due = time.monotonic() + (SOON if songs else WHILE)
            if due < self._due:
                self._loop.call_soon_threadsafe(self._arm, due)

    def _arm(self, due: float) -> None:
        if due >= self._due:
            return
        if self._timer:
            self._timer.cancel()
        self._due = due
        self._timer = self._loop.call_later(max(0.0, due - time.monotonic()), self._fire)

    def _fire(self) -> None:
        self._timer, self._due = None, math.inf
        if job := self._job():
            self._loop.run_in_executor(None, self._write, *job)

    def _job(self) -> tuple | None:
        """What has to be written: (turn, folder, songs or None, spot). Quick: the slow part is _write's."""
        p = self.player
        borrowed = self.instead()
        now = borrowed or {**p.as_it_is(), "other": p.other}
        if p.private or now["unwritten"]:
            return None
        other = now["other"] if now["other"] and not now["other"]["unwritten"] else None
        songs = (p._play_gen, p.queue_rev, id(borrowed), id(other), str(self.folder))
        changed = songs != self._songs
        if changed:
            self._songs, self._stamp = songs, time.time()
        spot = {"stamp": self._stamp, "index": now["index"], "position": round(now["position"], 1), "finish": now["finish"], "once": now["once"]}
        if not changed and spot == self._spot:
            return None
        self._spot = spot
        self._turn += 1
        return self._turn, self.folder, {**now, "other": other} if changed else None, spot

    def _write(self, turn: int, folder: Path, kept: dict | None, spot: dict) -> None:
        with self._lock:
            try:
                if kept and turn > self._last[SONGS]:
                    _put(folder / SONGS, json.dumps({**_pack(kept), "stamp": spot["stamp"], "other": _pack(kept["other"]) if kept["other"] else None}, separators=(",", ":")))
                    self._last[SONGS] = turn
                if turn > self._last[SPOT]:
                    _put(folder / SPOT, json.dumps(spot))
                    self._last[SPOT] = turn
            except OSError as e:
                log.info("The queue couldn't be kept: %s", e)

    def flush(self) -> None:
        """Right now: Pulsar closes, or someone else takes over."""
        if self._timer:
            self._timer.cancel()
        self._timer, self._due = None, math.inf
        if self._ready and (job := self._job()):
            self._write(*job)

    def move(self, folder: Path) -> None:
        """Another profile's folder from here on. Call flush() first, while the player still has the old queue."""
        self.folder = Path(folder)
