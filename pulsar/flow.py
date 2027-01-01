"""What plays next, picked on purpose: music for a drive, a path from one song to another, the songs inside a DJ
set, one year on the radio, and cards to discover new songs with."""
from __future__ import annotations

import math
import random
import re

from .db import _fold, song_key
from .models import Track
from .sift import fit


# ---- music that ends when you arrive ----
def drive(tracks: list[Track], seconds: float, love: dict[str, float], lasts) -> list[Track]:
    """Songs that end as you arrive, the last one a song you love. love: {track id: how much}."""
    usable = {t.id: t for t in tracks if 45 <= lasts(t) <= min(600, seconds * 0.6)}
    best = sorted(usable.values(), key=lambda t: -love.get(t.id, 0))[:12]
    random.shuffle(best)
    out: list[Track] = []
    off = math.inf
    for last in best[:4]:  # a few endings: the one that lands closest
        rest = seconds - lasts(last)
        got = [*fit([t for t in usable.values() if t.id != last.id], rest, lasts), last]
        miss = abs(seconds - sum(map(lasts, got)))
        if miss < off:
            out, off = got, miss
        if off <= 5:
            break
    return out


# ---- from this song to that one ----
def _lead(t: dict) -> str:
    names = t.get("artists") or []
    return _fold(names[0]) if names else ""


def _tempo_gap(a: float | None, b: float | None) -> float:
    """How far apart two tempos feel: twice as fast is the same pulse."""
    if not a or not b:
        return 0.3
    return min(abs(math.log2(a / b * k)) for k in (0.5, 1, 2))


def path(a: dict, b: dict, places: list[dict], tempo: dict[str, float], count: int = 12) -> list[dict]:
    """Songs of yours that walk from a to b in even steps. places: ear.places(), x sad to happy and y calm to wild."""
    at = {p["track"]["id"]: p for p in places}
    if a["id"] not in at or b["id"] not in at:
        raise KeyError(a["id"] if a["id"] not in at else b["id"])
    one, two = at[a["id"]], at[b["id"]]
    used, keys, out = {a["id"], b["id"]}, {song_key(a), song_key(b)}, [one["track"]]
    ta, tb = tempo.get(a["id"]), tempo.get(b["id"])
    for i in range(1, count - 1):
        k = i / (count - 1)
        x, y = one["x"] + (two["x"] - one["x"]) * k, one["y"] + (two["y"] - one["y"]) * k
        want = ta * (tb / ta) ** k if ta and tb else None
        recent = {_lead(t) for t in out[-3:]}

        def far(p: dict) -> float:
            t = p["track"]
            return math.hypot(p["x"] - x, p["y"] - y) + 0.25 * _tempo_gap(tempo.get(t["id"]), want) + (0.3 if _lead(t) in recent else 0)
        free = [p for p in places if p["track"]["id"] not in used and song_key(p["track"]) not in keys and not p["track"].get("spoken")]
        if not free:
            break
        t = min(free, key=far)["track"]
        out.append(t)
        used.add(t["id"])
        keys.add(song_key(t))
    return [*out, two["track"]]


# ---- the songs inside a DJ set ----
_TIME = re.compile(r"(?<![\d:.])(?:(\d{1,2}):)?(\d{1,3}):([0-5]\d)(?![\d:])")
_EDGE = r"\s\-–—|•·:.\[\]()~>*#»→"
_NUMBER = re.compile(r"^\s*(?:track\s*)?\d{1,3}\s*[.)\]:]\s+", re.I)
_BLANK = re.compile(r"^(?:id\s*[-–]\s*id|id|unknown|\?+|intro|outro)$", re.I)


def tracklist(text: str, length: float | None = None) -> list[dict]:
    """The songs in a set, from the times written under it: [{"start", "end", "title", "artist", "song"}]."""
    rows = []
    for line in (text or "").splitlines():
        m = _TIME.search(line)
        if not m:
            continue
        start = int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3])
        rest = line[: m.start()] + " " + _TIME.sub(" ", line[m.end():])  # "0:00 - 3:15 Song": the end goes too
        rest = re.sub(rf"^[{_EDGE}]+|[{_EDGE}]+$", "", _NUMBER.sub("", rest.strip()))
        for a, b in ("()", "[]"):  # the end of "(Extended Mix)" isn't an edge
            if rest.count(a) > rest.count(b):
                rest += b
        rest = _NUMBER.sub("", re.sub(r"\s+", " ", re.sub(r"https?://\S+", "", rest))).strip()
        if rest and (not length or start < length):
            rows.append((start, rest[:200]))
    starts = [s for s, _ in rows]
    if len(rows) < 3 or starts != sorted(starts):
        return []
    out = []
    for i, (start, rest) in enumerate(rows):
        if out and start == out[-1]["start"]:
            continue
        parts = re.split(r"\s+[-–—]\s+", rest, maxsplit=1)
        artist, title = (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else ("", rest)
        out.append({"start": float(start), "end": None, "title": rest, "artist": artist, "song": "" if _BLANK.match(rest) or _BLANK.match(title) else title})
    for a, b in zip(out, [*out[1:], None]):
        a["end"] = b["start"] if b else float(length or a["start"] + 240)
    return out


# ---- one year ----
def weave(*lists: list[dict]) -> list[dict]:
    """One from each in turn, without repeats."""
    out, seen = [], set()
    for i in range(max(map(len, lists), default=0)):
        for x in lists:
            if i < len(x) and (k := song_key(x[i])) not in seen:
                seen.add(k)
                out.append(x[i])
    return out


def year_songs(st, year: int) -> dict:
    """What you have from that year, and what you played in it."""
    from collections import Counter
    from datetime import datetime

    from .past import between
    known, years = st.past.songs(), st.facts.years()
    plays = st.past.plays()
    counts = Counter(p.key for p in plays)
    here = between(plays, datetime(year, 1, 1).timestamp(), datetime(year + 1, 1, 1).timestamp())
    then, last = Counter(p.key for p in here), {p.key: p for p in here}
    by_key = {song_key(t): t for t in known.values()}
    came = [t for k, t in by_key.items() if years.get(k) == year or years.get(t.get("album_id") or "") == year]
    came.sort(key=lambda t: -counts[song_key(t)])
    return {"out": came[:100], "then": [by_key.get(k) or st.past.song(last[k]) for k, _ in then.most_common(60)]}


# ---- cards ----
def fresh(found: list[Track], have: set[str], never: set[str], count: int) -> list[Track]:
    out, seen, leads = [], set(), {}
    for t in found:
        k = song_key(t.model_dump())
        lead = _lead(t.model_dump())
        if k in have or k in never or k in seen or t.spoken or (t.duration or 200) > 900 or leads.get(lead, 0) >= 2:
            continue
        seen.add(k)
        leads[lead] = leads.get(lead, 0) + 1
        out.append(t)
    return out[:count]
