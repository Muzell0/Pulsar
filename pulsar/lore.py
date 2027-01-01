"""What your listening adds up to: trophies, goals, the story of one song, the countries your artists are
from, and which albums of an artist you've heard all of."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from . import sift
from .db import _fold, song_key

log = logging.getLogger("pulsar.lore")
DAY = 86400
_at = datetime.fromtimestamp


# ---- the story of one song ----
def story(st, track: dict) -> dict:
    db, key = st.db, song_key(track)
    plays = [p for p in st.past.plays() if p.key == key]
    skipped = [s for s in sift.skips(db).values() if song_key(json.loads(s["track"])) == key]
    with db.conn() as c:
        copies = {r["id"] for r in c.execute("SELECT id, track FROM likes UNION SELECT track_id, track FROM playlist_items") if song_key(json.loads(r["track"])) == key} | {track["id"]}
        sent = [{"from": r["name"], "at": r["at"], "text": r["text"]} for r in c.execute(
            "SELECT f.name, m.at, m.text, m.track FROM messages m JOIN friends f ON f.id = m.friend_id WHERE m.mine = 0 AND m.track IS NOT NULL ORDER BY m.at")
            if song_key(json.loads(r["track"])) == key] if c.execute("SELECT 1 FROM sqlite_master WHERE name = 'messages'").fetchone() else []
    dates = [db.song_dates(i) for i in copies]
    lists = {p["id"]: {"id": p["id"], "name": p["name"], "at": p["added"]} for d in dates for p in d["playlists"]}
    months = Counter(_at(p.at).strftime("%Y-%m") for p in plays)
    hours = Counter(_at(p.at).hour for p in plays)
    near: Counter = Counter()  # what you played right around it
    all_plays = st.past.plays()
    for i, p in enumerate(all_plays):
        if p.key == key:
            for q in all_plays[max(0, i - 1):i] + all_plays[i + 1:i + 2]:
                if q.key != key and abs(q.at - p.at) < 1200:
                    near[q.key] += 1
    names = {p.key: p for p in all_plays if p.key in near}
    longest = max(((b.at - a.at, a.at, b.at) for a, b in zip(plays, plays[1:])), default=None)
    ranks = Counter(p.key for p in all_plays).most_common()
    marks = st.songs.get(track["id"]) or {}
    days = Counter(_at(p.at).date().isoformat() for p in plays)
    return {
        "plays": [p.at for p in plays], "count": len(plays), "minutes": round(sum(p.seconds for p in plays) / 60), "months": dict(sorted(months.items())),
        "hour": hours.most_common(1)[0][0] if len(plays) >= 5 else None, "rank": next((i for i, (k, _) in enumerate(ranks, 1) if k == key), None),
        "skips": sum(s["skips"] for s in skipped), "liked": min((d["liked"] for d in dates if d["liked"]), default=None), "lists": sorted(lists.values(), key=lambda x: x["at"] or 0),
        "sent": sent, "apart": {"days": round(longest[0] / DAY), "from": longest[1], "to": longest[2]} if longest and longest[0] > 60 * DAY else None,
        "best_day": (lambda d: {"day": d[0], "plays": d[1]} if d[1] > 2 else None)(days.most_common(1)[0]) if days else None,
        "note": marks.get("note"), "stars": marks.get("stars"), "tags": marks.get("tags") or [],
        "near": [{"title": names[k].title, "artist": names[k].artist, "times": n} for k, n in near.most_common(5) if n > 1],
    }


# ---- albums, whole ones ----
async def album_keys(st, aid: str) -> list[str]:
    """The songs on an album, as song keys. Remembered, because albums don't change."""
    kept = st.past.get("album_keys", {})
    if aid not in kept:
        a = await st.youtube.album(aid)
        kept = {**dict(list(st.past.get("album_keys", {}).items())[-1500:]), aid: [song_key(t) for t in a["tracks"]]}
        st.past.put("album_keys", kept)
    return kept[aid]


async def whole_albums(st, since: float) -> list[str]:
    """Albums you heard all of since then: {album id}."""
    known = st.past.songs()
    seen: dict[str, set] = defaultdict(set)
    for p in st.past.plays():
        if p.at >= since and (t := known.get(p.key)) and str(t.get("album_id") or "").startswith("MPRE"):
            seen[t["album_id"]].add(p.key)
    out = []
    for aid, keys in sorted(seen.items(), key=lambda x: -len(x[1]))[:12]:
        if len(keys) < 4:
            continue
        try:
            need = set(await album_keys(st, aid))
        except Exception:
            continue
        if need and len(need - keys) <= len(need) * 0.1:  # a skit you skipped doesn't spoil it
            out.append(aid)
    return out


# ---- goals ----
GOALS = {  # kind: (what it's called, each, unit, the usual target)
    "artists": ("New artists", "month", "new artists", 5),
    "albums": ("Full albums", "week", "albums, start to finish", 1),
    "days": ("Days with music", "week", "days", 5),
    "minutes": ("Minutes", "week", "minutes", 600),
    "old": ("Songs you'd forgotten", "week", "songs you hadn't played in a year", 5),
}


def starts(each: str, now: float) -> float:
    d = _at(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return (d.replace(day=1) if each == "month" else d - timedelta(days=d.weekday())).timestamp()


def new_artists(plays: list, since: float) -> set[str]:
    """Everyone you played for the first time since then."""
    first: dict[str, float] = {}
    for p in plays:
        first.setdefault(p.artist, p.at)
    before = {_fold(a) for a, at in first.items() if at < since}
    return {_fold(a) for a, at in first.items() if at >= since} - before - {""}


async def goals(st, now: float | None = None) -> list[dict]:
    now, wanted = now or time.time(), st.past.get("goals", {})
    plays, out = st.past.plays(), []
    for kind, target in wanted.items():
        if kind not in GOALS:
            continue
        name, each, unit, _ = GOALS[kind]
        since = starts(each, now)
        cur = [p for p in plays if p.at >= since]
        if kind == "artists":
            n = len(new_artists(plays, since))
        elif kind == "albums":
            n = len(await whole_albums(st, since))
        elif kind == "days":
            n = len({_at(p.at).date() for p in cur})
        elif kind == "minutes":
            n = round(sum(p.seconds for p in cur) / 60)
        else:
            last: dict[str, float] = {}
            back = set()
            for p in plays:
                if p.at >= since and p.key in last and p.at - last[p.key] > 365 * DAY:
                    back.add(p.key)
                last[p.key] = p.at
            n = len(back)
        out.append({"kind": kind, "name": name, "each": each, "unit": unit, "target": target, "now": n})
    return out


# ---- trophies ----
def trophies(st, today: date | None = None) -> list[dict]:
    """[{id, name, what, at: when you earned it, now, goal}]. Everything is worked out from your plays."""
    plays = st.past.plays()
    out: list[dict] = []

    def add(tid: str, name: str, what: str, goal: int, steps, silly=False) -> None:
        """steps: when each step towards the goal happened, in order."""
        steps = list(steps)
        out.append({"id": tid, "name": name, "what": what, "goal": goal, "now": min(len(steps), goal), "at": steps[goal - 1] if len(steps) >= goal else None, "silly": silly})

    firsts: dict[str, float] = {}
    songs_first: dict[str, float] = {}
    by_day: dict[date, list] = defaultdict(list)
    counts, artist_counts = Counter(), Counter()
    loyal, worn = None, None
    for p in plays:
        firsts.setdefault(_fold(p.artist), p.at)
        songs_first.setdefault(p.key, p.at)
        by_day[_at(p.at).date()].append(p)
        counts[p.key] += 1
        artist_counts[_fold(p.artist)] += 1
        if counts[p.key] == 100 and not worn:
            worn = p.at
        if artist_counts[_fold(p.artist)] == 500 and not loyal:
            loyal = p.at
    ats = [p.at for p in plays]
    for n, name in ((100, "Warming up"), (1000, "Regular"), (10000, "Obsessed"), (50000, "Is this a job?")):
        add(f"plays{n}", name, f"{n:,} plays", n, ats)
    for n, name in ((50, "Open ears"), (500, "Crowded room"), (2000, "Knows everyone")):
        add(f"artists{n}", name, f"{n:,} different artists", n, sorted(firsts.values()))
    add("songs1000", "A thousand songs", "1,000 different songs", 1000, sorted(songs_first.values()))
    days = sorted(by_day)
    runs: list[float] = []
    best: dict[int, float] = {}
    run, prev = 0, None
    longest = 0
    for d in days:
        run = run + 1 if prev and (d - prev).days == 1 else 1
        prev = d
        if run > longest:
            longest = run
            best[run] = by_day[d][0].at
    runs = [best[i] for i in range(1, longest + 1)]
    for n, name in ((7, "One week straight"), (30, "Every day for a month"), (100, "Hundred days"), (365, "A whole year")):
        add(f"streak{n}", name, f"{n} days in a row with music", n, runs)
    add("worn", "Worn out", "One song, 100 times", 100, [worn or 0] * min(max(counts.values(), default=0), 100))
    add("loyal", "Superfan", "One artist, 500 times", 500, [loyal or 0] * min(max(artist_counts.values(), default=0), 500))
    minutes = {d: sum(p.seconds for p in ps) / 60 for d, ps in by_day.items()}
    long_days = [by_day[d][-1].at for d in days if minutes[d] >= 480]
    add("marathon", "Marathon", "Eight hours of music in one day", 1, long_days)
    add("night", "4 AM club", "Music at four in the morning", 1, [p.at for p in plays if _at(p.at).hour == 4], True)
    add("early", "First light", "Music before 7 AM on 20 days", 20, [min(p.at for p in by_day[d]) for d in days if 5 <= _at(min(p.at for p in by_day[d])).hour < 7])
    add("newyear", "Out with the old", "Something playing as the year changed", 1, [p.at for p in plays if (lambda x: (x.month, x.day, x.hour) == (1, 1, 0) and x.minute < 10 or (x.month, x.day, x.hour) == (12, 31, 23) and x.minute >= 55)(_at(p.at))])

    loops = []
    for d in days:
        k, n = Counter(p.key for p in by_day[d]).most_common(1)[0]
        if n >= 15:
            loops.append([p.at for p in by_day[d] if p.key == k][14])
    add("loop", "Stuck on it", "One song 15 times in a single day", 1, loops, True)
    hog = []
    for a, b, c in zip(days, days[1:], days[2:]):
        if (c - a).days == 2 and by_day[a][0].key == by_day[b][0].key == by_day[c][0].key:
            hog.append(by_day[c][0].at)
    add("groundhog", "Groundhog Day", "Three days in a row that started with the same song", 1, hog, True)
    add("july", "Christmas in July", "A Christmas song in the summer", 1, [p.at for p in plays if _at(p.at).month in (6, 7, 8) and any(w in f" {_fold(p.title)} " for w in (" christmas ", " santa ", " jingle ", " noel ", " snowman "))], True)
    add("friday", "Unlucky", "Kept listening on a Friday the 13th", 1, [by_day[d][0].at for d in days if d.day == 13 and d.weekday() == 4], True)
    letters: dict[str, float] = {}
    for p in plays:
        ch = _fold(p.title)[:1]
        if "a" <= ch <= "z":
            letters.setdefault(ch, p.at)
    add("alphabet", "A to Z", "Songs that start with every letter", 26, sorted(letters.values()), True)
    add("mouthful", "Mouthful", "A song with a title of 80 letters or more", 1, [p.at for p in plays if len(p.title) >= 80], True)
    skipped, runs_ = 0, []
    rows = [p for p in st.past.starts() if p.app == "pulsar"]
    for a, b in zip(rows, rows[1:]):
        skipped = skipped + 1 if b.at - a.at < 15 else 0
        if skipped >= 10:
            runs_.append(b.at)
    add("skipper", "Nothing's right today", "Ten songs in a row, skipped", 1, runs_, True)
    back, last = [], {}
    for p in plays:
        if p.key in last and p.at - last[p.key] > 5 * 365 * DAY:
            back.append(p.at)
        last[p.key] = p.at
    add("reunion", "Long time no see", "Played a song again after five years", 1, back)
    lands: dict[str, float] = {}
    where = st.past.get("artist_countries", {})
    for a, at in firsts.items():
        if c := where.get(a):
            lands[c] = min(at, lands.get(c, at))
    add("world", "Around the world", "Artists from 25 countries", 25, sorted(lands.values()))
    full = st.past.get("whole_discographies", {})
    add("discography", "Completionist", "Heard an artist's every album", 1, sorted(full.values()))
    return out


def new_trophies(st) -> list[dict]:
    """The ones earned since last asked. The first time, everything you already had counts as seen."""
    have = [t for t in trophies(st) if t["at"]]
    seen = st.past.get("trophies_seen")
    if seen is None or {t["id"] for t in have} - set(seen):
        st.past.put("trophies_seen", sorted({*(seen or []), *(t["id"] for t in have)}))
    return [] if seen is None else [t for t in have if t["id"] not in seen]


# ---- the map ----
def world(st) -> dict:
    where, names = st.facts.countries(), st.facts.artists()
    out: dict[str, list] = defaultdict(list)
    for k, a in names.items():
        if c := where.get(k):
            out[c].append(a)
    return {"countries": {c: {"artists": len(v), "plays": sum(a["plays"] for a in v), "top": [{"name": a["name"], "id": a.get("artist_id"), "cover": a.get("cover"), "plays": a["plays"]}
                              for a in sorted(v, key=lambda a: -a["plays"])[:12]]} for c, v in out.items()},
            "known": sum(1 for k in names if k in where), "artists": len(names)}


# ---- every album by an artist ----
async def discography(st, channel_id: str, gap: float = 0) -> dict:
    """gap: seconds to wait before each album YouTube Music is asked about, when nobody is waiting for the answer."""
    find = getattr(st.youtube, "discography", None) or st.youtube.artist
    a = await find(channel_id)
    heard, ticked = {p.key for p in st.past.plays()}, set(st.past.get("albums_ticked", []))
    out = []
    for alb in a["albums"]:
        if gap and alb["id"] not in st.past.get("album_keys", {}):
            await asyncio.sleep(gap)
        try:
            keys = await album_keys(st, alb["id"])
        except Exception:
            keys = []
        n = sum(k in heard for k in keys)
        out.append({**alb, "total": len(keys), "heard": n, "ticked": alb["id"] in ticked, "done": alb["id"] in ticked or bool(keys) and n == len(keys)})
    done = sum(x["done"] for x in out)
    whole = st.past.get("whole_discographies", {})
    if len(out) >= 3 and done == len(out) and channel_id not in whole:
        st.past.put("whole_discographies", {**whole, channel_id: time.time()})
    return {"name": a["name"], "cover": a["cover"], "albums": out, "done": done,
            "percent": round(100 * sum(1 if x["done"] else x["heard"] / x["total"] if x["total"] else 0 for x in out) / len(out)) if out else 0}


class Completionist:
    """Checks the artists you play most for the trophy, so you don't have to open their checklist to get it.
    One artist an hour, and the same one again only after you heard something new of theirs."""
    TOP, LEAST, EVERY = 5, 12, 3600   # artists, different songs by one (three short albums), seconds

    def __init__(self, st):
        self.st = st

    def next(self) -> tuple[str, int] | None:
        """(the artist to check, how many of their songs you've heard)"""
        known, heard = self.st.past.songs(), Counter()
        for k in {p.key for p in self.st.past.plays()}:
            if (t := known.get(k)) and t.get("artist_id") and not t.get("spoken"):
                heard[t["artist_id"]] += 1
        whole, looked = self.st.past.get("whole_discographies", {}), self.st.past.get("discographies_looked", {})
        top = [(a, n) for a, n in heard.most_common() if n >= self.LEAST and a not in whole][:self.TOP]
        due = [(a, n) for a, n in top if a not in looked or looked[a]["heard"] != n and time.time() - looked[a]["at"] > DAY]
        return due[0] if due else None

    async def look(self, gap: float = 3) -> None:
        if not (found := await asyncio.to_thread(self.next)):
            return
        a, n = found
        try:
            d = await discography(self.st, a, gap)
            sure = all(x["total"] or x["ticked"] for x in d["albums"])
        except Exception as e:
            log.info("The checklist of an artist couldn't be read: %s", e)
            sure = False
        # one that couldn't be read is tried again tomorrow
        self.st.past.put("discographies_looked", {**self.st.past.get("discographies_looked", {}), a: {"heard": n if sure else -1, "at": time.time()}})

    async def background(self) -> None:
        await asyncio.sleep(900)  # not while the app is starting
        while True:
            await self.look()
            await asyncio.sleep(self.EVERY)


def pairs(st, n: int = 40) -> list[dict]:
    """Songs you played enough to compare (the Higher or lower game, the tournament), most played first."""
    counts, known = Counter(p.key for p in st.past.plays()), st.past.songs()
    return [{**known[k], "plays": c} for k, c in counts.most_common() if k in known and not known[k].get("spoken")][:n]


# ---- lines you love ----
def lines(st) -> list[dict]:
    return st.past.get("lines", [])


def line_of_the_day(st, today: date | None = None) -> dict | None:
    """The same one all day, and every one gets its turn."""
    all_ = lines(st)
    return all_[(today or date.today()).toordinal() % len(all_)] if all_ else None


# ---- the words an artist sings most ----
COMMON = set("""the and you that for with this your but not are was all have what when they them then there their can will just like get got its it's from out our
one she he her him his had has who how why where were been would could should too now see say said let know come came want wanna gonna gotta make made take more than some about into over down back
only never ever way don't can't won't ain't isn't didn't doesn't wasn't couldn't wouldn't i'm i'll i've i'd you're you'll you've you'd we're we'll we've they're he's she's that's there's what's let's here's
cause 'cause because cuz yeah yea yes ooh oooh ohh woah whoa hey huh uhh ahh nah mmm hmm lala nana doo ayy aye right still even through again here much many very any every our ours mine yours also did does doing going
que los las una por con para del como más pero mis sin esta este eso soy eres estoy cuando porque todo nada solo muy yo tú te la el en de no me mi se lo le les nos sus tus der die das und ich nicht ist ein eine mit auf les des pas une est dans pour""".split())
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")


def count_words(songs: list[tuple[dict, str]], most: int = 60) -> list[dict]:
    """songs: (song, its lyrics). A word counts at most eight times a song, so one chorus can't win alone."""
    total, where = Counter(), defaultdict(list)
    for t, text in songs:
        names = set(_WORD.findall(" ".join(t.get("artists") or []).lower()))
        here = Counter(w for x in _WORD.findall(text.lower()) if len(w := x.replace("’", "'")) > 2 and w not in COMMON and w not in names)
        for w, n in here.items():
            total[w] += min(n, 8)
            where[w].append((n, t))
    rows = [(w, n) for w, n in total.items() if n > 2 and (len(where[w]) > 1 or len(songs) < 4)]
    rows.sort(key=lambda x: (-x[1] * len(where[x[0]]) ** 0.5, x[0]))
    return [{"word": w, "times": sum(n for n, _ in where[w]), "songs": [{**t, "times": n} for n, t in sorted(where[w], key=lambda x: -x[0])[:40]]} for w, _ in rows[:most]]


async def artist_words(st, name: str, channel_id: str | None = None) -> dict:
    from .lyrics import LyricsUnavailable
    from .models import Track
    want = _fold(name)
    songs = {song_key(t): t for t in (await asyncio.to_thread(st.words.songs)).values() if any(_fold(a) == want for a in t.get("artists") or [])}
    if channel_id:
        try:
            songs = {**{song_key(t): t for t in (await st.youtube.artist(channel_id))["songs"]}, **songs}
        except Exception:
            pass
    gate, failed = asyncio.Semaphore(4), 0

    async def one(t):
        nonlocal failed
        async with gate:
            if failed > 3:
                return None
            try:
                r = await st.lyrics.get(Track(**{k: v for k, v in t.items() if k in Track.model_fields}))
            except LyricsUnavailable:
                failed += 1
                return None
        text = "\n".join(x["text"] for x in r.get("lines") or []) or r.get("plain") or ""
        return (t, text) if text.strip() else None
    got = [x for x in await asyncio.gather(*(one(t) for t in list(songs.values())[:80])) if x]
    return {"name": name, "songs": len(got), "words": await asyncio.to_thread(count_words, got)}
