"""The DJ: a few songs at a time, each set for a reason, and a voice that says what the reason is.

Everything it says comes from your own listening (past.py, likes), so it's true, and it's worked out here:
nothing about you is sent anywhere. The voice is the device's own (web/js/dj.js). New songs come from the
same place as radio.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from collections import Counter
from datetime import datetime
from typing import Callable

from .models import Track

log = logging.getLogger("pulsar.dj")

DAY = 86400
HREF = "#/dj"
SEASONS = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring", 6: "summer", 7: "summer", 8: "summer", 9: "fall", 10: "fall", 11: "fall"}


def part_of_day(hour: int) -> str:
    return "morning" if 5 <= hour < 12 else "afternoon" if 12 <= hour < 17 else "evening" if 17 <= hour < 22 else "night"


def names(tracks: list[dict], n: int = 3) -> str:
    got = list(dict.fromkeys((t["artists"] or ["someone"])[0] for t in tracks))[:n]
    return got[0] if len(got) == 1 else f"{', '.join(got[:-1])} and {got[-1]}"


def times(n: int) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


def ago(seconds: float) -> str:
    d = seconds / DAY
    return "over a year" if d > 365 else f"about {round(d / 30)} months" if d > 55 else "about a month" if d > 25 else f"{round(d)} days"


class Set:
    """A few songs with something to say about them."""

    def __init__(self, kind: str, songs: list[dict], line: str):
        self.kind, self.songs, self.line = kind, songs, line


def sets(plays: list, likes: list[dict], song: Callable, now: float, rng: random.Random, used: set[str]) -> dict[str, Set]:
    """Every kind of set your history has enough for right now. song(play) gives a song that can play."""
    out: dict[str, Set] = {}
    hour, today = datetime.fromtimestamp(now).hour, datetime.fromtimestamp(now)
    last, count = {}, Counter()
    for p in plays:
        last[p.key] = p
        count[p.key] += 1

    def pick(keys, n=4) -> list[dict]:
        got = []
        for k in keys:
            t = song(last[k])
            if t and not t.get("lookup") and not t.get("spoken") and t["id"] not in used and all(t["id"] != g["id"] for g in got):
                got.append(t)
            if len(got) == n:
                break
        return got

    def shaken(c: Counter, most: int) -> list[str]:  # the top, in an order that isn't always the same
        keys = [k for k, _ in c.most_common(most)]
        rng.shuffle(keys)
        return keys

    lately = Counter(p.key for p in plays if p.at > now - 30 * DAY)
    keys = [k for k in shaken(lately, 20) if lately[k] >= 3]
    if len(got := pick(keys)) >= 3:
        k = next(k for k in keys if song(last[k])["id"] == got[0]["id"])
        out["lately"] = Set("lately", got, rng.choice([
            f"Let's start with what you can't put down. You've played {got[0]['title']} {times(lately[k])} this month.",
            f"These have been on repeat lately. {got[0]['title']} alone, {times(lately[k])} in the last 30 days.",
        ]))

    old = {}
    for p in plays:
        d = datetime.fromtimestamp(p.at)
        if p.at < now - 300 * DAY:
            year = d.year + (d.month == 12)  # December belongs to the winter that follows
            old.setdefault((year, SEASONS[d.month]), Counter())[p.key] += 1
    good = [(when, c) for when, c in old.items() if sum(c.values()) >= 15]
    rng.shuffle(good)
    for (year, season), c in good:
        keys = [k for k in shaken(c, 15) if last[k].at < now - 60 * DAY and c[k] >= 2]
        if len(got := pick(keys)) >= 3:
            out["then"] = Set("then", got, rng.choice([
                f"Now, back to {season} {year}. This is what you were playing then: {names(got)}.",
                f"Remember {season} {year}? You played {got[0]['title']} a lot. Let's go back for a few songs.",
            ]))
            break

    liked = [t for t in likes if t["id"] not in used and not t.get("spoken")]
    keyed = [(t, last.get(_key(t))) for t in liked]
    asleep = [(t, p) for t, p in keyed if p and p.at < now - 90 * DAY]
    if len(asleep) >= 3:
        got = rng.sample(asleep, min(4, len(asleep)))
        out["asleep"] = Set("asleep", [t for t, _ in got], rng.choice([
            f"You liked these, and then forgot about them. It's been {ago(now - got[0][1].at)} since you played {got[0][0]['title']}.",
            f"Time to wake up a few old favorites. The last time you heard {got[0][0]['title']} was {ago(now - got[0][1].at)} ago.",
        ]))

    then = Counter(p.key for p in plays if min(abs(datetime.fromtimestamp(p.at).hour - hour), 24 - abs(datetime.fromtimestamp(p.at).hour - hour)) <= 1)
    keys = [k for k in shaken(then, 40) if then[k] >= 3 and then[k] >= count[k] * .5]
    if len(got := pick(keys)) >= 3:
        when = part_of_day(hour)
        out["hour"] = Set("hour", got, rng.choice([
            f"It's {today.strftime('%A')} {when}, and these are the songs you save for this time of day.",
            f"You mostly play these around {today.strftime('%I').lstrip('0')} {'in the morning' if hour < 12 else 'at night' if hour >= 21 else 'like now'}. {names(got, 2)}, coming up.",
        ]))

    who = Counter(p.artist for p in plays if p.artist)
    top = [a for a, n in who.most_common(12) if n >= 8]
    rng.shuffle(top)
    for a in top:
        if len(got := pick(shaken(Counter({k: n for k, n in count.items() if last[k].artist == a}), 12), 3)) >= 3:
            place = [x for x, _ in who.most_common(12)].index(a) + 1
            first = min(p.at for p in plays if p.artist == a)
            out["artist"] = Set("artist", got, f"Three in a row from {a}, " + (f"your number {place} artist" if place <= 5 else "one of your regulars")
                                + f", with {who[a]} plays since {datetime.fromtimestamp(first).strftime('%B %Y')}.")
            break
    return out


def _key(t: dict) -> str:
    from .past import song_key
    return song_key(t)


HELLO = {"morning": "Good morning.", "afternoon": "Good afternoon.", "evening": "Good evening.", "night": "Still up? Me too."}


class DJ:
    ORDER = ["lately", "new", "then", "artist", "asleep", "hour"]

    def __init__(self, st):
        self.st = st
        self.lines: dict[str, str] = {}
        self.shows: dict[str, dict[str, str]] = {}  # other shows with a voice: {their page: {track id: what to say}}
        self.used: set[str] = set()
        self.recent: list[str] = []  # kinds of sets, so they take turns
        self.rng = random.Random()
        self._busy = asyncio.Lock()

    @property
    def on(self) -> bool:
        s = self.st.player._source
        return bool(s and s[0] and s[0].get("href") == HREF)

    def line(self, tid: str) -> str | None:
        """What to say before this song, by the DJ or by the show that's on."""
        s = self.st.player._source
        return self.lines.get(tid) if self.on else (self.shows.get((s and s[0] or {}).get("href")) or {}).get(tid)

    async def _new(self) -> Set | None:
        """Songs you've never played, next to one you play a lot."""
        plays = self.st.past.plays()
        lately = Counter(p.key for p in plays if p.at > time.time() - 60 * DAY)
        last = {p.key: p for p in plays}
        known = {(p.title.casefold(), p.artist.casefold()) for p in plays}
        seeds = [t for k, _ in lately.most_common(12) if (t := self.st.past.song(last[k])).get("source") == "youtube" and not t.get("lookup")] or [t.model_dump() for t in self.st.db.likes()[:20] if t.source == "youtube"]
        if not seeds:
            return None
        seed = self.rng.choice(seeds)
        found = await self.st.mixes.similar_to([Track(**{k: v for k, v in seed.items() if k in Track.model_fields})], 30, 1)
        fresh = [t.model_dump() for t in found if t.id not in self.used and (t.title.casefold(), (t.artists or [""])[0].casefold()) not in known][:4]
        if len(fresh) < 3:
            return None
        return Set("new", fresh, self.rng.choice([
            f"Now something you haven't heard. I picked these because you keep playing {seed['title']} by {(seed['artists'] or ['them'])[0]}.",
            f"Here's {names(fresh)}. New to you, and close to {seed['title']}, which you play a lot.",
        ]))

    async def make(self, count: int, hello: bool = False) -> list[Track]:
        async with self._busy:
            out: list[Track] = []
            for _ in range(count):
                s = await self._next()
                if not s:
                    break
                self.recent.append(s.kind)
                tracks = [Track(**{k: v for k, v in t.items() if k in Track.model_fields}) for t in s.songs]
                tracks = [t for t in tracks if not self.st.player.blocked(t)]
                if not tracks:
                    continue
                line = s.line
                if hello and not out:
                    line = f"{HELLO[part_of_day(datetime.now().hour)]} {line}"
                self.lines[tracks[0].id] = line
                self.used |= {t.id for t in tracks}
                out += tracks
            return out

    async def _next(self) -> Set | None:
        likes = [t.model_dump() for t in self.st.db.likes()]
        have = await asyncio.to_thread(sets, self.st.past.plays(), likes, self.st.past.song, time.time(), self.rng, self.used)
        order = sorted(self.ORDER, key=lambda k: (max((i for i, r in enumerate(self.recent) if r == k), default=-1), self.ORDER.index(k)))
        for kind in order:
            if kind == "new":
                try:
                    if s := await self._new():
                        return s
                except Exception as e:  # offline: your own songs still work
                    log.info("No new songs for the DJ: %s", e)
            elif kind in have:
                return have[kind]
        left = [t for t in likes if t["id"] not in self.used]
        if len(left) >= 3:
            got = self.rng.sample(left, min(4, len(left)))
            return Set("liked", got, f"A few from your Liked Songs, with {names(got)}.")
        return None

    async def start(self, requester: str | None = None) -> list[Track]:
        self.lines, self.used, self.recent = {}, set(), []
        tracks = await self.make(3, hello=True)
        if not tracks:
            raise ValueError("The DJ needs to know you a little first. Play or like some songs, then come back.")
        self.st.player.play(tracks, 0, requester=requester, shuffle=False, source={"href": HREF, "title": "DJ", "kind": "DJ"})
        return tracks

    async def another(self) -> str | None:
        """Not feeling this one: on to the next set."""
        p = self.st.player
        for turn in range(2):
            at = next((i for i in range(p.index + 1, len(p.queue)) if p.queue[i].id in self.lines), None)
            if at is not None:
                p.jump(at)
                return self.lines[p.queue[at].id]
            if turn or not (more := await self.make(2)):
                return None
            p.add(more)
        return None
