"""What an artist really played at a concert, from setlist.fm, as a playlist.

setlist.fm gives every person a free key of their own (setlist.fm/settings/api)."""
from __future__ import annotations

import re

from .db import _fold
from .importers import Wanted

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
