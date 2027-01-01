"""The games' questions (quiz.py), copying CDs (disc.py), and the records you own."""
from __future__ import annotations

import asyncio
import random
import re
import time
import uuid
from datetime import date

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import disc, lore, quiz
from ..db import _fold
from ..models import Track
from ..musicbrainz import MusicBrainzError, plain
from ..sources import local
from ..sources.youtube import SourceError
from .library import _decorate, _source_errors, _st
from .pc import _only_here
from .settings import _is_local

router = APIRouter(prefix="/api")
LOOK_FOR = 15  # seconds, for a song with words


# ---- games ----
async def _famous(st, h: dict) -> Track | None:
    """A famous song on YouTube Music. Remembered, so tomorrow's search isn't needed twice."""
    kept, k = st.past.get("hits_found", {}), f"{h['title']}|{h['artist']}"
    if k in kept:
        return Track(**kept[k])
    found = await st.youtube.search(f"{h['title']} {h['artist']}", "songs", 8)
    lead, name = _fold(re.split(r" & |, ", h["artist"])[0]), _fold(plain(h["title"]))
    t = next((t for t in found if name in _fold(t.title) and any(lead in _fold(a) for a in t.artists) and not re.search(r"\b(live|remix|cover|karaoke|instrumental)\b", t.title, re.I)), None)
    if t:
        st.past.put("hits_found", {**st.past.get("hits_found", {}), k: t.model_dump()})
    return t


@router.get("/daily")
@_source_errors
async def daily(request: Request, day: date | None = None):
    st, day = _st(request), day or date.today()
    if not quiz.FIRST <= day <= date.fromordinal(date.today().toordinal() + 1):  # a phone can be a day ahead
        raise HTTPException(404, "There's no song for that day")
    d = quiz.daily(day)
    t, error = None, None
    try:
        t = await _famous(st, d)
    except SourceError as e:
        error = str(e)
    if t and st.people.blocked(t):
        t, error = None, "Today's song isn't one this profile may play."
    elif not t and not error:
        error = "Today's song isn't on YouTube Music right now."
    return {**d, "day": day.isoformat(), "track": t and _decorate(request, [t])[0], "error": error}


@router.get("/quiz/line")
@_source_errors
async def line(request: Request, skip: str = ""):
    """One of the songs you play most with a word missing. Words it already has go first, so this is quick."""
    st, r, seen, stop = _st(request), random.Random(), set(skip.split(",")[-60:]), time.monotonic() + LOOK_FOR
    pool = [Track(**{k: v for k, v in t.items() if k in Track.model_fields}) for t in lore.pairs(st, 300) if t["id"] not in seen]
    pool = [t for t in pool if not st.people.blocked(t)]
    if not pool:
        raise HTTPException(404, "Those were all the songs you play most. Listen to some others, then come back." if seen - {""} else
                            "This uses the words of songs you've played, and there aren't any yet. Listen to a few songs with lyrics first.")
    r.shuffle(pool)
    pool.sort(key=lambda t: not ((w := st.db.get_lyrics(t.id)) and (w["synced"] or w["plain"])))
    for t in pool[:12]:
        try:
            w = await asyncio.wait_for(st.lyrics.get(t), max(.1, stop - time.monotonic()))
        except asyncio.TimeoutError:
            raise HTTPException(504, "Looking up the words takes too long right now. Check your internet, then try again.")
        except Exception:
            continue
        lines = [x["text"] for x in w["lines"]] or (w["plain"] or "").splitlines()
        lines, at = [x.strip() for x in lines], [x.get("t") for x in w["lines"]]
        keep = [i for i, x in enumerate(lines) if x]
        if q := quiz.missing_word([lines[i] for i in keep], r):
            i = keep[q.pop("at")]
            return {**q, "start": at[i] if i < len(at) else None, "track": _decorate(request, [t])[0]}
    raise HTTPException(404, "Pulsar doesn't have the words to enough of your songs yet. Open the lyrics of a few you like, then come back.")


@router.get("/quiz/year")
@_source_errors
async def year(request: Request, yours: bool = False, skip: str = ""):
    st, r, seen = _st(request), random.Random(), set(skip.split(",")[-100:])
    if yours:
        years, known = st.facts.years(), st.past.songs()
        pool = [(t, years[k]) for k, t in known.items() if k in years and t["id"] not in seen and not t.get("spoken") and not st.people.blocked(Track(**{a: b for a, b in t.items() if a in Track.model_fields}))]
        if len(known) < 8:
            raise HTTPException(404, f"This needs 8 songs in your library, and you have {len(known)}. Like or play some first, or use famous songs.")
        if not pool or len(pool) + len(seen - {""}) < 8:
            st.facts.start("albums")
            raise HTTPException(404, "Pulsar is looking up when your albums came out. Try again in a few minutes, or play with famous songs.")
        t, y = r.choice(pool)
        return {"track": _decorate(request, [t])[0], "year": y}
    for h in r.sample(quiz.hits(), 6):
        if (t := await _famous(st, h)) and t.id not in seen and not st.people.blocked(t):
            return {"track": _decorate(request, [t])[0], "year": h["year"]}
    raise HTTPException(502, "Couldn't find a song on YouTube Music. Try again.")


# ---- CDs ----
class DiscIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    artist: str = Field(min_length=1, max_length=200)
    year: str = Field(default="", max_length=4)
    id: str = Field(default="", max_length=40)
    disc: int = 1
    discs: int = 1
    tracks: list[dict] = Field(max_length=99)


def _folder(st):
    f = next((d for d in st.settings.music_dirs if d.is_dir()), st.settings.data_dir / "dropped")
    return f


@router.get("/disc")
async def discs(request: Request):
    st = _st(request)
    return {"can": disc.sys.platform == "win32", "drives": await asyncio.to_thread(disc.drives), "job": st.rip.on, "folder": str(_folder(st)), "here": _is_local(request)}


@router.get("/disc/{letter}")
async def look(letter: str, request: Request):
    _only_here(request)
    st = _st(request)
    if letter not in await asyncio.to_thread(disc.drives):
        raise HTTPException(404, "There's no CD drive with that letter")
    try:
        toc = await asyncio.to_thread(st.rip.look, letter)
    except disc.DiscError as e:
        raise HTTPException(400, str(e))
    did, info, said = disc.disc_id(toc), None, ""
    try:
        r = await st.musicbrainz.get(f"discid/{did}", inc="recordings+artist-credits", toc=f"{toc['tracks'][0]['n']} {toc['tracks'][-1]['n']} {toc['end'] + 150} " + " ".join(str(t["start"] + 150) for t in toc["tracks"]))
        info = disc.names_from(r, did)
        if info and len(info["tracks"]) != len(toc["tracks"]):
            info = None
    except MusicBrainzError as e:
        said = str(e)
    blank = {"title": "", "artist": "", "year": "", "id": "", "disc": 1, "discs": 1, "tracks": [{"title": f"Track {t['n']}", "artist": ""} for t in toc["tracks"]]}
    return {"known": bool(info), "said": said, **(info or blank), "lengths": [round(t["count"] / 75) for t in toc["tracks"]]}


def _cover(rid: str, size: str = "front-500") -> str:
    return f"https://coverartarchive.org/release/{rid}/{size}"


@router.post("/disc/{letter}")
async def copy(letter: str, body: DiscIn, request: Request):
    _only_here(request)
    st, cover = _st(request), None
    if letter not in await asyncio.to_thread(disc.drives):
        raise HTTPException(404, "There's no CD drive with that letter")
    if re.fullmatch(r"[0-9a-f-]{36}", body.id):
        try:
            r = await st.http.get(_cover(body.id), follow_redirects=True, timeout=20)
            cover = r.content if r.status_code == 200 and len(r.content) < 10_000_000 else None
        except Exception:
            pass
    loop = asyncio.get_running_loop()

    def done(made, on):
        if made:
            local.scan(st.db, local.folders(st.settings))
        loop.call_soon_threadsafe(st.player._broadcast, {"type": "disc", "status": on["status"], "title": body.title, "songs": len(made)})
    info = {**body.model_dump(), "tracks": [{"title": str(t.get("title") or f"Track {i + 1}")[:200], "artist": str(t.get("artist") or "")[:200]} for i, t in enumerate(body.tracks)]}
    try:
        return {"job": await asyncio.to_thread(st.rip.start, letter, info, _folder(st), cover, done)}
    except disc.DiscError as e:
        raise HTTPException(400, str(e))


@router.delete("/disc")
async def stop_copy(request: Request):
    _only_here(request)
    _st(request).rip.stop()
    return {"ok": True}


# ---- records you own ----
class RecordIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    artist: str = Field(min_length=1, max_length=200)
    year: str = Field(default="", max_length=4)
    format: str = Field(default="Vinyl", max_length=40)
    cover: str | None = Field(default=None, max_length=600)
    barcode: str = Field(default="", max_length=20)
    album_id: str | None = Field(default=None, max_length=80)


def name_key(title: str, artist: str) -> str:
    return f"{_fold(re.split(r',| & ', artist)[0])}|{_fold(plain(title))}"


@router.get("/records")
async def records(request: Request):
    return {"records": _st(request).past.get("records", [])}


@router.get("/records/scan/{code}")
async def scan(code: str, request: Request):
    """What a barcode belongs to. Stores print the same one as 12 or 13 digits."""
    if not re.fullmatch(r"\d{8,14}", code):
        raise HTTPException(400, "A barcode is 8 to 14 digits")
    bare = code.lstrip("0")
    try:
        r = await _st(request).musicbrainz.get("release", query=" OR ".join(f"barcode:{x}" for x in dict.fromkeys([code, bare, "0" + bare])), limit=20)
    except MusicBrainzError as e:
        raise HTTPException(502, str(e))
    out = {}
    for x in r.get("releases") or []:
        by = "".join(f"{c.get('name', '')}{c.get('joinphrase', '')}" for c in x.get("artist-credit") or [] if isinstance(c, dict))
        f = next((m.get("format") for m in x.get("media") or [] if m.get("format")), "") or ""
        f = "Vinyl" if "vinyl" in f.lower() else "CD" if "cd" in f.lower() else "Cassette" if "cassette" in f.lower() else f or "CD"
        out.setdefault((name_key(x.get("title") or "", by), f), {"title": x.get("title") or "", "artist": by, "year": (x.get("date") or "")[:4], "format": f, "cover": _cover(x["id"], "front-250"), "barcode": code})
    return {"found": list(out.values())}


@router.post("/records")
async def add_record(body: RecordIn, request: Request):
    st = _st(request)
    was, k = st.past.get("records", []), name_key(body.title, body.artist)
    if any(name_key(x["title"], x["artist"]) == k and x["format"] == body.format for x in was):
        raise HTTPException(409, f"{body.title} is on your shelf already")
    mine = st.facts.albums().get(k) or {}
    new = {**body.model_dump(), "id": uuid.uuid4().hex[:10], "at": time.time(), "album_id": body.album_id or mine.get("id"), "cover": body.cover or mine.get("cover")}
    st.past.put("records", [new, *was])
    return new


@router.delete("/records/{rid}")
async def drop_record(rid: str, request: Request):
    st = _st(request)
    was = st.past.get("records", [])
    st.past.put("records", [x for x in was if x["id"] != rid])
    return {"undo": st.undo.add(lambda: st.past.put("records", was))}


@router.get("/records/{rid}/album")
@_source_errors
async def record_album(rid: str, request: Request):
    """The album to open and play for a record on the shelf."""
    st = _st(request)
    rows = st.past.get("records", [])
    x = next((x for x in rows if x["id"] == rid), None)
    if not x:
        raise HTTPException(404, "That record isn't on your shelf anymore")
    if not x.get("album_id"):
        x["album_id"] = await st.youtube.find_album(x["title"], x["artist"])
        if not x["album_id"]:
            raise HTTPException(404, f"Couldn't find {x['title']} on YouTube Music")
        st.past.put("records", rows)
    return {"id": x["album_id"]}
