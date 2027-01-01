"""Things about your music that MusicBrainz knows: the day an album came out, and the country an artist is from.

Most of it is asked once you open something that needs it (Where your artists are from, Split by decade):
it fills in quietly, most played first, one question every few seconds. Album birthdays look after
themselves: the albums you know best get their date in the background, a few at a time.
"""
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from datetime import date

from .db import _fold, song_key
from . import shape
from .musicbrainz import MusicBrainzError, plain, quoted

log = logging.getLogger("pulsar.facts")
MOST = 400       # of each, in one go
PAUSE = 2.0
FEW, EVERY = 10, 6 * 3600  # album dates in the background: this many, this often


def _alike(a: str, b: str) -> bool:
    a, b = _fold(plain(a)), _fold(plain(b))
    return a == b or (min(len(a), len(b)) > 4 and (a.startswith(b) or b.startswith(a)))


def _yours(a: dict) -> bool:
    """An album you know well enough to wish it a happy birthday."""
    return a["songs"] >= 2 or a["plays"] >= 5


class Facts:
    def __init__(self, past, musicbrainz):
        self.past, self.mb = past, musicbrainz
        self.on: str | None = None
        self.left = 0
        self.failed = False  # MusicBrainz stopped answering the last time
        self._task: asyncio.Task | None = None

    # ---- what's worth knowing ----
    def albums(self) -> dict[str, dict]:
        """{album key: {"name", "artist", "id", "cover", "songs": ones you have, "plays"}}"""
        plays = Counter(p.key for p in self.past.plays())
        out: dict[str, dict] = {}
        for k, t in self.past.songs().items():
            if not t.get("album") or not t.get("artists") or t.get("spoken"):
                continue
            a = out.setdefault(f"{_fold(t['artists'][0])}|{_fold(plain(t['album']))}", {"name": t["album"], "artist": t["artists"][0], "id": None, "cover": None, "songs": 0, "plays": 0})
            a["songs"] += 1
            a["plays"] += plays[k]
            a["id"], a["cover"] = a["id"] or t.get("album_id"), a["cover"] or t.get("cover")
        return out

    def artists(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for p in self.past.plays():
            if k := _fold(p.artist):
                a = out.setdefault(k, {"name": p.artist, "plays": 0})
                a["plays"] += 1
        for t in self.past.songs().values():
            for n in (t.get("artists") or [])[:1]:
                if _fold(n):
                    a = out.setdefault(_fold(n), {"name": n, "plays": 0})
                    a["artist_id"], a["cover"] = a.get("artist_id") or t.get("artist_id"), a.get("cover") or t.get("cover")
        return out

    def dates(self) -> dict[str, str | None]:
        return self.past.get("album_dates", {})

    def countries(self) -> dict[str, str | None]:
        return self.past.get("artist_countries", {})

    def years(self) -> dict[str, int]:
        """{album id or song key: year it came out}"""
        dates, out = self.dates(), {}
        yours = {k: f["year"] for k, f in self.past.get("fixes", {}).items() if f.get("year")}  # years you corrected
        for t in self.past.songs().values():
            if t.get("album") and t.get("artists") and (d := dates.get(f"{_fold(t['artists'][0])}|{_fold(plain(t['album']))}")):
                out[song_key(t)] = int(d[:4])
                if t.get("album_id"):
                    out[t["album_id"]] = int(d[:4])
        for t in self.past.songs().values():
            if t["id"] in yours:
                out[song_key(t)] = yours[t["id"]]
        return out

    # ---- asking ----
    async def _album(self, a: dict) -> str | None:
        d = await self.mb.get("release-group", query=f"releasegroup:{quoted(plain(a['name']))} AND artist:{quoted(a['artist'])}", limit=5)
        days = [g["first-release-date"] for g in d.get("release-groups") or [] if g.get("first-release-date") and _alike(g.get("title") or "", a["name"])]
        return min(days, key=lambda x: (x[:4], -len(x))) if days else None

    async def _artist(self, a: dict) -> str | None:
        return (await self._look(a))[0]

    async def _genres(self, a: dict) -> list[str]:
        return (await self._look(a))[1]

    async def _look(self, a: dict) -> tuple[str | None, list[str]]:
        """Where they're from and what they play: one question answers both."""
        d = await self.mb.get("artist", query=f"artist:{quoted(a['name'])}", limit=3)
        for g in d.get("artists") or []:
            if _alike(g.get("name") or "", a["name"]):
                area = g.get("area") or {}
                if (code := g.get("country") or next(iter(area.get("iso-3166-1-codes") or []), None)) or g.get("tags"):
                    return code, shape.genres_from(g.get("tags"))
        return None, []

    def genres(self) -> dict[str, list[str]]:
        """{artist: their genres}"""
        return self.past.get("artist_genres", {})

    def start(self, what: str) -> dict:
        """what: "albums", "artists" (countries) or "genres"."""
        if self.on == what and self._task and not self._task.done():
            return self.status()
        if self._task and not self._task.done():
            self._task.cancel()
        self.on, self.left, self.failed = what, 0, False
        self.past.put(f"facts_{what}", True)
        self._task = asyncio.get_running_loop().create_task(self._run(what))
        return self.status()

    def status(self) -> dict:
        return {"on": self.on, "left": self.left, "failed": self.failed}

    async def _run(self, what: str) -> None:
        key, ask = {"albums": ("album_dates", self._album), "artists": ("artist_countries", self._artist), "genres": ("artist_genres", self._genres)}[what]
        try:
            wanted = await asyncio.to_thread(self.albums if what == "albums" else self.artists)
            known = self.past.get(key, {})
            todo = sorted((k for k in wanted if k not in known), key=lambda k: (-wanted[k]["plays"], k))[:MOST]
            self.left = len(todo)
            for n, k in enumerate(todo, 1):
                known[k] = await ask(wanted[k])
                self.left = len(todo) - n
                if n % 5 == 0 or not self.left:
                    self.past.put(key, {**self.past.get(key, {}), **known})
                await asyncio.sleep(PAUSE)
        except MusicBrainzError as e:
            self.failed = True
            log.info("Stopped looking things up: %s", e)  # what came in is kept, and the rest is asked next time
        finally:
            if self.on == what:
                self.on, self.left = None, 0

    async def few(self) -> int:
        """The next few album dates for birthdays. How many it asked for."""
        if self._task and not self._task.done():
            return 0  # a page is having something looked up
        albums, known = await asyncio.to_thread(self.albums), self.dates()
        todo = sorted((k for k, a in albums.items() if k not in known and _yours(a)), key=lambda k: (-albums[k]["plays"], k))[:FEW]
        found: dict[str, str | None] = {}
        try:
            for k in todo:
                found[k] = await self._album(albums[k])
                await asyncio.sleep(PAUSE)
        except MusicBrainzError as e:
            log.info("No album dates now: %s", e)
        if found:
            self.past.put("album_dates", {**self.dates(), **found})
        return len(found)

    async def background(self) -> None:
        await asyncio.sleep(300)  # not while the app is starting
        while True:
            try:
                await self.few()
            except Exception as e:
                log.warning("Album dates: %s", e)
            await asyncio.sleep(EVERY)

    # ---- birthdays ----
    def birthdays(self, today: date | None = None, about: int = 0) -> list[dict]:
        """Albums you have at least two songs from that came out on this day in another year."""
        today, dates, out = today or date.today(), self.dates(), []
        for k, a in self.albums().items():
            d = dates.get(k)
            if d and len(d) == 10 and d[5:] == today.strftime("%m-%d") and int(d[:4]) < today.year and _yours(a):
                out.append({**a, "years": today.year - int(d[:4]), "date": d})
        return sorted(out, key=lambda a: -a["plays"])
