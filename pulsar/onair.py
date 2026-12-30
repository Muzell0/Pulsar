"""Safe for streaming: while it's on, only songs you marked as safe to stream play. Pulsar can't know what Twitch
will mute, so it never guesses: you mark the songs, and anything else asks first."""
from __future__ import annotations

from .db import song_key

WHY = "Not marked safe for streaming"


class OnAir:
    def __init__(self, st):
        self.st = st
        self.once: set[str] = set()
        self._have: tuple = (None, None)  # asked for every song of every list, so it's kept at hand

    def _get(self) -> dict:
        db = self.st.db  # another profile has its own
        if self._have[0] is not db:
            d = self.st.past.get("onair", {})
            self._have = (db, {"on": bool(d.get("on")), "songs": d.get("songs") or {}})
        return self._have[1]

    def _put(self, d: dict) -> None:
        self.st.past.put("onair", d)
        self._have = (self.st.db, d)

    def status(self) -> dict:
        d = self._get()
        return {"on": d["on"], "count": len(d["songs"])}

    def set(self, on: bool) -> dict:
        self._put({**self._get(), "on": on})
        self.once = set()
        p = self.st.player
        if on:
            now = p.current
            if now and self.why(now):
                p.pause()  # it stops here, before it's in the stream
            p.drop_blocked()
        p._broadcast({"type": "onair", **self.status()})
        return self.status()

    def mark(self, tracks: list, safe: bool) -> int:
        d = self._get()
        for t in tracks:
            if safe:
                d["songs"][song_key(t)] = 1
            else:
                d["songs"].pop(song_key(t), None)
        self._put(d)
        if d["on"] and not safe:
            self.st.player.drop_blocked()
        self.st.player._broadcast({"type": "onair", **self.status()})
        return len(tracks)

    def is_safe(self, t) -> bool:
        return song_key(t) in self._get()["songs"]

    def why(self, t) -> str | None:
        d = self._get()
        if not d["on"]:
            return None
        k = song_key(t)
        return None if k in d["songs"] or k in self.once else WHY
