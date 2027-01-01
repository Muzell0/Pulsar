"""Playlists Pulsar makes for you, from what you play (like Spotify's Made for you).

- On repeat: what you've played most this month.
- Throwbacks: what you used to play a lot and haven't lately.
- This time of day: what you usually play around now ("Tuesday evening").
- Daily mixes: up to four, each around some of your top artists: songs you know plus
  similar ones from YouTube Music radio. New every day.
- Weekly discovery: songs you've never played, from artists you've never played or liked. New every
  Monday, and the old weeks stay (id "fresh-finds", and "fresh-finds@2026-51" for an older one).

What other apps played for you counts as played too (past.py). The first three come from your own
history and work offline. The others are built once a
day (or week) and kept in mixes.json, so opening Home doesn't ask YouTube again.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import random
import time
from pathlib import Path

from .db import Database, _fold, song_key
from .models import Track
from .past import Past, Play, between
from .sources.youtube import SourceError

log = logging.getLogger("pulsar.mixes")

DAY = 86400
MIN_SONGS = 5         # a mix with fewer songs than this isn't worth showing
MIX_SIZE = 40
MAX_DAILY = 4
FRESH = 30            # songs in Weekly discovery, and how many of yours it may ask about to find them
KEEP_WEEKS = 52        # how many weeks of discoveries you can go back to
KEEP_WHY = 2000       # how many suggested songs it remembers the reason for
RETRY_AFTER = 15 * 60  # after YouTube didn't answer, leave it alone this long


def _dayparts(hour: int) -> tuple[str, set[int]]:
    if 5 <= hour < 12:
        return "morning", set(range(5, 12))
    if 12 <= hour < 17:
        return "afternoon", set(range(12, 17))
    if 17 <= hour < 22:
        return "evening", set(range(17, 22))
    return "late night", {22, 23, 0, 1, 2, 3, 4}


_week = lambda w: tuple(int(x) for x in w.split("-"))  # noqa: E731
_monday = lambda w: dt.date.fromisocalendar(*_week(w), 1)  # noqa: E731


def _lead(t: Track) -> str:
    return _fold(t.artists[0]) if t.artists else ""


def spread(tracks: list[Track]) -> list[Track]:
    """The same songs, without the same artist twice in a row where that can be helped."""
    left, out = list(tracks), []
    while left:
        last = _lead(out[-1]) if out else None
        i = next((i for i, t in enumerate(left) if _lead(t) != last), 0)
        out.append(left.pop(i))
    return out


class Mixes:
    def __init__(self, db: Database, youtube, data_dir: Path):
        self.db = db
        self.past = Past(lambda: db)  # people.py shares the app's own, so it's read once
        self.youtube = youtube
        self.path = Path(data_dir) / "mixes.json"
        self.ear = None  # ear.py, for Tune the radio
        self._lock = asyncio.Lock()
        self._failed_at = 0.0
        self.why: dict[str, dict] = self._load().get("why", {})  # song id -> the song of yours it came from

    async def _near(self, seed: Track, limit: int = 25) -> list[Track]:
        """Songs like this one, remembering which song each came from (Why this song?)."""
        found = await self.youtube.radio(seed.id, limit=limit)
        self.note(seed, found)
        return found

    def note(self, seed: Track, found: list[Track]) -> None:
        for t in found:
            self.why.pop(t.id, None)
            self.why[t.id] = {"title": seed.title, "artists": seed.artists[:2]}
        while len(self.why) > KEEP_WHY:
            self.why.pop(next(iter(self.why)))

    # ---- from your own history -------------------------------------------------------
    def local(self, now: float | None = None) -> list[dict]:
        now = now or time.time()
        plays = self.past.plays()
        year = between(plays, now - 400 * DAY, now + DAY)
        out = []

        def add(mid: str, name: str, desc: str, tracks: list[Track]) -> None:
            if len(tracks) >= MIN_SONGS:
                out.append({"id": mid, "name": name, "description": desc, "tracks": tracks})

        month = between(year, now - 30 * DAY, now + DAY)
        add("on-repeat", "On repeat", "The songs you can't stop playing this month", self._top(month, 30, at_least=2))

        lately = {p.key for p in year if p.at >= now - 45 * DAY}
        old = [p for p in plays if p.at < now - 45 * DAY and p.key not in lately]
        add("throwbacks", "Throwbacks", "Songs you used to play a lot", self._top(old, 30, at_least=2))

        here = dt.datetime.fromtimestamp(now)
        part, hours = _dayparts(here.hour)
        same = [p for p in year if dt.datetime.fromtimestamp(p.at).hour in hours]
        day = here if here.hour >= 5 else here - dt.timedelta(days=1)  # 2am still belongs to the night before
        add("right-now", f"{day:%A} {part}", f"What you usually play in the {part}" if part != "late night"
            else "What you usually play late at night", spread(self._top(same, 30)))
        return out

    def _top(self, plays: list[Play], count: int, at_least: int = 1) -> list[Track]:
        """Most played first; ties go to the one played more recently. Songs Pulsar only knows by name
        from another app's history are left out: a mix has to play right away."""
        n: dict[str, int] = {}
        last: dict[str, Play] = {}
        for p in plays:
            n[p.key] = n.get(p.key, 0) + 1
            if p.track or p.key not in last or not last[p.key].track:
                last[p.key] = p
        out = []
        for k in sorted((k for k in n if n[k] >= at_least), key=lambda k: (-n[k], -last[k].at)):
            if len(out) == count:
                break
            if not (t := self.past.song(last[k])).get("lookup"):
                out.append(Track.model_validate(t))
        return out

    # ---- with help from YouTube Music ------------------------------------------------
    async def all(self) -> list[dict]:
        """Every mix there is right now, building today's if that hasn't happened yet."""
        local = await asyncio.to_thread(self.local)
        async with self._lock:  # two devices opening Home at once build them once
            made = await self._made()
        return [m for m in local if m["id"] == "right-now"] + made + [m for m in local if m["id"] != "right-now"]

    async def get(self, mid: str) -> dict | None:
        if mid.startswith("fresh-finds@"):
            week = mid.partition("@")[2]
            tracks = self._load().get("weeks", {}).get(week)
            return {"id": mid, "name": "Weekly discovery", "description": f"What was new to you the week of {_monday(week):%B} {_monday(week).day}",
                    "tracks": [Track.model_validate(t) for t in tracks]} if tracks else None
        return next((m for m in await self.all() if m["id"] == mid), None)

    def weeks(self) -> list[dict]:
        """The weeks of discoveries there are, newest first, this week's too."""
        d = self._load()
        now = [{"id": "fresh-finds", "monday": _monday(d["week"]).isoformat()}] if d.get("fresh") and d.get("week") else []
        return now + [{"id": f"fresh-finds@{w}", "monday": _monday(w).isoformat()} for w in sorted(d.get("weeks", {}), key=_week, reverse=True)]

    async def _made(self) -> list[dict]:
        today = dt.date.today()
        day, week = today.isoformat(), "{}-{}".format(*today.isocalendar()[:2])
        saved = self._load()
        if (saved.get("day") != day or saved.get("week") != week) and time.time() - self._failed_at > RETRY_AFTER:
            try:
                if saved.get("day") != day:
                    daily = await self._build_daily()
                    if daily:
                        saved.update(day=day, daily=daily)
                if saved.get("week") != week:
                    fresh = await self._build_fresh()
                    if fresh:
                        old = {saved["week"]: saved["fresh"]["tracks"]} if saved.get("fresh") and saved.get("week") else {}
                        weeks = {**saved.get("weeks", {}), **old}
                        saved.update(week=week, fresh=fresh, weeks={k: weeks[k] for k in sorted(weeks, key=_week)[-KEEP_WEEKS:]})
                self._save({**saved, "why": self.why})
            except SourceError as e:
                self._failed_at = time.time()  # offline or blocked: yesterday's mixes still play
                log.info("Mixes not built: %s", e)
        mixes = [*saved.get("daily", []), *([saved["fresh"]] if saved.get("fresh") else [])]
        out = []
        for m in mixes:
            tracks = self.db.radio_filter([Track.model_validate(t) for t in m["tracks"]])
            if len(tracks) >= MIN_SONGS:
                if m["id"] == "fresh-finds":  # as many as there really are
                    m = {**m, "description": f"{len(tracks)} songs by artists you haven't played yet. New every Monday"}
                out.append({**m, "tracks": tracks})
        return out

    def _seeds(self) -> list[Track]:
        """YouTube songs that say the most about your taste: most played, then newest likes."""
        plays = between(self.past.plays(), time.time() - 90 * DAY, time.time() + DAY)
        seen, out = set(), []
        for t in [*self._top(plays, 60), *self.db.likes()[:60]]:
            if t.source == "youtube" and t.artists and t.id not in seen:
                seen.add(t.id)
                out.append(t)
        return out

    async def _build_daily(self) -> list[dict]:
        seeds = await asyncio.to_thread(self._seeds)
        by_artist: dict[str, list[Track]] = {}
        for t in seeds:
            by_artist.setdefault(_lead(t), []).append(t)
        left, mixes = list(by_artist), []
        while left and len(mixes) < MAX_DAILY:
            first = left.pop(0)
            seed = random.choice(by_artist[first][:3])
            similar = await self._near(seed, MIX_SIZE)
            # your other artists that YouTube Music plays next to this one go in the same mix
            near = {_fold(a) for t in similar for a in t.artists}
            group = [first, *[a for a in left if a in near][:4]]
            left = [a for a in left if a not in group]
            known = [t for a in group for t in by_artist[a][:6]]
            random.shuffle(known)
            tracks = _weave(known[:18], similar, MIX_SIZE)
            if len(tracks) < MIN_SONGS:
                continue
            names = list(dict.fromkeys([by_artist[a][0].artists[0] for a in group]
                                       + [t.artists[0] for t in similar if t.artists]))[:3]
            n = len(mixes) + 1
            mixes.append({"id": f"daily-{n}", "name": f"Daily mix {n}", "description": f"{', '.join(names)} and more",
                          "tracks": [t.model_dump() for t in spread(tracks)]})
        return mixes

    async def _build_fresh(self) -> dict | None:
        seeds = await asyncio.to_thread(self._seeds)
        if not seeds:
            return None
        likes = await asyncio.to_thread(self.db.likes)
        await asyncio.to_thread(self.past.plays)  # read away from the event loop: a long history takes a moment
        known = self.past.ever().keys() | {song_key(t) for t in likes}
        artists = self.past.ever_artists() | {_fold(a) for t in likes for a in t.artists}
        found: dict[str, Track] = {}
        per_artist: dict[str, int] = {}
        for n, seed in enumerate(random.sample(seeds, min(FRESH, len(seeds)))):
            if len(found) >= FRESH and n >= 5:  # at least five songs of yours, so it isn't all one corner
                break
            try:
                near = await self._near(seed, 50)
            except SourceError:
                if len(found) < MIN_SONGS:
                    raise
                break  # what it has is a good week already
            for t in near:
                a, k = _lead(t), song_key(t)
                if k in known or k in found or any(_fold(x) in artists for x in t.artists) or per_artist.get(a, 0) >= 2:
                    continue
                found[k] = t
                per_artist[a] = per_artist.get(a, 0) + 1
        tracks = list(found.values())
        random.shuffle(tracks)
        if len(tracks) < MIN_SONGS:
            self._failed_at = time.time()  # asking again on every visit wouldn't find more
            return None
        return {"id": "fresh-finds", "name": "Weekly discovery", "description": "", "tracks": [t.model_dump() for t in spread(tracks[:FRESH])]}

    async def similar_to(self, tracks: list[Track], count: int = 10, seeds: int = 3) -> list[Track]:
        """Songs that would fit with these and aren't among them (under a playlist, smart
        shuffle, autoplay). Songs that aren't on YouTube are looked up there first."""
        pool = [t for t in tracks if t.source == "youtube"]
        picks = random.sample(pool, min(seeds, len(pool)))
        if not picks and tracks:
            t = random.choice(tracks)
            picks = (await self.youtube.search(f"{t.title} {' '.join(t.artists[:1])}".strip(), limit=1))[:1]
        have = {t.id for t in tracks} | {(_fold(t.title), _lead(t)) for t in tracks}
        lists = await asyncio.gather(*(self._near(t, 50 if self.ear and self.ear.tuned() else 25) for t in picks), return_exceptions=True)
        good = [x for x in lists if not isinstance(x, BaseException)]
        if lists and not good:
            raise lists[0]
        out: list[Track] = []
        for i in range(max((len(x) for x in good), default=0)):  # take turns between the seeds
            for x in good:
                if i < len(x) and x[i].id not in have and (_fold(x[i].title), _lead(x[i])) not in have:
                    have |= {x[i].id, (_fold(x[i].title), _lead(x[i]))}
                    out.append(x[i])
        out = self.db.radio_filter(out)
        if not self.ear or not self.ear.tuned():
            return out[:count]
        ids = {t.id for t in tracks}
        return [t for t in self.ear.tune(out, count + 5, tracks) if t.id not in ids][:count]

    # ---- the saved file ----------------------------------------------------------------
    def _load(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, d: dict) -> None:
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(d), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass  # they get built again next time


def _weave(known: list[Track], similar: list[Track], size: int) -> list[Track]:
    """Two songs you know, one you might not, and so on."""
    known, seen, out = list(known), set(), []
    ids = {t.id for t in known}
    new = [t for t in similar if t.id not in ids]
    while (known or new) and len(out) < size:
        for t in [*known[:2], *new[:1]]:
            if t.id not in seen:
                seen.add(t.id)
                out.append(t)
        known, new = known[2:], new[1:]
    return out[:size]
