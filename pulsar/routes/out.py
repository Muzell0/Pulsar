"""Away from the screen: cards you scan, running and interval workouts, songs picked for the phone, and a phone that
steers Pulsar on another screen."""
from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import running, shape
from ..cards import CardError, code_path
from ..models import Track
from .flow import _plays
from .library import _decorate, _source_errors, _st
from .settings import _addresses

router = APIRouter(prefix="/api")


# ---- cards (cards.py) ----
def _base(request: Request) -> str | None:
    """Where a phone in the room reaches Pulsar."""
    st = _st(request)
    if not st.settings.shared:
        return None
    ips = [ip for ip in _addresses() if not ip.startswith("100.")]
    return f"http://{ips[0]}:{st.settings.port}" if ips else None


class CardIn(BaseModel):
    kind: str = Field(pattern="^(album|playlist|liked)$")
    id: str = Field(default="", max_length=100)
    title: str = Field(min_length=1, max_length=200)
    sub: str = Field(default="", max_length=200)
    cover: str | None = Field(default=None, max_length=600)


@router.get("/cards")
def cards(request: Request):
    base = _base(request)
    out = [{"code": code, **c, "url": f"{base}/card.html?c={code}" if base else None} for code, c in _st(request).cards.all().items()]
    for c in out:
        c["qr"] = code_path(c["url"]) if c["url"] else None
    return {"cards": sorted(out, key=lambda c: c["at"]), "base": base}


@router.post("/cards")
def add_card(body: CardIn, request: Request):
    try:
        return _st(request).cards.add(body.kind, body.id, body.title, body.sub, body.cover)
    except CardError as e:
        raise HTTPException(400, str(e))


@router.delete("/cards/{code}")
def drop_card(code: str, request: Request):
    st = _st(request)
    gone = st.cards.drop(code)
    return {"undo": st.undo.add(lambda: st.cards.put_back(code, gone)) if gone else None}


@router.post("/guest/card/{code}")
@_source_errors
async def tap(code: str, request: Request):
    """No token here: the code on the card is what counts, and all it does is play that card."""
    try:
        return await _st(request).cards.tap(code)
    except (CardError, ValueError) as e:
        raise HTTPException(404, str(e))


# ---- running (running.py) ----
class RunIn(BaseModel):
    steps: int = Field(ge=90, le=210)       # a minute
    minutes: float = Field(ge=5, le=360)
    source: str = Field(default="all", pattern=r"^(all|liked|playlist:[\w-]+)$")
    warm: bool = True


def _from(st, source: str) -> list[Track]:
    if source == "all":
        return [Track(**t) for t in st.tidy.library().values()]
    tracks = st.db.likes() if source == "liked" else (shape.whole(st.db, source.split(":", 1)[1]) or {}).get("tracks", [])
    return [t if isinstance(t, Track) else Track(**t) for t in tracks]


def _long(st):
    """How long a song is at its own speed, without the silence at its ends."""
    def f(t: Track) -> float:
        trim = st.player.trim(t) or {}
        return max(0.0, (trim.get("end") or t.duration or 0) - (trim.get("start") or 0))
    return f


@router.post("/player/run")
async def run(body: RunIn, request: Request):
    st = _st(request)
    pool = st.rest.without([t for t in _from(st, body.source) if not t.spoken and not st.player.blocked(t)])
    sounds = st.ear.all()
    songs, speeds = running.pick(pool, sounds, body.steps, body.minutes * 60, _long(st), body.warm)
    if len(songs) < 3:
        known = sum(1 for t in pool if (sounds.get(t.id) or {}).get("bpm"))
        raise HTTPException(400, f"Only {len(songs)} of these songs fit {body.steps} steps a minute. " + ("Pulsar learns a song's beat after you play it, so this gets better as you listen." if known < 60 else "Try other songs or a slightly different pace."))
    st.run.start(speeds, body.steps)
    undo = _plays(st, songs, request, source={"href": running.HREF, "title": f"Run at {body.steps}", "kind": "Run"})
    return {"songs": len(songs), "minutes": round(sum(_long(st)(t) / speeds[t.id] for t in songs) / 60), "undo": undo}


class WorkoutIn(BaseModel):
    minutes: float = Field(ge=1, le=180)
    source: str = Field(default="all", pattern=r"^(all|liked|playlist:[\w-]+)$")


@router.post("/player/workout")
async def workout(body: WorkoutIn, request: Request):
    """The songs with the most energy, shuffled."""
    import random
    st = _st(request)
    sounds, lasts = st.ear.all(), _long(st)
    pool = [t for t in st.rest.without(_from(st, body.source)) if not t.spoken and not st.player.blocked(t) and lasts(t) <= 600]
    if not pool:
        raise HTTPException(400, "There's nothing in there to play")
    pool.sort(key=lambda t: -((sounds.get(t.id) or {}).get("energy") or 0.3) + random.uniform(0, 0.25))
    out, total = [], 0.0
    for t in pool:
        out.append(t)
        total += lasts(t) or 200
        if total > body.minutes * 60 + 240:
            break
    return {"songs": len(out), "undo": _plays(st, out, request, source={"href": "#/intervals", "title": "Workout", "kind": "Workout"})}


# ---- songs picked for the phone (js/pocket.js) ----
def pick_for_phone(st, room: float, now: float | None = None) -> list[Track]:
    """What you'll likely want next without the PC: what you play now, what you just liked, and some old favorites."""
    now = now or time.time()
    lib, points = {i: Track(**t) for i, t in st.tidy.library().items()}, {}
    by_key = {}
    from ..db import song_key
    for t in lib.values():
        by_key.setdefault(song_key(t), t)
    for p in st.past.plays():
        t = by_key.get(p.key)
        if t:
            days = (now - p.at) / 86400
            points[t.id] = points.get(t.id, 0) + (3 * 0.5 ** (days / 10) + 0.12)  # lately counts most, old favorites still a little
    for tid, at in st.db.liked_dates().items():
        if tid in lib:
            points[tid] = points.get(tid, 0) + 0.3 + 4 * 0.5 ** (max(0, now - at) / 86400 / 7)
    out, left, artists = [], room, {}
    good = [t for t in st.rest.without([lib[i] for i in points]) if not t.spoken and not st.player.blocked(t) and 30 < (t.duration or 200) < 1200]
    for t in sorted(good, key=lambda t: -points[t.id]):
        who = (t.artists or [""])[0]
        size = (t.duration or 200) * 17_000  # what a song usually takes
        if size > left or artists.get(who, 0) >= max(6, len(good) // 12):
            continue
        out.append(t)
        left -= size
        artists[who] = artists.get(who, 0) + 1
    return out


@router.get("/pocket/picks")
def picks(request: Request, mb: int = 500):
    st = _st(request)
    return {"tracks": _decorate(request, pick_for_phone(st, max(50, min(mb, 20_000)) * 1e6))}


# ---- the phone as a trackpad (js/pad.js) ----
class PadIn(BaseModel):
    to: str = Field(max_length=100)
    do: str = Field(pattern="^(up|down|left|right|ok|back|home|search|full|scroll|text|enter)$")
    text: str = Field(default="", max_length=200)
    by: float = Field(default=0, ge=-4000, le=4000)


@router.get("/pad")
def screens(request: Request):
    p, me = _st(request).player, request.headers.get("x-pulsar-client")
    return {"screens": [{"id": c.id, "name": c.name, "sound": c.id == p.output} for c in p.clients.values() if c.id != me]}


@router.post("/pad")
async def pad(body: PadIn, request: Request):
    p = _st(request).player
    c = p.clients.get(body.to)
    if not c:
        raise HTTPException(404, "That screen isn't open anymore")
    p._send(c, {"type": "pad", "do": body.do, "text": body.text, "by": body.by})
    return {"ok": True}
