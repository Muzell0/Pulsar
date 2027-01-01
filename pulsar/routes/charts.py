"""Charts and answers from your own listening (charts.py)."""
from __future__ import annotations

import asyncio
from datetime import date

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import charts, shape
from ..models import Track
from ..sources.youtube import SourceError
from .library import _decorate, _st

router = APIRouter(prefix="/api")
SHOW = "#/chart/show"


def _songs(request: Request, rows: list) -> list[dict]:
    p = _st(request).past
    return _decorate(request, [p.song(x, **more) for x, more in rows])


def _all(st) -> list[dict]:
    """Every week's chart. Kept until something new has played."""
    plays = st.past.plays()
    mark = (len(plays), plays[-1].at if plays else 0, date.today())
    if getattr(st, "chart_kept", (None,))[0] != mark:
        st.chart_kept = (mark, charts.charts(plays))
    return st.chart_kept[1]


def _week(st, day: str) -> tuple[list[dict], dict]:
    all_ = [c for c in _all(st) if c["rows"]]
    if not all_:
        raise HTTPException(404, "Your chart starts after a week of music. Play some, or import your history from another app.")
    return all_, next((c for c in all_ if c["date"] == day), all_[-1])


@router.get("/chart")
async def chart(request: Request, day: str = ""):
    st = _st(request)
    all_, c = await asyncio.to_thread(_week, st, day)
    last = {p.key: p for p in st.past.plays()}
    i = all_.index(c)
    out = [] if not i else [k for k in (r["key"] for r in all_[i - 1]["rows"]) if k not in {r["key"] for r in c["rows"]}]
    ones: list[dict] = []
    for w in all_:
        k = w["rows"][0]["key"]
        if ones and ones[-1]["key"] == k:
            ones[-1]["weeks"] += 1
        else:
            ones.append({"key": k, "date": w["date"], "weeks": 1})
    return {"date": c["date"], "before": all_[i - 1]["date"] if i else None, "after": all_[i + 1]["date"] if i + 1 < len(all_) else None, "newest": all_[-1]["date"],
            "rows": _songs(request, [(last[r["key"]], {"chart": {k: v for k, v in r.items() if k != "key"}}) for r in c["rows"]]),
            "out": _songs(request, [(last[k], {}) for k in out[:5]]),
            "ones": _songs(request, [(last[o["key"]], {"date": o["date"], "weeks": o["weeks"]}) for o in ones[::-1][:24]])}


@router.post("/chart/show")
async def show(request: Request, day: str = "", count: int = Query(40, ge=3, le=40)):
    """The chart as a radio show: from the last place to number one, with the DJ in between."""
    st = _st(request)
    _, c = await asyncio.to_thread(_week, st, day)
    last, rows, tracks, names = {p.key: p for p in st.past.plays()}, c["rows"][:count], [], {}
    gate = asyncio.Semaphore(4)

    async def song(key: str) -> Track | None:
        t = st.past.song(last[key])
        if not t.get("lookup"):
            return Track(**{k: v for k, v in t.items() if k in Track.model_fields})
        async with gate:
            try:
                return await st.past.find(st.youtube, t["title"], t["artists"][0])
            except SourceError:
                return None  # the show goes on without it

    jobs = [asyncio.create_task(song(r["key"])) for r in rows]
    await asyncio.wait(jobs, timeout=20)  # the ones that take longer than that are left out
    found = [j.result() if j.done() else j.cancel() and None for j in jobs]
    for r, t in list(zip(rows, found))[::-1]:
        if t and not st.player.blocked(t):
            tracks.append((r, t))
            names[r["key"]] = (t.title, (t.artists or ["someone"])[0])
    if len(tracks) < 3:
        raise HTTPException(409, "This chart is too short for a show" if len(rows) < 3 else "Pulsar couldn't find enough of these songs on YouTube Music right now. Try again in a bit.")
    d = date.fromisoformat(c["date"])
    said = charts.lines([r for r, _ in tracks[::-1]], names, f"{d.strftime('%B')} {charts.nth(d.day)}")
    st.dj.shows[SHOW] = {t.id: said[r["key"]] for r, t in tracks if r["key"] in said}
    st.player.play([t for _, t in tracks], 0, requester=request.headers.get("x-pulsar-client"), shuffle=False, source={"href": SHOW, "title": f"Your top {len(tracks)}", "kind": "Chart"})
    return {"songs": len(tracks)}


@router.get("/versus")
async def versus(request: Request, a: int = 0, b: int = 0):
    st = _st(request)
    plays = st.past.plays()
    years = sorted({date.fromtimestamp(p.at).year for p in plays}, reverse=True)
    if not a and not b:  # the newest two that can be compared: on January 1 that isn't this year yet
        a, b = await asyncio.to_thread(charts.newest_pair, plays, years)
    b = b or (years[0] if years else 0)
    a = a or next((y for y in years if y < b), 0)
    heard = st.ear.all()
    sounds = {k: heard[t["id"]] for k, t in st.past.songs().items() if t["id"] in heard}
    v = await asyncio.to_thread(charts.versus, plays, a, b, sounds) if a else None
    if v:
        for side in ("then", "now"):
            v[side]["top"] = _songs(request, [(p, {"plays": n}) for p, n in v[side]["top"]])
    return {"years": years, "a": a, "b": b, "versus": v}


@router.get("/river")
async def river(request: Request):
    st = _st(request)
    artists, fixes, own = st.facts.genres(), st.fixes.all(), await asyncio.to_thread(shape.own_genres, st.db)
    if st.past.get("artist_genres") is None or len(artists) < len(st.facts.artists()) * .8:
        st.facts.start("genres")
    genre = {k: shape.genre_of(t, artists, fixes, own) for k, t in st.past.songs().items()}
    plays = st.past.plays()
    for p in plays:  # songs only known from another app: by their artist
        if p.key not in genre:
            genre[p.key] = shape.genre_of({"title": p.title, "artists": [p.artist]}, artists, fixes, own)
    return {**await asyncio.to_thread(charts.river, plays, genre), "status": st.facts.status(), "plays": len(plays)}


# ---- the yearbook ----
class NotesIn(BaseModel):
    page: str = Field(max_length=20, pattern=r"^[a-z0-9-]+$")
    text: str = Field(default="", max_length=2000)


@router.get("/yearbook/{year}")
async def yearbook(year: int, request: Request):
    st = _st(request)
    b = await asyncio.to_thread(charts.yearbook, st.past.plays(), year, st.gigs.all())
    if not b:
        raise HTTPException(404, f"A yearbook needs at least 20 plays in {year}")
    b["ten"] = _songs(request, [(p, {"plays": n}) for p, n in b["ten"]])
    b["find"] = _songs(request, [(b["find"], {})])[0] if b["find"] else None
    b.pop("top_songs")
    for m in b["month_pages"]:
        m["songs"] = _songs(request, [(p, {"plays": n}) for p, n in m["songs"]])
    return {**b, "notes": st.past.get("yearbook_notes", {}).get(str(year), {})}


@router.put("/yearbook/{year}")
async def notes(year: int, body: NotesIn, request: Request):
    p = _st(request).past
    all_ = p.get("yearbook_notes", {})
    all_.setdefault(str(year), {})[body.page] = body.text
    p.put("yearbook_notes", all_)
    return {"ok": True}


# ---- questions ----
class AskIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)


class EventIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    a: date
    b: date


@router.post("/ask-past")
async def ask(body: AskIn, request: Request):
    st = _st(request)
    r = await asyncio.to_thread(charts.ask, st.past.plays(), st.past.songs(), body.text, st.past.get("events", {}))
    songs = r.pop("songs", [])
    return {**r, "tracks": _songs(request, [(p, {"note": note}) for p, note in songs])}


@router.put("/ask-past/event")
async def event(body: EventIn, request: Request):
    p = _st(request).past
    p.put("events", charts.keep_event(p.get("events", {}), body.name, body.a, body.b))
    return {"ok": True}
