"""Listening history from other apps, and looking back over all of it."""
from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import date, datetime

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

from .. import lore, past
from ..db import song_key
from ..models import Track
from ..platforms import NAMES, platform_of
from .library import _decorate, _source_errors, _st

router = APIRouter(prefix="/api/past")
MAX_UPLOAD = 1024 * 1024 * 1024


def _songs(request: Request, plays: list[tuple[past.Play, dict]]) -> list[dict]:
    p = _st(request).past
    return _decorate(request, [p.song(play, **more) for play, more in plays])


# ---- bringing it in ----
@router.get("/sources")
def sources(request: Request):
    p = _st(request).past
    lf = p.get("lastfm") or {}
    return {"sources": p.sources(), "job": p.job, "lastfm": {"user": lf.get("user") or "", "key": bool(lf.get("key"))}}


@router.post("/import")
async def import_history(request: Request, files: list[UploadFile] = File(...)):
    blobs, total = {}, 0
    for f in files:
        data = await f.read()
        total += len(data)
        if total > MAX_UPLOAD:
            raise HTTPException(413, "That's more than 1 GB. Pick just the history files.")
        blobs[f.filename or "upload"] = data
    p = _st(request).past
    try:
        found = await asyncio.to_thread(past.read_files, blobs)
    except past.PastError as e:
        raise HTTPException(400, str(e))
    return {"added": [{"app": app, "name": past.APPS[app], "read": len(rows), "new": await asyncio.to_thread(p.add, rows)} for app, rows in found.items()]}


class LastfmIn(BaseModel):
    user: str = Field(min_length=2, max_length=60, pattern=r"^[\w-]+$")
    key: str = Field(default="", max_length=64)  # empty: the one it has


@router.post("/lastfm")
async def lastfm(body: LastfmIn, request: Request):
    st = _st(request)
    key = body.key.strip() or (st.past.get("lastfm") or {}).get("key")
    if not key or not re.fullmatch(r"[0-9a-fA-F]{32}", key):
        raise HTTPException(400, "Last.fm keys are 32 letters and numbers. Copy the one called API key.")
    st.past.put("lastfm", {"user": body.user, "key": key})
    return {"job": st.past.lastfm(lambda: st.http, body.user, key)}


@router.delete("/sources/{app}")
def forget(app: str, request: Request):
    return {"removed": _st(request).past.forget(app)}


# ---- looking back ----
@router.get("/look")
def look(request: Request, year: int = Query(0, ge=0, le=9999)):
    p = _st(request).past
    plays = p.plays()
    years = sorted({datetime.fromtimestamp(x.at).year for x in plays}, reverse=True)
    year = year or (years[0] if years else date.today().year)
    pick = lambda rows: _songs(request, [(r["play"], {k: v for k, v in r.items() if k != "play"}) for r in rows])  # noqa: E731
    return {
        "plays": len(plays), "since": plays[0].at if plays else None, "years": years, "stories": past.stories(plays), "year": year,
        "streak": past.streaks(plays), "calendar": past.calendar(plays, year),
        "day": [{"year": d["year"], "plays": d["plays"], "tracks": _songs(request, [(x, {"plays": n}) for x, n in d["top"]])} for d in past.on_this_day(plays)],
        "milestones": pick(past.milestones(plays, 40)), "firsts": pick(past.firsts(plays)),
        "liked": _first_liked(request), "dropped": pick(past.dropped(plays)),
    }


def _first_liked(request: Request) -> list[dict]:
    """The first song you ever liked, when Pulsar knows when that was."""
    with _st(request).db.conn() as c:
        r = c.execute("SELECT track, liked_at FROM likes WHERE liked_at > 86400 ORDER BY liked_at LIMIT 1").fetchone()
    return _decorate(request, [{**json.loads(r["track"]), "at": r["liked_at"]}]) if r else []


@router.get("/month")
async def this_month(request: Request):
    """What's new since the first of the month: artists you'd never played, and albums you heard all of."""
    st = _st(request)
    since = lore.starts("month", time.time())
    return {"artists": len(lore.new_artists(await asyncio.to_thread(st.past.plays), since)), "albums": len(await lore.whole_albums(st, since))}


@router.get("/time/{when}")
def time_machine(when: str, request: Request):
    """A month (2024-06) or one day (2024-06-14)."""
    m = re.fullmatch(r"(\d{4})-(\d\d)(?:-(\d\d))?", when)
    try:
        a = datetime(int(m[1]), int(m[2]), int(m[3] or 1))
        b = datetime.fromordinal(a.toordinal() + 1) if m[3] else datetime(a.year + a.month // 12, a.month % 12 + 1, 1)
    except (TypeError, ValueError):
        raise HTTPException(404)
    plays = _st(request).past.plays()
    here = past.between(plays, a.timestamp(), b.timestamp())
    first = {}
    for p in plays:
        first.setdefault(p.key, p)
    songs, names = past.top(here, 50)
    new = [x for x in here if first[x.key] is x]
    return {"plays": len(here), "minutes": round(sum(x.seconds for x in here) / 60), "artists": names,
            "tracks": _songs(request, [(x, {"plays": n}) for x, n in songs]),
            "new": _songs(request, [(x, {}) for x in new[:30]]), "new_count": len(new)}


# ---- when, phases, and the year as a story ----
@router.get("/when")
def when(request: Request, days: int = Query(0, ge=0, le=20000)):
    """How much you play in every hour of the week, and what each hour sounds like. days: only the last ones."""
    plays = _st(request).past.plays()
    if days:
        plays = [p for p in plays if p.at >= datetime.now().timestamp() - days * 86400]
    cells: dict[int, list[past.Play]] = {}
    for p in plays:
        d = datetime.fromtimestamp(p.at)
        cells.setdefault(d.weekday() * 24 + d.hour, []).append(p)
    at = {song_key(p["track"]): (p["x"], p["y"]) for p in _st(request).ear.places()}  # calm or wild, sad or happy, next to your other songs

    def mood(here: list[past.Play]) -> str | None:
        known = [at[p.key] for p in here if p.key in at]
        if len(known) < 3:
            return None
        happy, wild = (sum(x) / len(known) >= usual for x, usual in zip(zip(*known), middle))
        return ("happy" if happy else "dark") if wild else ("warm" if happy else "quiet")

    known = [at[p.key] for p in plays if p.key in at]
    middle = [sum(x) / len(known) for x in zip(*known)]  # against your usual, or a love of sad songs would make every hour sad
    parts = {}
    for name, hours in (("morning", range(5, 12)), ("afternoon", range(12, 17)), ("evening", range(17, 22)), ("night", (22, 23, 0, 1, 2, 3, 4))):
        for week, days_ in (("week", range(5)), ("weekend", (5, 6))):
            here = [p for d in days_ for h in hours for p in cells.get(d * 24 + h, [])]
            parts[f"{week}-{name}"] = {"plays": len(here), "artists": past.top(here, 3)[1][:3], "mood": mood(here)}
    return {"plays": len(plays), "grid": [len(cells.get(i, [])) for i in range(168)], "moods": [mood(cells.get(i, [])) for i in range(168)], "parts": parts}


@router.get("/when/{cell}")
def when_cell(cell: int, request: Request, days: int = Query(0, ge=0, le=20000)):
    """What you play in one hour of the week (0: Monday at midnight)."""
    since = datetime.now().timestamp() - days * 86400 if days else 0
    here = [p for p in _st(request).past.plays() if p.at >= since and (lambda d: d.weekday() * 24 + d.hour)(datetime.fromtimestamp(p.at)) == cell]
    songs, names = past.top(here, 30)
    return {"plays": len(here), "artists": names[:5], "tracks": _songs(request, [(p, {"plays": n}) for p, n in songs])}


@router.get("/eras")
def eras(request: Request):
    out = past.eras(_st(request).past.plays())
    for e in out:
        songs, _ = past.top(e.pop("list"), 30)
        e["tracks"] = _songs(request, [(p, {"plays": n}) for p, n in songs])
    return {"eras": out}


@router.get("/wrapped/{year}")
def wrapped(year: int, request: Request):
    plays = _st(request).past.plays()
    if not 1970 <= year <= 9998:
        raise HTTPException(404)
    w = past.wrapped(plays, year)
    if not w:
        raise HTTPException(404, f"Not enough music in {year} for a story yet")
    songs = _songs(request, [(p, {"plays": n}) for p, n in w["top_songs"]])
    return {**w, "top_songs": songs, "find": _songs(request, [(w["find"], {})])[0] if w["find"] else None}


class FindIn(BaseModel):
    title: str = Field(max_length=500)
    artist: str = Field(default="", max_length=500)


@router.post("/find")
@_source_errors
async def find(body: FindIn, request: Request):
    """An old play from another app, looked up so it can play."""
    from ..importers import SearchFailed
    try:
        t = await _st(request).past.find(_st(request).youtube, body.title, body.artist)
    except SearchFailed:
        raise HTTPException(502, "YouTube Music didn't answer. Try again in a moment.")
    if not t:
        raise HTTPException(404, f"Couldn't find {body.title} on YouTube Music")
    return {"track": _decorate(request, [t])[0]}


class SaveTrack(BaseModel):
    title: str = Field(max_length=500)
    artists: list[str] = Field(default=[], max_length=50)
    lookup: bool = False


class SaveIn(BaseModel):
    name: str = Field(max_length=120)
    tracks: list[dict] = Field(min_length=1, max_length=1000)


@router.post("/save")
async def save(body: SaveIn, request: Request):
    """A month as a playlist. Songs that are only names get looked up in the background."""
    st = _st(request)
    if not any(t.get("lookup") for t in body.tracks):
        return {"id": st.db.create_playlist(body.name, "", tracks=[Track.model_validate(t) for t in body.tracks])}
    want = [past.Wanted(t.title, t.artists) for t in map(SaveTrack.model_validate, body.tracks)]
    return {"job": st.importer.start(body.name, [(body.name, want)], origin="pulsar").public()}


# ---- the apps you pay for ----
class CostIn(BaseModel):
    app: str = Field(max_length=20)
    cost: float = Field(ge=0, le=1000)


@router.get("/apps")
def apps(request: Request):
    st = _st(request)
    by = past.in_apps(st.db)
    only = past.only_on(list(by.items()))
    return {"apps": past.by_app(st.past.plays(), st.past.get("costs", {})), "names": {**NAMES},
            "only": [{"app": a, "name": NAMES[a], "count": len(s), "total": len(by[a]), "tracks": _decorate(request, list(s.values())[:500])}
                     for a, s in sorted(only.items(), key=lambda x: -len(x[1]))]}


class KeepIn(BaseModel):
    app: str = Field(max_length=20)
    name: str = Field(min_length=1, max_length=120)


@router.post("/apps/save")
def save_only(body: KeepIn, request: Request):
    """Every song that's only in this app, as a Pulsar playlist. The page shows the first 500."""
    st = _st(request)
    songs = past.only_on(list(past.in_apps(st.db).items())).get(body.app)
    if not songs:
        raise HTTPException(404, "Those songs are in another app too now")
    return {"id": st.db.create_playlist(body.name, "", tracks=list(songs.values())), "count": len(songs)}


@router.put("/apps/cost")
def cost(body: CostIn, request: Request):
    p = _st(request).past
    if body.app not in NAMES:
        raise HTTPException(400, "Unknown app")
    costs = p.get("costs", {})
    costs[body.app] = body.cost
    if not body.cost:
        costs.pop(body.app)
    p.put("costs", costs)
    return {"ok": True}
