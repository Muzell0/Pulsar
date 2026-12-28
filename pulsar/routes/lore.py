"""Trophies, goals, the story of a song, the map of your artists, and discographies (lore.py)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import lore
from ..models import Track
from .library import _decorate, _source_errors, _st

router = APIRouter(prefix="/api")


@router.post("/song/story")
def story(track: Track, request: Request):
    st = _st(request)
    return {**lore.story(st, track.model_dump()), "track": _decorate(request, [track])[0]}


@router.get("/songs/{track_id}/track")
def song(track_id: str, request: Request):
    """A song you have or played, from its id."""
    st = _st(request)
    with st.db.conn() as c:
        r = c.execute("SELECT track FROM likes WHERE id = ? UNION ALL SELECT track FROM history WHERE id = ? UNION ALL SELECT track FROM playlist_items WHERE track_id = ? LIMIT 1", (track_id,) * 3).fetchone()
    if not r:
        raise HTTPException(404, "That song isn't in your library")
    return {"track": _decorate(request, [Track.model_validate_json(r["track"])])[0]}


@router.get("/trophies")
def trophies(request: Request):
    return {"trophies": lore.trophies(_st(request))}


@router.get("/trophies/new")
def new_trophies(request: Request):
    return {"trophies": lore.new_trophies(_st(request))}


@router.get("/goals")
async def goals(request: Request):
    return {"goals": await lore.goals(_st(request)), "kinds": [{"kind": k, "name": n, "each": e, "unit": u, "usual": t} for k, (n, e, u, t) in lore.GOALS.items()]}


class GoalsIn(BaseModel):
    goals: dict[str, int] = Field(max_length=10)


@router.put("/goals")
async def set_goals(body: GoalsIn, request: Request):
    if any(k not in lore.GOALS or not 1 <= n <= 100000 for k, n in body.goals.items()):
        raise HTTPException(400, "Pick a number from 1 up")
    _st(request).past.put("goals", body.goals)
    return await goals(request)


@router.get("/world")
async def world(request: Request):
    st = _st(request)
    looking = st.facts.start("artists")
    return {**await asyncio.to_thread(lore.world, st), "looking": looking["left"]}


@router.get("/discography/{channel_id}")
@_source_errors
async def discography(channel_id: str, request: Request):
    return await lore.discography(_st(request), channel_id)


class TickIn(BaseModel):
    on: bool


@router.put("/discography/album/{album_id}")
def tick(album_id: str, body: TickIn, request: Request):
    """You heard it somewhere Pulsar doesn't know about."""
    past = _st(request).past
    had = [a for a in past.get("albums_ticked", []) if a != album_id]
    past.put("albums_ticked", [*had, album_id][-5000:] if body.on else had)
    return {"ok": True}


@router.get("/favorites")
def favorites(request: Request, n: int = 64):
    return {"tracks": _decorate(request, lore.pairs(_st(request), max(4, min(n, 400))))}
