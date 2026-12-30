"""Plain words that control Pulsar: "shuffle gym", "sleep 30", "play Night Drive by Mara Vale".

The command box and Siri both send what you typed or said here, and get back one sentence to show or read.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from . import shape
from .importers import _norm

NUMBERS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
NUMBERS.update({"thirty": 30, "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60, "ninety": 90, "half an hour": 30, "an hour": 60, "one hour": 60})
_FILL = re.compile(r"^(?:hey |please |can you |could you |pulsar,? |i want to hear |i wanna hear )+|(?: please| on pulsar| in pulsar| for me)+$", re.I)


class Unclear(Exception):
    pass


def number(text: str) -> float | None:
    text = text.strip().lower()
    if m := re.search(r"\d+(?:\.\d+)?", text):
        n = float(m[0])
        return n * 60 if "hour" in text else n
    return next((NUMBERS[w] for w in sorted(NUMBERS, key=len, reverse=True) if re.search(rf"\b{w}\b", text)), None)


def closest(name: str, options: dict[str, object], least: float = 0.72):
    """The option whose name is nearest to what was said: the same, starting with it, containing it, or close."""
    want = _norm(name)
    if not want:
        return None
    best, best_score = None, least
    for label, value in options.items():
        have = _norm(label)
        if not have:
            continue
        s = 1.0 if have == want else 0.95 if have.startswith(want + " ") else 0.9 if f" {want} " in f" {have} " else SequenceMatcher(None, want, have).ratio()
        if s > best_score:
            best, best_score = value, s
    return best


DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
MONTHS = "january february march april may june july august september october november december".split()
FEASTS = (("christmas eve", "december 24"), ("christmas", "december 25"), ("halloween", "october 31"), ("new year's eve", "december 31"), ("new years eve", "december 31"),
          ("new year", "january 1"), ("valentine", "february 14"))
PARTS = {"morning": (5, 12), "afternoon": (12, 18), "evening": (17, 23), "night": (19, 29)}   # 29: 5 the next morning


def span(text: str, now: datetime | None = None) -> tuple[float, float, str] | None:
    """(from, to, words) for "last friday night", "yesterday", "june 2024", "3 days ago". None when it isn't a time."""
    now = now or datetime.now()
    text = re.sub(r"^(?:on|in|from|the) ", "", text.strip().lower())
    text = re.sub(r"^(?:last )?(christmas eve|christmas|halloween|new year'?s eve|new year'?s(?: day)?|valentine'?s(?: day)?)\b", lambda m: next(v for k, v in FEASTS if m[1].startswith(k)), text)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    part = next((p for p in PARTS if re.search(rf"\b{p}$", text)), None)
    rest = re.sub(r"\s*\b(?:morning|afternoon|evening|night)$", "", text)

    def out(day: datetime, days: int, words: str):
        a, b = PARTS[part] if part else (0, 24 * days)
        return (day + timedelta(hours=a)).timestamp(), min((day + timedelta(hours=b)).timestamp(), now.timestamp()), words
    if rest in ("today", "this", "earlier today", "earlier"):
        return out(today, 1, f"this {part}" if part else "today")
    if rest in ("yesterday", "last") and (part or rest == "yesterday"):
        return out(today - timedelta(days=1), 1, f"last {part}" if rest == "last" else f"yesterday{f' {part}' if part else ''}")
    if m := re.fullmatch(r"(?:last |this |past )?(\w+day)", rest):
        if m[1] in DAYS:
            back = (now.weekday() - DAYS.index(m[1])) % 7 or 7
            return out(today - timedelta(days=back), 1, f"on {m[1].capitalize()}{f' {part}' if part else ''}")
    if m := re.fullmatch(r"(.+?) (day|week|month|year)s? ago", rest):
        n = 1 if m[1] in ("a", "an") else number(m[1])
        if n:
            size = {"day": 1, "week": 7, "month": 30, "year": 365}[m[2]]
            return out(today - timedelta(days=n * size), 1 if size == 1 else 7 if size == 7 else 30, f"{n:g} {m[2]}{'' if n == 1 else 's'} ago")
    if m := re.fullmatch(r"(last|this|past) (week|month|year|weekend)", rest):
        if m[2] == "weekend":
            sat = today - timedelta(days=(now.weekday() - 5) % 7 or 7)
            return out(sat, 2, "last weekend")
        days = {"week": 7, "month": 30, "year": 365}[m[2]]
        return out(today - timedelta(days=days - 1), days, f"{'last' if m[1] != 'this' else 'this'} {m[2]}")
    if m := re.fullmatch(r"(?:([a-z]+) )?(?:(\d{1,2})(?:st|nd|rd|th)?,? ?)?((?:19|20)\d\d ?)?", rest + " "):
        month = next((i + 1 for i, x in enumerate(MONTHS) if m[1] and (x == m[1] or x[:3] == m[1])), None) if m[1] else None
        if m[1] and not month:
            return None
        year = int(m[3]) if m[3] else now.year
        if month:
            try:
                a = datetime(year, month, int(m[2] or 1))
                if a > now and not m[3]:
                    a = a.replace(year=year - 1)
            except ValueError:
                return None
            days = 1 if m[2] else ((a.replace(day=28) + timedelta(days=4)).replace(day=1) - a).days
            return out(a, days, f"{'on' if m[2] else 'in'} {MONTHS[month - 1].capitalize()}{f' {m[2]}' if m[2] else ''}{f' {a.year}' if a.year != now.year else ''}")
        if m[3] and not m[2]:
            return out(datetime(year, 1, 1), 366 if year % 4 == 0 else 365, f"in {year}")
    return None


async def _heard(st, a: float, b: float) -> list:
    """What played between two moments, each song once, in the order it came."""
    from .past import between
    songs: dict[str, object] = {}
    for x in between(st.past.plays(), a, b):
        songs.setdefault(x.key, x)
    all_ = [st.past.song(x) for x in songs.values()]
    ready = [t for t in all_ if not t.get("lookup")][-300:]
    if not ready:  # only plays from another app, which are just names
        for t in all_[:12]:
            if found := await st.past.find(st.youtube, t["title"], t["artists"][0]):
                ready.append(found)
    return [_track(t) for t in ready]


def _playlists(st) -> dict[str, dict]:
    return {p["name"]: p for p in reversed(st.db.playlists())}


async def _what(st, name: str):
    """(words, tracks, source) for something to play by name: yours first, then YouTube Music."""
    plain = re.sub(r"^(?:my |the |some )+", "", re.sub(r"\s+(?:playlist|album|songs?|music)$", "", name.strip(), flags=re.I), flags=re.I)
    if _norm(plain) in ("liked", "likes", "liked songs", "favorites", "music", "", "songs", "library") or _norm(name) in ("liked songs", "my music"):
        return "your Liked Songs", st.db.likes(), {"href": "#/liked", "title": "Liked Songs", "kind": "Playlist"}
    for wording in dict.fromkeys((plain, name)):  # "gym", or a playlist really called "My gym playlist"
        if p := closest(wording, _playlists(st), 0.78):
            return p["name"], shape.whole(st.db, p["id"])["tracks"], {"href": f"#/playlist/{p['id']}", "title": p["name"], "kind": "Playlist"}
    title, _, artist = name.partition(" by ")
    likes = st.db.likes()
    if not artist:
        by = [t for t in likes if any(_norm(a) == _norm(plain) for a in t.artists)]
        if by:
            return f"songs by {plain}", by, None
    mine = {f"{t.title} {t.artists[0] if artist and t.artists else ''}": t for t in reversed(likes)}
    if t := closest(f"{title} {artist}", mine, 0.86):
        return f"{t.title} by {', '.join(t.artists)}", [t], None
    found = await st.youtube.search(f"{title} {artist}".strip(), limit=5)
    if not found:
        raise Unclear(f"Couldn't find {name}")
    t = found[0]
    return f"{t.title} by {', '.join(t.artists)}", [t], None


async def do(st, text: str, requester: str | None = None) -> str:
    """Does what `text` says. Returns what happened."""
    p = st.player
    said = _FILL.sub("", re.sub(r"\s+", " ", text or "").strip().rstrip(".!?")).strip()
    low = said.lower()
    if not low:
        raise Unclear("Say something like: shuffle gym, or sleep 30")

    def need():
        if not p.current:
            raise Unclear("Nothing is playing")
        return p.current

    if re.fullmatch(r"(pause|stop|stop (?:the )?music|be quiet|hush)", low):
        p.pause()
        return "Paused"
    if re.fullmatch(r"(play|resume|continue|unpause|go)", low):
        need()
        p.resume(requester)
        return f"Playing {p.current.title}"
    if re.fullmatch(r"(?:(?:start|play|put on|turn on) )?(?:the |my )?dj", low):
        await st.dj.start(requester)
        return "The DJ is on"
    if m := re.fullmatch(r"(?:turn )?(?:streaming|stream safe|safe for streaming|on air)(?: mode)? (on|off)|(?:turn (on|off)|(start|stop)) (?:streaming|stream safe|safe for streaming)(?: mode)?", low):
        n = st.onair.set((m[1] or m[2] or m[3]) in ("on", "start"))
        return f"Only your {n['count']} safe songs play now" if n["on"] else "Every song may play again"
    if re.fullmatch(r"(next|skip|skip this|next song|skip (?:this )?song)", low):
        need()
        p.next(requester)
        return f"Playing {p.current.title}" if p.current else "That was the last song"
    if re.fullmatch(r"(previous|back|go back|last song|previous song)", low):
        need()
        p.previous()
        return f"Playing {p.current.title}"
    if re.fullmatch(r"(what(?:'s| is) (?:this|playing|this song|on)|what song is this|now playing)", low):
        t = need()
        return f"{t.title} by {', '.join(t.artists)}"
    if re.fullmatch(r"(like|love|like this|like this song|save this|save this song|i like this|heart)", low):
        t = need()
        st.db.like(t)
        p._changed()
        return f"Added {t.title} to Liked Songs"
    if re.fullmatch(r"(?:who(?:'s| is) (?:this|singing|singing this|it)(?: by)?|who (?:sings|made|plays|does) (?:this|it)(?: song)?)", low):
        t = need()
        return f"{', '.join(t.artists) or 'Nobody wrote down who'}. The song is {t.title}"
    if re.fullmatch(r"(?:what|which) album is (?:this|it)(?: (?:on|from))?", low):
        t = need()
        return f"{t.title} is on {t.album}" if t.album else f"I don't know the album {t.title} is on"
    if re.fullmatch(r"(?:when|how often) (?:did|have) i (?:last |first )?(?:play|played|hear|heard|listen to)(?:ed)? (?:this|it)(?: song)?(?: last)?", low):
        t = need()
        from .db import song_key
        at = [x.at for x in st.past.plays() if x.key == song_key(t)]
        if len(at) < 2:
            return f"This is the first time you've played {t.title}"
        d = datetime.fromtimestamp(at[0] if "first" in low else at[-2])
        return f"You {'first' if 'first' in low else 'last'} played {t.title} on {d:%A, %B} {d.day}, {d.year}. {len(at)} plays in all"
    if m := re.fullmatch(r"(?:add|put|save|throw) (?:this|this song|it|that)(?: song| one)? (?:to|in|into|on) (.+)", said, re.I):
        t = need()
        name = re.sub(r"^(?:my |the )+|\s+playlist$", "", m[1].strip(), flags=re.I)
        if name.lower() == "queue":
            p.add([t], requester)
            return f"Added {t.title} to the queue"
        if name.lower() in ("likes", "liked songs", "favorites", "library"):
            st.db.like(t)
            p._changed()
            return f"Added {t.title} to Liked Songs"
        pl = closest(name, _playlists(st), 0.72)
        if not pl:
            raise Unclear(f"You don't have a playlist called {name}")
        if any(x.id == t.id for x in st.db.playlist(pl["id"])["tracks"]):
            return f"{t.title} is already in {pl['name']}"
        st.db.add_to_playlist(pl["id"], [t])
        p._broadcast({"type": "synced"})
        return f"Added {t.title} to {pl['name']}"
    if m := re.fullmatch(r"(play|shuffle|queue)(?: me)? (?:what|the (?:songs?|music|stuff)) (?:that )?(?:i|we) (?:had on|was playing|were playing|played|listened to|was listening to|heard|had playing)(?: (?:on|in|from))? (.+)", low):
        found = span(m[2])
        if not found:
            raise Unclear(f"I don't know when \"{m[2]}\" is. Try: last friday, yesterday, or june 2024")
        a, b, words = found
        tracks = await _heard(st, a, b)
        if not tracks:
            raise Unclear(f"Nothing played {words}")
        if m[1] == "queue":
            p.add(tracks, requester)
            return f"Added {len(tracks)} songs from {words} to the queue"
        mix = m[1] == "shuffle"
        p.play(tracks, start=None if mix else 0, requester=requester, shuffle=mix)
        return f"Playing what you heard {words}"
    if m := re.fullmatch(r"(?:sleep|sleep timer|stop)(?: in| after| timer)?(?: (.+))?", low):
        rest = m[1] or ""
        if re.search(r"off|cancel", rest):
            p.set_sleep(None)
            return "Sleep timer off"
        if re.search(r"end|this song|the song", rest):
            p.set_sleep(end_of_song=True)
            return "The music stops when this song ends"
        minutes = number(rest) if rest else 30
        if minutes:
            p.set_sleep(minutes=max(1, min(minutes, 720)))
            return f"The music stops in {minutes:g} minute{'' if minutes == 1 else 's'}"
    if m := re.fullmatch(r"(?:set )?(?:the )?volume (?:to )?(.+)|turn (?:it |the music )?(up|down)|(louder|quieter|softer)", low):
        word = m[1] or m[2] or m[3]
        if re.search(r"up|loud", word):
            v = p.volume + .15
        elif re.search(r"down|quiet|soft", word):
            v = p.volume - .15
        else:
            v = 1 if "full" in word or "max" in word else 0 if "mute" in word else (number(word) if number(word) is not None else -1) / 100
            if v < 0:
                raise Unclear("Say a volume from 0 to 100")
        p.set_volume(max(0, min(1, v)), remember=True)
        return f"Volume {round(p.volume * 100)}"
    if m := re.fullmatch(r"(?:shuffle|repeat|autoplay) (on|off|all|one|this song|this)|(?:turn )(on|off) (?:shuffle|repeat|autoplay)", low):
        way = m[1] or m[2]
        if "shuffle" in low:
            p.set_shuffle(way == "on")
            return f"Shuffle {way}"
        if "autoplay" in low:
            p.set_autoplay(way == "on")
            return f"Autoplay {way}"
        mode = "off" if way == "off" else "one" if way in ("one", "this", "this song") else "all"
        p.set_repeat(mode)
        return {"off": "Repeat off", "one": "Repeating this song", "all": "Repeating the queue"}[mode]
    if re.fullmatch(r"(?:play (?:it|this|that)(?: song)? )?(?:once more|one more time|again)", low) or re.fullmatch(r"(?:play|repeat) (?:it|this|that)(?: song)? (?:once|again)", low):
        if not p.current:
            raise Unclear("Nothing is playing")
        p.set_once(True)
        return f"{p.current.title} plays once more"
    if re.fullmatch(r"(?:shuffle|play) (?:my |whole |random |some )*albums", low):
        from .routes.sift import AlbumsIn, shuffle_albums
        r = await _ask(st, requester, shuffle_albums, AlbumsIn())
        return f"Playing {r['name']} from the top"
    if m := re.fullmatch(r"(?:kitchen|cooking) timer(?: for)? (.+)", low):
        minutes = number(m[1])
        if minutes:
            from .routes.sift import TimerIn, timer
            r = await _ask(st, requester, timer, TimerIn(minutes=max(2, min(minutes, 240))))
            return f"{r['songs']} songs that end in {minutes:g} minutes"
    if m := re.fullmatch(r"(?:speed|play at) (.+?)x?(?: speed)?", low):
        n = 1 if m[1] in ("normal", "off") else number(m[1])
        if n:
            p.set_speed(max(.5, min(n, 2)))
            return "Normal speed" if n == 1 else f"{p.speed:g}x speed"
    if m := re.fullmatch(r"focus(?: for| timer)?(?: (.+))?", low):
        if re.search(r"off|stop|cancel", m[1] or ""):
            st.focus.stop()
            return "Focus timer off"
        minutes = max(1, min((number(m[1]) if m[1] else None) or 25, 180))
        await st.focus.start(minutes, "instrumental", requester)
        return f"Focus for {minutes:g} minutes, then a break song"
    if re.fullmatch(r"(surprise me|surprise|something (?:random|old)|play something(?: random)?|play anything)", low):
        from .routes.find import pick_surprise
        tracks, _ = pick_surprise(st)
        if not tracks:
            tracks = st.db.likes()
        if not tracks:
            raise Unclear("You don't have any songs yet")
        p.play([_track(t) for t in tracks], start=0, requester=requester, shuffle=False)
        return f"Playing {p.current.title} by {', '.join(p.current.artists)}"
    if m := re.fullmatch(r"(?:add|queue)(?: up)? (.+?)(?: to (?:the |my )?queue)?", said, re.I):
        words, tracks, _ = await _what(st, m[1])
        p.add(tracks, requester)
        return f"Added {words} to the queue"
    if m := re.fullmatch(r"play (.+?) next", said, re.I):
        words, tracks, _ = await _what(st, m[1])
        p.play_next(tracks, requester)
        return f"{words} plays next"
    if m := re.fullmatch(r"(play|shuffle|put on|start|listen to) (.+)", said, re.I):
        words, tracks, source = await _what(st, m[2])
        if not tracks:
            raise Unclear(f"{words} has no songs in it")
        mix = m[1].lower() == "shuffle" or bool(re.search(r" (?:on|and) shuffle$", said, re.I))
        p.play(tracks, start=None if mix else 0, requester=requester, shuffle=True if mix else None, source=source)
        return f"{'Shuffling' if mix else 'Playing'} {words}"
    raise Unclear(f"I don't know \"{said}\". Try: shuffle gym, add this to gym, play what I had on last friday, sleep 30")


def _track(t):
    from .models import Track
    return t if isinstance(t, Track) else Track.model_validate(t)


async def _ask(st, requester, route, body):
    """The same thing a button does."""
    from types import SimpleNamespace

    from fastapi import HTTPException
    try:
        return await route(body, SimpleNamespace(app=SimpleNamespace(state=st), headers={"x-pulsar-client": requester} if requester else {}))
    except HTTPException as e:
        raise Unclear(str(e.detail))
