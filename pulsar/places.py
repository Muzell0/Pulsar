"""Where you were when a song played. Off until you turn it on, and it never leaves this PC.

A phone or a laptop says where it is while it's the speaker (its browser asks you first), or you pick a
place yourself. Being near a place you know counts as being there; anywhere else makes a new one you can name.
"""
from __future__ import annotations

import json
import math
import time
import uuid
from bisect import bisect_left
from collections import Counter

NEAR = 250           # meters
FRESH = 45 * 60      # a place someone sent longer ago than this isn't where you are anymore
SCHEMA = """
CREATE TABLE IF NOT EXISTS places (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    lat REAL,
    lon REAL,
    added_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS play_places (
    at REAL NOT NULL,           -- the same moment as in history, give or take a second
    place TEXT NOT NULL REFERENCES places(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS play_places_at ON play_places(at);
"""


def meters(a: float, b: float, c: float, d: float) -> float:
    x = math.radians(d - b) * math.cos(math.radians((a + c) / 2))
    return 6371000 * math.hypot(x, math.radians(c - a))


class Places:
    def __init__(self, db, past):
        self.db, self.past = db, past
        self._here: tuple[str, str, float] | None = None   # (whose database, place, when)

    @property
    def on(self) -> bool:
        return bool(self.past.get("places_on"))

    def turn(self, on: bool) -> None:
        self.past.put("places_on", bool(on))
        if not on:
            self._here = None

    def _rows(self) -> list[dict]:
        with self.db().conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM places ORDER BY added_at")]

    def here(self, lat: float, lon: float) -> dict:
        """The phone says where it is. Kept to about 100 meters."""
        lat, lon = round(lat, 3), round(lon, 3)
        known = [p for p in self._rows() if p["lat"] is not None]
        p = min(known, key=lambda p: meters(lat, lon, p["lat"], p["lon"]), default=None)
        if p is None or meters(lat, lon, p["lat"], p["lon"]) > NEAR:
            p = self._make("", lat, lon)
        return self._at(p)

    def _make(self, name: str, lat=None, lon=None) -> dict:
        p = {"id": uuid.uuid4().hex, "name": name, "lat": lat, "lon": lon, "added_at": time.time()}
        with self.db().conn() as c:
            c.execute("INSERT INTO places (id, name, lat, lon, added_at) VALUES (:id, :name, :lat, :lon, :added_at)", p)
        return p

    def _at(self, p: dict) -> dict:
        self._here = (str(self.db().path), p["id"], time.time())
        return p

    def pick(self, name: str) -> dict:
        """You say where you are: "the gym"."""
        name = name.strip()
        p = next((p for p in self._rows() if p["name"].lower() == name.lower()), None) or self._make(name)
        self.past.put("place_picked", p["id"])
        return self._at(p)

    def leave(self) -> None:
        self._here = None
        self.past.put("place_picked", None)

    def now(self) -> str | None:
        if not self.on:
            return None
        if self._here and self._here[0] == str(self.db().path) and time.time() - self._here[2] < FRESH:
            return self._here[1]
        return self.past.get("place_picked")  # one you picked holds until you change it

    def started(self) -> None:
        if p := self.now():
            with self.db().conn() as c:
                if c.execute("SELECT 1 FROM places WHERE id = ?", (p,)).fetchone():
                    c.execute("INSERT INTO play_places (at, place) VALUES (?, ?)", (time.time(), p))

    def rename(self, pid: str, name: str) -> None:
        with self.db().conn() as c:
            c.execute("UPDATE places SET name = ? WHERE id = ?", (name.strip()[:80], pid))

    def delete(self, pid: str) -> None:
        with self.db().conn() as c:
            c.execute("DELETE FROM play_places WHERE place = ?", (pid,))
            c.execute("DELETE FROM places WHERE id = ?", (pid,))
        if self.past.get("place_picked") == pid:
            self.past.put("place_picked", None)
        if self._here and self._here[1] == pid:
            self._here = None

    def all(self) -> list[dict]:
        """Every place with what you played there, most first."""
        from .db import skipped
        out, now = [], self.now()
        with self.db().conn() as c:
            when = c.execute("SELECT at, place FROM play_places ORDER BY at").fetchall()
            heard = c.execute("SELECT track, played_at FROM history WHERE played_at >= ? ORDER BY played_at", (when[0]["at"] - 2 if when else time.time(),)).fetchall()
            times, there = [h["played_at"] for h in heard], {}
            for w in when:
                i = bisect_left(times, w["at"] - 2)
                if i < len(times) and times[i] <= w["at"] + 2 and not skipped(heard[i]["track"], times[i], times[i + 1] if i + 1 < len(times) else None):
                    there.setdefault(w["place"], []).append(heard[i])
            for p in self._rows():
                rows = there.get(p["id"], [])
                songs, n = {}, Counter()
                for r in rows:
                    t = json.loads(r["track"])
                    songs[t["id"]] = t
                    n[t["id"]] += 1
                out.append({**p, "plays": len(rows), "here": p["id"] == now, "last": max((r["played_at"] for r in rows), default=None),
                            "tracks": [{**songs[i], "plays": k} for i, k in n.most_common(30)]})
        return sorted(out, key=lambda p: -p["plays"])
