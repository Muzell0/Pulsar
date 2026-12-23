"""Plain words that control Pulsar: "shuffle gym", "sleep 30", "play Night Drive by Mara Vale".

The command box and Siri both send what you typed or said here, and get back one sentence to show or read.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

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


def _playlists(st) -> dict[str, dict]:
    return {p["name"]: p for p in reversed(st.db.playlists())}


async def _what(st, name: str):
    """(words, tracks, source) for something to play by name: yours first, then YouTube Music."""
    plain = re.sub(r"^(?:my |the |some )+", "", re.sub(r"\s+(?:playlist|album|songs?|music)$", "", name.strip(), flags=re.I), flags=re.I)
    if _norm(plain) in ("liked", "likes", "liked songs", "favorites", "music", "", "songs", "library") or _norm(name) in ("liked songs", "my music"):
        return "your Liked Songs", st.db.likes(), {"href": "#/liked", "title": "Liked Songs", "kind": "Playlist"}
    for wording in dict.fromkeys((plain, name)):  # "gym", or a playlist really called "My gym playlist"
        if p := closest(wording, _playlists(st), 0.78):
            return p["name"], st.db.playlist(p["id"])["tracks"], {"href": f"#/playlist/{p['id']}", "title": p["name"], "kind": "Playlist"}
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
    raise Unclear(f"I don't know \"{said}\". Try: shuffle gym, sleep 30, volume 40, next")


def _track(t):
    from .models import Track
    return t if isinstance(t, Track) else Track.model_validate(t)
