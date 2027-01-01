"""What an artist really played at a concert, from setlist.fm, as a playlist.

setlist.fm gives every person a free key of their own (setlist.fm/settings/api)."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import defaultdict
from datetime import date, timedelta

from .db import _fold
from .importers import Wanted

log = logging.getLogger("pulsar.setlists")

API = "https://api.setlist.fm/rest/1.0/"
KEY = re.compile(r"[\w-]{20,60}")


class SetlistError(Exception):
    pass


def read(data) -> list[dict]:
    """Newest first: [{id, artist, day, venue, city, tour, songs: [{title, by, note}]}]. Shows nobody wrote down are left out."""
    out = []
    for s in (data or {}).get("setlist") or []:
        songs = []
        for part in (s.get("sets") or {}).get("set") or []:
            for x in part.get("song") or []:
                if x.get("name") and not x.get("tape"):  # tape: played over the speakers before the show
                    songs.append({"title": x["name"], "by": (x.get("cover") or {}).get("name"), "encore": bool(part.get("encore"))})
        d = re.fullmatch(r"(\d\d)-(\d\d)-(\d{4})", s.get("eventDate") or "")
        if not songs or not d:
            continue
        venue = s.get("venue") or {}
        city = venue.get("city") or {}
        out.append({"id": s.get("id"), "artist": (s.get("artist") or {}).get("name") or "", "day": f"{d[3]}-{d[2]}-{d[1]}", "venue": venue.get("name") or "",
                    "city": ", ".join(x for x in (city.get("name"), (city.get("country") or {}).get("name")) if x), "tour": (s.get("tour") or {}).get("name") or "",
                    "url": s.get("url") or "", "songs": songs})
    return out


class Setlists:
    def __init__(self, past, http):
        self.past, self.http = past, http

    @property
    def key(self) -> str:
        return self.past.get("setlistfm") or ""

    def set_key(self, key: str) -> None:
        if key and not KEY.fullmatch(key):
            raise SetlistError("That doesn't look like a setlist.fm key")
        self.past.put("setlistfm", key)

    async def of(self, artist: str, year: str = "", day: str = "") -> list[dict]:
        if not self.key:
            raise SetlistError("Add your setlist.fm key first")
        q = {"artistName": artist, "p": 1}
        if day:
            y, m, d = day.split("-")
            q["date"] = f"{d}-{m}-{y}"
        elif year:
            q["year"] = year
        try:
            r = await self.http().get(API + "search/setlists", params=q, headers={"x-api-key": self.key, "Accept": "application/json"}, timeout=20)
        except Exception:
            raise SetlistError("setlist.fm didn't answer. Try again in a moment.")
        if r.status_code == 404:
            return []
        if r.status_code in (401, 403):
            raise SetlistError("setlist.fm didn't accept your key")
        if r.status_code != 200:
            raise SetlistError("setlist.fm is busy. Try again in a moment.")
        return [s for s in read(r.json()) if _fold(s["artist"]) == _fold(artist)]


def wanted(show: dict) -> list[Wanted]:
    return [Wanted(s["title"], [s["by"] or show["artist"]]) for s in show["songs"]]


# ---- getting ready for a show ----
def likely(shows: list[dict], most: int = 10) -> list[dict]:
    """What they'll probably play: songs from at least two in five of the latest shows, in the order they usually come."""
    shows = [s for s in shows if len(s["songs"]) >= 5][:most]
    if not shows:
        return []
    seen: dict[str, dict] = {}
    at = defaultdict(list)
    for s in shows:
        for i, x in enumerate(s["songs"]):
            k = _fold(x["title"])
            if len(at[k]) < shows.index(s) + 1:
                seen.setdefault(k, x)
                at[k].append(i / len(s["songs"]))
    often = [k for k in seen if len(at[k]) >= max(1, len(shows) * .4)]
    return [{**seen[k], "shows": len(at[k]), "of": len(shows)} for k in sorted(often, key=lambda k: sum(at[k]) / len(at[k]))][:45]


class Ready:
    """Two weeks before a show you're going to, the likely setlist becomes a playlist."""

    DAYS = 14

    def __init__(self, st, today=date.today):
        self.st, self.today = st, today
        self.busy: set[str] = set()
        self._later: dict[str, float] = {}  # {gig id: when to try again}, after one that didn't work

    def made(self) -> dict[str, str]:
        """{gig id: its playlist}, for the ones that are done."""
        have = {p["id"] for p in self.st.db.playlists()}
        return {g: p for g, p in self.st.past.get("ready", {}).items() if p in have}

    async def make(self, gig: dict) -> dict:
        """Looks it up now. {"songs": how many, "from": how many shows it's from}. Nothing on setlist.fm: their most
        played songs, and "why" says what was wrong: no key yet ("key"), no answer ("down") or no setlist ("none")."""
        shows, why = [], "none" if self.st.setlists.key else "key"
        if self.st.setlists.key:
            try:
                shows = await self.st.setlists.of(gig["artist"])
            except SetlistError as e:
                log.info("Get ready: %s", e)
                why = "down"
        songs = likely(shows)
        name = f"Get ready: {gig['artist']}"[:120]
        self.busy.add(gig["id"])
        if songs:
            job = self.st.importer.start(name, [(name, wanted({"artist": gig["artist"], "songs": songs}))])
            asyncio.get_running_loop().create_task(self._after(gig["id"], job))
            return {"songs": len(songs), "from": songs[0]["of"]}
        try:
            found = await self.st.youtube.search(gig["artist"], limit=40)
            top = [t for t in found if any(_fold(a) == _fold(gig["artist"]) for a in t.artists)][:20]
            if not top:
                raise SetlistError(f"Couldn't find songs by {gig['artist']}")
            self._put(gig["id"], self.st.db.create_playlist(name, tracks=top))
            self.st.player._broadcast({"type": "synced"})
            return {"songs": len(top), "from": 0, "why": why}
        finally:
            self.busy.discard(gig["id"])

    def _put(self, gid: str, pid: str) -> None:
        self.st.past.put("ready", {**self.st.past.get("ready", {}), gid: pid})

    async def _after(self, gid: str, job) -> None:
        try:
            for _ in range(600):
                if job.status in ("done", "failed"):
                    break
                await asyncio.sleep(1)
            if job.playlist_ids:
                self._put(gid, job.playlist_ids[0])
                self.st.player._broadcast({"type": "synced"})
            else:
                self._later[gid] = time.time() + 6 * 3600
        finally:
            self.busy.discard(gid)

    async def look(self) -> list[str]:
        out, done = [], self.st.past.get("ready", {})  # one you deleted doesn't come back
        for g in self.st.gigs.all(coming=True):
            if g["id"] in done or g["id"] in self.busy or self._later.get(g["id"], 0) > time.time() or date.fromisoformat(g["day"]) - self.today() > timedelta(days=self.DAYS):
                continue
            try:
                got = await self.make(g)
            except Exception as e:  # the concerts after it still get theirs
                log.info("Get ready for %s: %s", g["artist"], e)
                self._later[g["id"]] = time.time() + 6 * 3600
                continue
            out.append(g["artist"])
            self.st.player._broadcast({"type": "day", "text": f"{g['artist']} is coming up. {got['songs']} songs to know are in your library.", "action": "#/concerts"})
        return out

    async def background(self) -> None:
        while True:
            await asyncio.sleep(1800)
            try:
                await self.look()
            except Exception as e:
                log.info("Get ready for the show: %s", e)
