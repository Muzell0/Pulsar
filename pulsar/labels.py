"""Follow a record label the way you follow an artist: what it put out lately, from MusicBrainz."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import date, timedelta

from .musicbrainz import MusicBrainz, MusicBrainzError, plain, quoted

log = logging.getLogger("pulsar.labels")

CHECK_EVERY = 12 * 3600
LOOK_BACK = 120  # days of releases a label shows


def releases_from(d: dict, label: dict) -> list[dict]:
    """One per album, however many countries and formats it came out in."""
    out: dict[str, dict] = {}
    for r in d.get("releases") or []:
        group, day = r.get("release-group") or {}, r.get("date") or ""
        artist = "".join(f"{a.get('name') or ''}{a.get('joinphrase') or ''}" for a in r.get("artist-credit") or [])
        if not group.get("id") or not artist or len(day) < 7:
            continue
        row = {"id": group["id"], "title": r.get("title") or "", "artist": artist, "date": day,
               "kind": group.get("primary-type") or "Release", "label": label["name"],
               "cover": f"https://coverartarchive.org/release-group/{group['id']}/front-250"}
        if group["id"] not in out or day < out[group["id"]]["date"]:
            out[group["id"]] = row
    return sorted(out.values(), key=lambda r: r["date"], reverse=True)


class Labels:
    """The labels you follow and their newest releases, kept with your profile."""

    def __init__(self, past, mb: MusicBrainz):
        self.past = past
        self.mb = mb
        self._busy = asyncio.Lock()

    def all(self) -> list[dict]:
        return self.past.get("labels", [])

    async def search(self, name: str) -> list[dict]:
        d = await self.mb.get("label", query=name, limit=8)
        return [{"id": x["id"], "name": x["name"], "about": ", ".join(filter(None, [
            x.get("disambiguation"), (x.get("area") or {}).get("name"), ((x.get("life-span") or {}).get("begin") or "")[:4]]))}
            for x in d.get("labels") or []]

    async def of_album(self, album: str, artist: str) -> list[dict]:
        d = await self.mb.get("release", query=f"release:{quoted(plain(album))} AND artist:{quoted(artist)}", limit=10)
        found: dict[str, dict] = {}
        for r in d.get("releases") or []:
            if r.get("score", 100) < 85:
                continue
            for x in r.get("label-info") or []:
                if (lab := x.get("label") or {}).get("id") and lab.get("name") != "[no label]":
                    found.setdefault(lab["id"], {"id": lab["id"], "name": lab["name"]})
        return list(found.values())[:6]

    async def follow(self, lid: str, name: str) -> dict:
        rows = [x for x in self.all() if x["id"] != lid]
        new = {"id": lid, "name": name, "checked_at": 0, "releases": []}
        self.past.put("labels", [*rows, new])
        await self.check(lid)
        return next(x for x in self.all() if x["id"] == lid)

    def mark_looked(self, ids: list[str]) -> None:
        """What these had out is noted: from now on, more than that is news (releases.py)."""
        if any(x["id"] in ids and not x.get("looked") for x in self.all()):
            self.past.put("labels", [{**x, "looked": True} if x["id"] in ids else x for x in self.all()])

    def unfollow(self, lid: str) -> None:
        self.past.put("labels", [x for x in self.all() if x["id"] != lid])

    async def check(self, only: str | None = None, force: bool = False) -> None:
        async with self._busy:
            since = (date.today() - timedelta(days=LOOK_BACK)).isoformat()
            for lab in self.all():
                if only and lab["id"] != only or not force and time.time() - lab["checked_at"] < CHECK_EVERY:
                    continue
                try:
                    d = await self.mb.get("release", query=f"laid:{lab['id']} AND date:[{since} TO *] AND status:official", limit=100)
                except MusicBrainzError as e:
                    log.info("%s: %s", lab["name"], e)
                    continue
                today = date.today().isoformat()
                fresh = {"checked_at": time.time(), "releases": [r for r in releases_from(d, lab) if r["date"] <= today][:40]}
                self.past.put("labels", [{**x, **fresh} if x["id"] == lab["id"] else x for x in self.all()])  # it may have changed meanwhile

    def newest(self, n: int = 40) -> list[dict]:
        out = {r["id"]: r for x in self.all() for r in x["releases"]}
        return sorted(out.values(), key=lambda r: r["date"], reverse=True)[:n]
