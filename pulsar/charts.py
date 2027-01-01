"""Your listening as a weekly chart, a countdown, two years side by side, a river of genres, a yearbook, and answers to questions."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from . import past, say
from .db import _fold
from .musicbrainz import plain
from .past import Play

WEEK = 7
SIZE = 40
OLDER = (1, .5, .25)       # this week counts whole, the two before it less, so a chart moves instead of starting over


# ---- the weekly chart: a new one every Friday, about the seven days before it ----
def friday(d: date) -> date:
    return d - timedelta(days=(d.weekday() - 4) % 7)


def charts(plays: list[Play], today: date | None = None) -> list[dict]:
    """Every week's chart, oldest first: [{"date", "rows": [{"key", "at", "last", "best", "weeks", "ones", "plays"}]}]"""
    if not plays:
        return []
    weeks: dict[date, Counter] = defaultdict(Counter)
    for p in plays:
        weeks[friday(datetime.fromtimestamp(p.at).date()) + timedelta(days=WEEK)][p.key] += 1   # counted in the chart that comes after
    end, day = friday(today or date.today()), min(weeks)
    out, before, best, on, ones = [], {}, {}, Counter(), Counter()
    while day <= end:
        score: Counter = Counter()
        for i, w in enumerate(OLDER):
            for k, n in weeks.get(day - timedelta(days=WEEK * i), {}).items():
                score[k] += n * w
        # at least two plays' worth: one play three weeks ago isn't a hit
        rows = sorted((k for k, s in score.items() if s >= 1.5), key=lambda k: (-score[k], -weeks[day][k] if day in weeks else 0, before.get(k, 99), k))[:SIZE]
        now = {}
        for i, k in enumerate(rows, 1):
            now[k] = i
            on[k] += 1
            ones[k] += i == 1
            was = best.get(k)
            best[k] = min(was or 99, i)
        out.append({"date": day.isoformat(), "rows": [{"key": k, "at": i, "last": before.get(k), "best": best[k], "weeks": on[k], "ones": ones[k], "plays": weeks[day][k] if day in weeks else 0} for k, i in now.items()]})
        before, day = now, day + timedelta(days=WEEK)
    return out


def nth(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def lines(rows: list[dict], names: dict[str, tuple[str, str]], when: str) -> dict[str, str]:
    """{song key: what the DJ says before it}, for a show from the last place up to number one. Not every song gets a line."""
    out, n = {}, len(rows)
    climb = max((r for r in rows if r["last"]), key=lambda r: r["last"] - r["at"], default=None)
    for r in rows:
        t, a = names[r["key"]]
        up = (r["last"] or 0) - r["at"]
        if r["at"] == n and n > 1:
            s = f"This is your top {n} for {when}. We start at number {n}: {t} by {a}."
        elif r["at"] == 1:
            s = f"And your number one{' again' if r['last'] == 1 else ''}: {t} by {a}. " + ("Its first week at the top." if r["ones"] == 1 else f"Its {nth(r['ones'])} week at the top.")
        elif climb is r and up > 2:
            s = f"The biggest climber of the week, up {up} places to number {r['at']}: {t} by {a}."
        elif not r["last"] and r["weeks"] == 1 and r["at"] <= 20:
            s = f"New at number {r['at']}: {t} by {a}."
        elif not r["last"] and r["at"] <= 20:
            s = f"Back on the chart at number {r['at']}: {t}."
        elif r["at"] <= 3:
            s = f"Number {r['at']}, {'up from' if up > 0 else 'down from' if up else 'still at'} {r['last'] if up else r['at']}: {t} by {a}."
        elif r["at"] in (30, 20, 10):
            s = f"Into your top {r['at']} with {t} by {a}."
        elif r["weeks"] >= 8 and r["weeks"] % 4 == 0:
            s = f"{t} at number {r['at']}, its {nth(r['weeks'])} week on the chart."
        else:
            continue
        out[r["key"]] = s
    return out


# ---- two years side by side ----
PAIR = 10  # plays: a year with fewer says nothing about the other


def _of(plays: list[Play], y: int, until: date | None) -> list[Play]:
    """A year's plays, up to this day of it."""
    try:
        stop = date(y, until.month, until.day) + timedelta(days=1) if until else date(y + 1, 1, 1)
    except ValueError:  # February 29
        stop = date(y, 3, 1)
    return past.between(plays, datetime(y, 1, 1).timestamp(), datetime.combine(stop, datetime.min.time()).timestamp())


def newest_pair(plays: list[Play], years: list[int], today: date | None = None) -> tuple[int, int]:
    """(the year before, the newest year) that versus() can say something about, or (0, 0)."""
    today = today or date.today()
    for i, b in enumerate(years):
        until = today if b == today.year else None
        if len(_of(plays, b, until)) >= PAIR:
            for a in years[i + 1:]:
                if len(_of(plays, a, until)) >= PAIR:
                    return a, b
    return 0, 0


def versus(plays: list[Play], a: int, b: int, sounds: dict[str, dict], today: date | None = None) -> dict | None:
    """Year b against year a. When b isn't over, both stop at the same day."""
    today = today or date.today()
    part = b == today.year
    pa, pb = (_of(plays, y, today if part else None) for y in (a, b))
    if len(pa) < PAIR or len(pb) < PAIR:
        return None
    ca, cb = Counter(p.artist for p in pa), Counter(p.artist for p in pb)
    ra, rb = ({n: i for i, (n, _) in enumerate(c.most_common(), 1)} for c in (ca, cb))
    names = set(ca) | set(cb)
    change = {n: cb[n] / len(pb) - ca[n] / len(pa) for n in names}
    row = lambda n: {"name": n, "then": ca[n], "now": cb[n], "was": ra.get(n), "is": rb.get(n)}

    def side(ps: list[Play], c: Counter) -> dict:
        songs, _ = past.top(ps, 5)
        s: dict[str, list[float]] = defaultdict(list)
        for p in ps:
            for k in ("energy", "mood", "bpm"):
                if (v := (sounds.get(p.key) or {}).get(k)) is not None:
                    s[k].append(v)
        return {"plays": len(ps), "minutes": round(sum(p.seconds for p in ps) / 60), "songs": len({p.key for p in ps}), "artists": len(c), "top": songs,
                "names": c.most_common(5), "sound": {k: round(sum(v) / len(v), 3) for k, v in s.items() if len(v) >= 10}}
    least_a, least_b = max(4, len(pa) * .004), max(4, len(pb) * .004)
    return {"a": a, "b": b, "part": part, "then": side(pa, ca), "now": side(pb, cb),
            "rose": [row(n) for n in sorted(names, key=lambda n: -change[n]) if cb[n] > ca[n] > 0 and cb[n] >= least_b and change[n] > 0][:6],
            "fell": [row(n) for n in sorted(names, key=lambda n: change[n]) if ca[n] > cb[n] > 0 and ca[n] >= least_a and change[n] < 0][:6],
            "new": [row(n) for n, c in cb.most_common() if not ca[n] and c >= least_b][:6],
            "gone": [row(n) for n, c in ca.most_common() if not cb[n] and c >= least_a][:6]}


# ---- the river ----
def river(plays: list[Play], genre: dict[str, list[str]], most: int = 7) -> dict:
    """{"at": [first day of each stretch], "streams": [{"name", "values": plays}]}: months, or quarters when there are many years."""
    if not plays:
        return {"at": [], "streams": [], "known": 0}
    first, last = datetime.fromtimestamp(plays[0].at), datetime.fromtimestamp(plays[-1].at)
    step = 1 if (last.year - first.year) * 12 + last.month - first.month <= 40 else 3
    slot = lambda d: (d.year * 12 + d.month - 1) // step
    zero, n = slot(first), slot(last) - slot(first) + 1
    raw: dict[str, list[float]] = defaultdict(lambda: [0.0] * n)
    total: Counter = Counter()
    known = 0
    for p in plays:
        if got := genre.get(p.key):
            known += 1
            for g in got[:2]:
                raw[g][slot(datetime.fromtimestamp(p.at)) - zero] += 1 / len(got[:2])
                total[g] += 1 / len(got[:2])
    keep = [g for g, _ in total.most_common(most + 1)]
    if len(keep) > most:
        keep = keep[:most]
        raw["Other"] = [sum(raw[g][i] for g in total if g not in keep) for i in range(n)]
        keep.append("Other")
    return {"at": [f"{(zero + i) * step // 12}-{(zero + i) * step % 12 + 1:02d}-01" for i in range(n)], "months": step, "known": round(known / len(plays), 3),
            "streams": [{"name": g, "values": [round(v, 2) for v in raw[g]]} for g in keep]}


# ---- the yearbook ----
def yearbook(plays: list[Play], year: int, gigs: list[dict]) -> dict | None:
    w = past.wrapped(plays, year)
    if not w:
        return None
    months = []
    for m in range(1, 13):
        a, b = datetime(year, m, 1), datetime(year + m // 12, m % 12 + 1, 1)
        ps = past.between(plays, a.timestamp(), b.timestamp())
        if ps:
            songs, names = past.top(ps, 4)
            months.append({"month": m, "plays": len(ps), "minutes": round(sum(p.seconds for p in ps) / 60), "songs": songs, "artist": names[0][0]})
    ps = past.between(plays, datetime(year, 1, 1).timestamp(), datetime(year + 1, 1, 1).timestamp())
    return {**w, "ten": past.top(ps, 10)[0], "month_pages": months, "gigs": [g for g in gigs if str(g.get("day") or g.get("day") or "").startswith(str(year))]}


# ---- questions ----
_SEASON = {"spring": 3, "summer": 6, "fall": 9, "autumn": 9, "winter": 12}
_FILLER = set("the a an of in on at my i me did do was were is to and most by with that when for from what which who song songs artist artists".split())


def when(text: str, events: dict[str, list[str]], now: datetime | None = None) -> tuple[tuple[float, float, str] | None, str, str | None]:
    """((from, to, words) or None, the question without the time, an event Pulsar has to ask about)"""
    now = now or datetime.now()
    low = text.lower()
    day = lambda d: datetime.fromisoformat(d)

    def cut(m) -> str:
        return re.sub(r"\s+", " ", (text[:m.start()] + " " + text[m.end():])).strip()
    if m := re.search(r"\b(?:(?:in|during|over)\s+)?the\s+(?:(\w+)\s+)?(?:when\s+|that\s+)?i\s+((?!play|listen|hear|had on|like)\w+(?:\s+\w+){0,4})", low):
        name, said = m[2].strip(" ?.!"), text[m.start(2):m.end(2)].strip(" ?.!")
        for k, (a, b) in events.items():
            if k == name or set(k.split()) - _FILLER and set(k.split()) - _FILLER <= set(name.split()):
                return (day(a).timestamp(), min((day(b) + timedelta(days=1)).timestamp(), now.timestamp()), f"the {m[1] or 'time'} you {said}"), cut(m), None
        return None, cut(m), said
    if m := re.search(r"\b(?:in\s+|during\s+|over\s+)?(?:the\s+)?(last\s+|this\s+)?(spring|summer|fall|autumn|winter)(?:\s+of)?(?:\s+(20\d\d|19\d\d))?\b", low):
        start = _SEASON[m[2]]
        y = int(m[3]) if m[3] else now.year
        ends = lambda y: datetime(y + (start + 3 > 12), (start + 2) % 12 + 1, 1)  # noqa: E731
        if not m[3] and datetime(y, start, 1) > now:
            y -= 1
        running = not m[3] and now < ends(y)
        if running and (m[1] or "").strip() == "last":  # in January, last winter isn't the one that's still on
            y, running = y - 1, False
        a, b = datetime(y, start, 1), ends(y)
        return (a.timestamp(), min(b.timestamp(), now.timestamp()), f"in the {m[2]} of {y}" if m[3] else f"{(m[1] or ('this' if running else 'last')).strip()} {m[2]}"), cut(m), None
    if m := re.search(r"\b(?:between|from)\s+(.+?)\s+(?:and|to|until)\s+(\w+(?:\s+\d{4})?)\b", low):
        a, b = say.span(m[1], now), say.span(m[2], now)
        if a and b and a[0] < b[1]:
            return (a[0], b[1], f"from {m[1]} to {m[2]}"), cut(m), None
    if m := re.search(r"\bsince\s+(\w+(?:\s+\w+)?)\b", low):
        for w in (m[1], m[1].split()[0]):
            if s := say.span(w, now):
                return (s[0], now.timestamp(), f"since {w}"), re.sub(rf"(?i)\bsince\s+{re.escape(w)}", "", text).strip(), None
    words = [(m[0], m.start(), m.end()) for m in re.finditer(r"[\w']+", low)]
    for size in (4, 3, 2, 1):
        for i in range(len(words) - size + 1):
            part = low[words[i][1]:words[i + size - 1][2]]
            if size == 1 and not (re.fullmatch(r"(?:19|20)\d\d|yesterday|today", part) or (i and words[i - 1][0] in ("in", "on", "during", "last"))):
                continue
            if words[i][0] in ("in", "on", "from", "the") or not (s := say.span(part, now)):
                continue
            a = words[i - 1][1] if i and words[i - 1][0] in ("in", "on", "during", "from") else words[i][1]
            return s, re.sub(r"\s+", " ", text[:a] + " " + text[words[i + size - 1][2]:]).strip(), None
    return None, text, None


_PART = {"morning": range(5, 12), "afternoon": range(12, 17), "evening": range(17, 22), "night": [22, 23, 0, 1, 2, 3, 4]}


def ask(plays: list[Play], songs: dict[str, dict], text: str, events: dict[str, list[str]], now: datetime | None = None) -> dict:
    """{"says", "songs": [(Play, note)], "names": [(name, plays)]} or {"when": an event it needs a date for}"""
    now = now or datetime.now()
    text = re.sub(r"\s+", " ", text.replace("’", "'")).strip(" ?!.")
    if not plays:
        return {"says": "There's nothing to look through yet. Play some music, or import your history from another app."}
    span, rest, event = when(text, events, now)
    if event:
        return {"when": event, "says": f"When was it that you {event}? Tell Pulsar once and it remembers."}
    low = rest.lower()
    here = past.between(plays, span[0], span[1]) if span else plays
    tail = f" {span[2]}" if span else ""
    # a part of the day or week
    for name, hours in _PART.items():
        if re.search(rf"\b(?:at|in the|every|on|late) (?:late )?{name}s?\b|\b{name}s\b", low):
            here = [p for p in here if datetime.fromtimestamp(p.at).hour in hours]
            tail += f" {'at night' if name == 'night' else f'in the {name}'}"
            low = re.sub(rf"\b(?:at|in the|every|on|late)? ?(?:late )?{name}s?\b", " ", low)
            break
    if m := re.search(r"\b(?:on |every |at |on the |at the )?(" + "|".join(d for d in say.DAYS) + r"|weekend|weekday)s?\b", low):
        days = [5, 6] if m[1] == "weekend" else range(5) if m[1] == "weekday" else [say.DAYS.index(m[1])]
        here = [p for p in here if datetime.fromtimestamp(p.at).weekday() in days]
        tail += f" on {m[1].capitalize() if m[1] in say.DAYS else m[1]}s"
        low = low.replace(m[0], " ")
    low = re.sub(r"\s+", " ", low).strip(" ?,.")
    at = lambda p: datetime.fromtimestamp(p.at).strftime("%B %d, %Y").replace(" 0", " ")
    times = lambda n: "once" if n == 1 else "twice" if n == 2 else f"{n:,} times"

    def thing(name: str) -> tuple[str, str, list[Play]] | None:
        """(kind, its name, its plays), for an artist, a song or an album."""
        name = re.sub(r"^(?:the (?:song|artist|band|album) |some |any |any of |something by |songs? by |music by |a song by )+", "", name.strip(" ?.\"'"))
        if not name:
            return None
        artist = None
        if m := re.fullmatch(r"(.+) by (.+)", name):
            name, artist = m[1], _fold(m[2])
        f, who, title, album = _fold(name), defaultdict(list), defaultdict(list), defaultdict(list)
        for p in plays:
            if artist and artist not in _fold(p.artist):
                continue
            who[p.artist].append(p)
            title[p.title].append(p)
            if al := (songs.get(p.key) or {}).get("album"):
                album[al].append(p)
        kinds = [("artist", who), ("song", title), ("album", album)] if not artist else [("song", title), ("album", album)]
        for kind, d in kinds:
            if hit := [k for k in d if _fold(k) == f or _fold(plain(k)) == f]:
                return kind, hit[0], sorted((p for k in hit for p in d[k]), key=lambda p: p.at)
        for kind, d in kinds:
            if (best := say.closest(name, {k: k for k in d}, .8)):
                return kind, best, d[best]
        return None

    # when did I first or last hear it
    if m := re.search(r"\b(?:when (?:did|was) (?:i |the )?|(?:my |the )?)(first|last|latest|start)\w*(?: time)?(?: that)?(?: i)?(?: (?:hear|heard|play|played|playing|listen|listened|listening|find|found|discover|discovered|got into|get into))?(?: to)? (.+)", low) or re.search(r"\bwhen did i ()(?:hear|play|find|discover|get into|listen to) (.+)", low):
        if not (t := thing(m[2])):
            return {"says": f"Pulsar can't find “{m[2]}” in what you've played."}
        kind, name, ps = t
        ps = [p for p in ps if not span or span[0] <= p.at < span[1]] or ps
        last = m[1] in ("last", "latest")
        p = ps[-1] if last else ps[0]
        extra = "" if kind == "song" else f" It was {p.title}."
        return {"says": f"The {'last' if last else 'first'} time was {at(p)}.{extra} You've played {name} {times(len(ps))}.", "songs": [(p, at(p))]}
    if m := re.search(r"\bhow (?:many times|often|much|long)(?: (?:did|do|have|has) i)? ?(?:played|play|heard|hear|listened|listen|been listening)?(?: to)?\b ?(.*)", low):
        what = re.sub(r"\b(?:music|songs?|time|in total|altogether|did i|do i|have i|listen(?:ed)?(?: to)?|play(?:ed)?)\b", "", m[1]).strip()
        got = thing(what) if what else None
        if what and not got:
            return {"says": f"Pulsar can't find “{what}” in what you've played."}
        ps = [p for p in here if not got or (p.artist == got[1] if got[0] == "artist" else p.key in {x.key for x in got[2]})] if got else here
        if not ps:
            return {"says": f"Not once{tail}."}
        minutes = round(sum(p.seconds for p in ps) / 60)
        size = f"{minutes / 60:,.0f} hours" if minutes >= 120 else f"{minutes} minutes"
        return {"says": f"You played {got[1] if got else 'music'} {times(len(ps)) if got else f'for {size}'}{tail}" + (f", about {size} of it." if got else f": {len(ps):,} songs."), "songs": [(p, times(n)) for p, n in past.top(ps, 8)[0]] if got and got[0] != "song" or not got else [(ps[-1], times(len(ps)))]}
    if m := re.search(r"\bhow many (?:different )?(songs|artists|albums)\b", low):
        n = len({p.key for p in here} if m[1] == "songs" else {p.artist for p in here} if m[1] == "artists" else {(songs.get(p.key) or {}).get("album") for p in here} - {None})
        return {"says": f"{n:,} different {m[1]}{tail}."}
    if not here:
        return {"says": f"Nothing played{tail}."}
    by = None
    if m := re.search(r"\b(?:by|from|of) (?!me\b)([^?]+)$", low):
        t = thing(m[1])
        if t and t[0] in ("artist", "album"):
            by = t[1]
            keys = {p.key for p in t[2]}
            here = [p for p in here if p.key in keys]
            if not here:
                return {"says": f"Nothing by {by}{tail}."}
    if re.search(r"\b(?:discover|find|found|new to me|first hear)", low):
        first = {}
        for p in plays:
            first.setdefault(p.key, p)
        keys = {p.key for p in here if first[p.key].at >= here[0].at and first[p.key].at >= (span[0] if span else 0)}
        songs_, _ = past.top([p for p in here if p.key in keys], 12)
        return {"says": (f"One song was new to you{tail}." if len(keys) == 1 else f"{len(keys):,} songs were new to you{tail}. These stayed with you the most."), "songs": [(p, times(n)) for p, n in songs_]}
    songs_, names = past.top(here, 12)
    if re.search(r"\b(?:who|artists?|bands?|singers?)\b", low) and not by:
        return {"says": f"Mostly {names[0][0]}{tail}, {times(names[0][1])}.", "names": names[:8], "songs": [(p, times(n)) for p, n in past.top([p for p in here if p.artist == names[0][0]], 4)[0]]}
    if re.search(r"\balbums?\b", low):
        c = Counter(al for p in here if (al := (songs.get(p.key) or {}).get("album")))
        if c:
            return {"says": f"{c.most_common(1)[0][0]}{tail}, {times(c.most_common(1)[0][1])}.", "names": c.most_common(8), "albums": True}
    if span and span[1] - span[0] <= 1.5 * 86400 and "most" not in low:
        seen = dict.fromkeys(p.key for p in here)
        firsts = [next(p for p in here if p.key == k) for k in list(seen)[:30]]
        return {"says": f"{len(here)} songs{tail}, in this order.", "songs": [(p, datetime.fromtimestamp(p.at).strftime("%H:%M")) for p in firsts]}
    p, n = songs_[0]
    return {"says": f"{p.title} by {p.artist}{tail}, {times(n)}.", "songs": [(p, times(n)) for p, n in songs_]}


def keep_event(events: dict, name: str, a: date, b: date) -> dict:
    return {**events, " ".join(name.lower().split())[:80]: [a.isoformat(), max(a, b).isoformat()]}

