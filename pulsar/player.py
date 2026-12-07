"""The player brain. It lives on the server, not in a browser tab.

That's the key difference from riff: the queue and "now playing" belong to
Pulsar itself, so any client can control it. A browser tab, your phone, or
Stella over HTTP all send the same commands, and every connected client gets
live updates over Server-Sent Events.

Exactly one connected client is the "output": the one that actually makes
sound. Everyone else is a remote. (Think Spotify Connect, but yours.)
"""
from __future__ import annotations

import asyncio
import random
import time
from typing import Callable, Literal

from .models import Track

Repeat = Literal["off", "all", "one"]
RESTART_THRESHOLD = 3.0  # "previous" restarts the song if we're past this many seconds


class Client:
    def __init__(self, client_id: str, name: str):
        self.id = client_id
        self.name = name
        self.connected_at = time.time()
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=256)


class Player:
    def __init__(self):
        self.queue: list[Track] = []
        self.index: int = -1
        self.playing: bool = False
        self.position: float = 0.0
        self.position_at: float = time.time()
        self.volume: float = 0.8
        self.repeat: Repeat = "off"
        self.output: str | None = None
        self.clients: dict[str, Client] = {}
        self.version: int = 0
        # The queue only goes out to devices when it changed (it can be thousands of songs).
        self.queue_rev: int = 0
        self._queue_key: int = hash(())
        # Hooks the app wires up (history, prefetching).
        self.on_track_start: Callable[[Track], None] | None = None
        self.on_upcoming: Callable[[Track], None] | None = None
        # "Play through Spotify": decides which songs play somewhere else ("spotify"),
        # and hears about every change so it can steer the Spotify app.
        self.router: Callable[[Track], str | None] | None = None
        self.on_change: Callable[[dict], None] | None = None
        self.external_label: str | None = None  # e.g. "Spotify on ANGELO-PC"
        self.is_liked: Callable[[Track], bool] | None = None  # so every device's heart is right

    # ---- read side ---------------------------------------------------------
    @property
    def current(self) -> Track | None:
        return self.queue[self.index] if 0 <= self.index < len(self.queue) else None

    def live_position(self) -> float:
        if self.playing:
            return self.position + (time.time() - self.position_at)
        return self.position

    def snapshot(self, with_queue: bool = True) -> dict:
        out = self.clients.get(self.output) if self.output else None
        snap = {
            "version": self.version,
            "queue_rev": self.queue_rev,
            "index": self.index,
            "current": self.current.model_dump() if self.current else None,
            "playing": self.playing,
            "position": round(self.live_position(), 2),
            "volume": self.volume,
            "repeat": self.repeat,
            "output": {"id": out.id, "name": out.name} if out else None,
            "clients": [{"id": c.id, "name": c.name} for c in self.clients.values()],
            "external": self.external(),
            "current_liked": bool(self.is_liked and self.current and self.is_liked(self.current)),
            "external_label": self.external_label if self.external() else None,
        }
        if with_queue:
            snap["queue"] = [t.model_dump() for t in self.queue]
        return snap

    def external(self) -> str | None:
        """Where the current song plays when it isn't Pulsar's own player (None = Pulsar)."""
        if not self.router or not self.current:
            return None
        try:
            return self.router(self.current)
        except Exception:
            return None

    # ---- clients -----------------------------------------------------------
    def connect(self, client_id: str, name: str) -> Client:
        old = self.clients.get(client_id)
        if old:  # same tab reconnecting: tell the old stream to close
            self._send(old, {"type": "replaced"})
        c = Client(client_id, name)
        self.clients[client_id] = c
        self._changed()
        return c

    def disconnect(self, client: Client) -> None:
        if self.clients.get(client.id) is not client:
            return  # already replaced by a reconnect
        del self.clients[client.id]
        if self.output == client.id:
            self.output = None
            self._freeze(playing=False)
        self._changed()

    def set_output(self, client_id: str) -> None:
        if client_id not in self.clients:
            raise KeyError("That device isn't connected")
        if self.output != client_id:
            self._freeze(self.playing)
            self.output = client_id
            self._changed()

    def _ensure_output(self, requester: str | None) -> None:
        if self.output in self.clients:
            return
        if requester in self.clients:
            self.output = requester
        elif self.clients:  # e.g. Stella asked: use the most recently opened tab
            self.output = max(self.clients.values(), key=lambda c: c.connected_at).id
        else:
            self.output = None

    # ---- queue commands ----------------------------------------------------
    def play(self, tracks: list[Track], start: int = 0, requester: str | None = None) -> None:
        """Replace the queue with `tracks` and start at `start`."""
        if not tracks:
            raise ValueError("Nothing to play")
        self.queue = list(tracks)
        self._ensure_output(requester)
        self._start(max(0, min(start, len(tracks) - 1)))

    def play_next(self, tracks: list[Track], requester: str | None = None) -> None:
        if self.current is None:
            return self.play(tracks, requester=requester)
        at = self.index + 1
        self.queue[at:at] = tracks
        self._changed()
        self._announce_upcoming()

    def add(self, tracks: list[Track], requester: str | None = None) -> None:
        was_empty = self.current is None
        self.queue.extend(tracks)
        if was_empty:
            self._ensure_output(requester)
            self._start(len(self.queue) - len(tracks))
        else:
            self._changed()
            self._announce_upcoming()

    def jump(self, i: int, requester: str | None = None) -> None:
        if not 0 <= i < len(self.queue):
            raise IndexError("No song at that spot in the queue")
        self._ensure_output(requester)
        self._start(i)

    def remove(self, i: int) -> None:
        if not 0 <= i < len(self.queue):
            raise IndexError("No song at that spot in the queue")
        removing_current = i == self.index
        del self.queue[i]
        if i < self.index:
            self.index -= 1
        if removing_current:
            if self.index < len(self.queue):
                return self._start(self.index, autoplay=self.playing)
            self.index = len(self.queue) - 1 if self.queue else -1
            self._freeze(playing=False)
        self._changed()

    def move(self, src: int, dst: int) -> None:
        n = len(self.queue)
        if not (0 <= src < n and 0 <= dst < n):
            raise IndexError("Queue position out of range")
        track = self.queue.pop(src)
        self.queue.insert(dst, track)
        if self.index == src:
            self.index = dst
        elif src < self.index <= dst:
            self.index -= 1
        elif dst <= self.index < src:
            self.index += 1
        self._changed()
        self._announce_upcoming()

    def clear(self, keep_current: bool = True) -> None:
        if keep_current and self.current:
            self.queue = [self.current]
            self.index = 0
        else:
            self.queue, self.index = [], -1
            self._freeze(playing=False)
        self._changed()

    def shuffle_upcoming(self) -> None:
        upcoming = self.queue[self.index + 1 :]
        random.shuffle(upcoming)
        self.queue[self.index + 1 :] = upcoming
        self._changed()
        self._announce_upcoming()

    # ---- transport -----------------------------------------------------------
    def next(self, requester: str | None = None) -> None:
        if not self.queue:
            return
        if self.index + 1 < len(self.queue):
            self._start(self.index + 1)
        elif self.repeat == "all":
            self._start(0)
        else:  # end of the queue: stop on the last song
            self._freeze(playing=False)
            self.position = 0.0
            self._changed()

    def previous(self) -> None:
        if self.current is None:
            return
        if self.live_position() > RESTART_THRESHOLD or self.index == 0:
            return self.seek(0)
        self._start(self.index - 1)

    def ended(self, client_id: str) -> None:
        """The output device finished the song."""
        if client_id != self.output:
            return
        if self.repeat == "one":
            self.seek(0)
            self.resume(client_id)
        else:
            self.next()

    def pause(self) -> None:
        if self.playing:
            self._freeze(playing=False)
            self._changed()

    def resume(self, requester: str | None = None) -> None:
        if self.current and not self.playing:
            self._ensure_output(requester)
            self._freeze(playing=True)
            self._changed()

    def toggle(self, requester: str | None = None) -> None:
        self.pause() if self.playing else self.resume(requester)

    def seek(self, seconds: float) -> None:
        if self.current is None:
            return
        dur = self.current.duration
        seconds = max(0.0, float(seconds))
        if dur:
            seconds = min(seconds, max(0.0, dur - 0.5))
        self.position, self.position_at = seconds, time.time()
        self._changed(extra={"seek": seconds})

    def set_volume(self, v: float) -> None:
        self.volume = max(0.0, min(1.0, float(v)))
        self._changed()

    def set_repeat(self, mode: Repeat) -> None:
        if mode not in ("off", "all", "one"):
            raise ValueError("repeat must be off, all or one")
        self.repeat = mode
        self._changed()

    def external_progress(self, position: float, playing: bool) -> None:
        """Where the Spotify app really is (like report(), from the Spotify side)."""
        self.position, self.position_at = max(0.0, float(position)), time.time()
        if playing != self.playing:
            self.playing = playing
            self._changed()
        else:
            self._broadcast({"type": "position", "position": self.position, "playing": self.playing})

    def external_ended(self) -> None:
        if self.repeat == "one":
            self.seek(0)
            self._freeze(playing=True)
            self._changed()
        else:
            self.next()

    def report(self, client_id: str, position: float, playing: bool) -> None:
        """The output device tells us where it really is (keeps remotes in sync)."""
        if client_id != self.output:
            return
        self.position, self.position_at = max(0.0, float(position)), time.time()
        if playing != self.playing:
            self.playing = playing
            self._changed()
        else:
            self._broadcast({"type": "position", "position": self.position, "playing": self.playing})

    # ---- internals -----------------------------------------------------------
    def _start(self, i: int, autoplay: bool = True) -> None:
        self.index = i
        self.position, self.position_at = 0.0, time.time()
        self.playing = autoplay and self.output is not None
        self._changed()
        if self.current and self.on_track_start:
            self.on_track_start(self.current)
        self._announce_upcoming()

    def _announce_upcoming(self) -> None:
        """Get the next two songs ready, so skipping (even twice) starts right away."""
        if not self.on_upcoming:
            return
        for i in (self.index + 1, self.index + 2):
            if 0 <= i < len(self.queue) and self.queue[i].id != (self.current.id if self.current else None):
                self.on_upcoming(self.queue[i])

    def _freeze(self, playing: bool) -> None:
        """Pin the live position before changing play state."""
        self.position, self.position_at = self.live_position(), time.time()
        self.playing = playing

    def _changed(self, extra: dict | None = None) -> None:
        self.version += 1
        key = hash(tuple(t.id for t in self.queue))  # quick even for thousands of songs
        queue_changed = key != self._queue_key
        if queue_changed:
            self._queue_key = key
            self.queue_rev += 1
        msg = {"type": "state", "state": self.snapshot(with_queue=queue_changed)}
        if extra:
            msg.update(extra)
        self._broadcast(msg)
        if self.on_change:
            try:
                self.on_change(extra or {})
            except Exception:
                pass

    def _broadcast(self, msg: dict) -> None:
        for c in list(self.clients.values()):
            self._send(c, msg)

    @staticmethod
    def _send(c: Client, msg: dict) -> None:
        try:
            c.queue.put_nowait(msg)
        except asyncio.QueueFull:
            pass  # a stuck client misses updates; the next full state catches it up
