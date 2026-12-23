"""Concerts near you by artists you follow or play a lot, from Ticketmaster.

It needs a free Ticketmaster key of your own (developer.ticketmaster.com). Pulsar's code is public, so
it can't come with one. What leaves this PC: the artists' names and your area go to Ticketmaster, and
the city you typed goes once to Open-Meteo, which turns it into a place on the map.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from pathlib import Path
from typing import Callable

from .db import _fold

log = logging.getLogger("pulsar.concerts")

EVENTS = "https://app.ticketmaster.com/discovery/v2/events.json"
PLACES = "https://geocoding-api.open-meteo.com/v1/search"
CHECK_EVERY = 24 * 3600
LOOK_EVERY = 1800
MAX_ARTISTS = 40
BETWEEN = 0.3            # seconds: Ticketmaster allows a few questions a second
RADII = (10, 25, 50, 100, 200)
KEY = re.compile(r"^[A-Za-z0-9_-]{10,80}$")
_BASE32 = "0123456789bcdefghjkmnpqrstuvwxyz"


class ConcertError(Exception):
    pass


def geohash(lat: float, lon: float, length: int = 7) -> str:
    """How Ticketmaster wants a place: a short code for a square on the map."""
    box, out, bits, ch, even = [[-90.0, 90.0], [-180.0, 180.0]], "", 0, 0, True
    while len(out) < length:
        side, value = (box[1], lon) if even else (box[0], lat)
        mid = (side[0] + side[1]) / 2
        ch = ch * 2 + (value >= mid)
        side[0 if value >= mid else 1] = mid
        even, bits = not even, bits + 1
        if bits == 5:
            out, bits, ch = out + _BASE32[ch], 0, 0
    return out


def _text(d, *path) -> str:
    for p in path:
        d = d[p] if isinstance(d, list) and isinstance(p, int) and len(d) > p else d.get(p) if isinstance(d, dict) else None
    return d if isinstance(d, str) else ""


def parse(data, artist: str) -> list[dict]:
    """The shows in Ticketmaster's answer that this artist really plays (a search also finds tribute
    bands and people with similar names)."""
    out = []
    events = ((data or {}).get("_embedded") or {}).get("events") if isinstance(data, dict) else None
    for e in events or []:
        inside = e.get("_embedded") or {}
        acts = [_text(a, "name") for a in inside.get("attractions") or []]
        if _fold(artist) not in {_fold(a) for a in acts}:
            continue
        day, url = _text(e, "dates", "start", "localDate"), _text(e, "url")
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", day) or not _text(e, "id") or _text(e, "dates", "status", "code") == "cancelled":
            continue
        venue = (inside.get("venues") or [{}])[0]
        where = [_text(venue, "city", "name"), _text(venue, "state", "stateCode") or _text(venue, "country", "countryCode")]
        out.append({"id": _text(e, "id")[:100], "artist": artist, "name": _text(e, "name")[:300], "day": day,
                    "time": _text(e, "dates", "start", "localTime")[:5], "venue": _text(venue, "name")[:200],
                    "city": ", ".join(w for w in where if w)[:200], "with": [a for a in acts if _fold(a) != _fold(artist)][:6],
                    "url": url if url.startswith("https://") else ""})
    return out


class Concerts:
    def __init__(self, db, folder: Path, http: Callable, on_new: Callable[[list[dict]], None] | None = None):
        self.db = db
        self.path = Path(folder) / "concerts.json"
        self.http = http
        self.on_new = on_new
        self.checking = False
        self.error: str | None = None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        self.set = {"key": "", "place": "", "point": "", "radius": 50, "checked": 0.0, **(raw if isinstance(raw, dict) else {})}

    @property
    def ready(self) -> bool:
        return bool(self.set["key"] and self.set["point"])

    def status(self) -> dict:
        return {"ready": self.ready, "has_key": bool(self.set["key"]), "place": self.set["place"], "radius": self.set["radius"],
                "radii": RADII, "checked": self.set["checked"] or None, "checking": self.checking, "error": self.error,
                "unseen": self.db.unseen_concerts()}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.set), encoding="utf-8")
        tmp.replace(self.path)

    async def setup(self, key: str | None, place: str | None, radius: int | None) -> None:
        new = dict(self.set)
        if key is not None:
            if key and not KEY.fullmatch(key.strip()):
                raise ConcertError("That doesn't look like a Ticketmaster key. Copy the Consumer Key from your app there.")
            new["key"] = key.strip()
        if radius is not None:
            new["radius"] = min(RADII, key=lambda r: abs(r - radius))
        if place is not None and place.strip() != self.set["place"]:
            new["place"], new["point"] = await self._find(place.strip()) if place.strip() else ("", "")
        moved = (new["point"], new["radius"]) != (self.set["point"], self.set["radius"])
        self.set = {**new, "checked": 0.0}
        self.error = None
        if moved:
            self.db.clear_concerts()
        self._save()

    async def _find(self, place: str) -> tuple[str, str]:
        name, _, rest = (p.strip() for p in place.partition(","))
        try:
            r = await self.http().get(PLACES, params={"name": name, "count": 20, "language": "en", "format": "json"})
            r.raise_for_status()
            found = r.json().get("results") or []
        except Exception:
            raise ConcertError("Couldn't look up that place. Check your internet and try again.")
        if rest:  # "Portland, Maine": the one whose state or country starts like that
            found = [f for f in found if any(_fold(str(f.get(k) or "")).startswith(_fold(rest)) for k in ("admin1", "country", "country_code"))] or found
        if not found:
            raise ConcertError("Couldn't find that place. Try the nearest bigger city.")
        f = found[0]
        shown = ", ".join(dict.fromkeys(str(f[k]) for k in ("name", "admin1", "country_code") if f.get(k)))
        return shown, geohash(float(f["latitude"]), float(f["longitude"]))

    def artists(self) -> list[str]:
        """Everyone you follow, then who you've played most in the last six months."""
        names = [a["name"] for a in self.db.followed_artists()]
        names += [a["name"] for a in self.db.listening_stats(time.time() - 182 * 86400, MAX_ARTISTS)["top_artists"]]
        return list({_fold(n): n for n in reversed(names) if n}.values())[::-1][:MAX_ARTISTS]

    async def check(self) -> list[dict]:
        if not self.ready or self.checking:
            return []
        self.checking, self.error = True, None
        found: list[dict] = []
        first = not self.set["checked"]
        try:
            for i, artist in enumerate(self.artists()):
                if i:
                    await asyncio.sleep(BETWEEN)
                asked = (self.set["key"], self.set["point"], self.set["radius"])
                try:
                    r = await self.http().get(EVENTS, params={
                        "apikey": asked[0], "keyword": artist, "geoPoint": asked[1], "radius": asked[2], "unit": "miles",
                        "classificationName": "music", "size": 50, "sort": "date,asc"})
                except Exception as e:  # no internet: the rest won't work either
                    log.info("Concert check failed: %s", type(e).__name__)  # (the message can hold the key)
                    self.error = "Couldn't reach Ticketmaster. Pulsar tries again later."
                    return found
                if r.status_code in (401, 403):
                    self.error = "Ticketmaster didn't accept your key. Check it in the settings below."
                    return found
                if r.status_code == 429:
                    self.error = "Ticketmaster wants a break. Pulsar tries again later."
                    return found
                if r.status_code != 200 or asked != (self.set["key"], self.set["point"], self.set["radius"]):
                    continue
                try:
                    rows = parse(r.json(), artist)
                except (ValueError, AttributeError, TypeError):
                    continue
                found += self.db.save_concerts(rows, [artist])
            self.set["checked"] = time.time()
            self._save()
        finally:
            self.checking = False
        if first:
            self.db.mark_concerts_seen()  # the first look isn't news
        elif found and self.on_new:
            self.on_new(found)
        return found

    async def background(self) -> None:
        await asyncio.sleep(60)
        while True:
            if self.ready and time.time() - self.set["checked"] > CHECK_EVERY:
                try:
                    await self.check()
                except Exception:
                    log.exception("Concert check failed")
            await asyncio.sleep(LOOK_EVERY)
