"""The party: what the host sees (/api/guests) and what guests may do (/api/guest/<the party's code>/…).
Guests have no token. guests.py checks their code on every request."""
from __future__ import annotations

import io
from functools import wraps

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import shape
from ..guests import Party, PartyError
from ..models import Track
from ..sources.youtube import SourceError
from .settings import _addresses

router = APIRouter(prefix="/api")


def _party(request: Request) -> Party:
    return request.app.state.party


def _told(fn):
    @wraps(fn)
    async def wrapped(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except PartyError as e:
            raise HTTPException(400, str(e))
    return wrapped


def _url(request: Request) -> str | None:
    st, party = request.app.state.settings, _party(request)
    ips = [ip for ip in _addresses() if not ip.startswith("100.")] if st.shared else []  # guests are on the Wi-Fi, not on your Tailscale
    return f"http://{ips[0]}:{st.port}/party.html?c={party.code}" if ips and party.on else None


def _host(request: Request) -> dict:
    return {**_party(request).for_host(), "url": _url(request), "shared": request.app.state.settings.shared}


class RulesIn(BaseModel):
    on: bool | None = None
    ask: bool | None = None
    most: int | None = Field(None, ge=1, le=20)
    skip: bool | None = None


@router.get("/guests")
def party(request: Request):
    return _host(request)


@router.put("/guests")
@_told
async def set_party(body: RulesIn, request: Request):
    p = _party(request)
    if body.on:
        if not request.app.state.settings.shared:
            raise PartyError("Turn on Use Pulsar on other devices in Settings first, so guests' phones can reach this PC")
        p.start()
    elif body.on is False:
        p.stop()
    p.set(body.ask, body.most, body.skip)
    return _host(request)


@router.get("/guests/code.svg")
def code(request: Request):
    import qrcode
    import qrcode.image.svg
    url = _url(request)
    if not url:
        raise HTTPException(404, "There's no party on")
    buf = io.BytesIO()
    qrcode.make(url, image_factory=qrcode.image.svg.SvgPathFillImage, box_size=12, border=2).save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@router.post("/guests/asks/{aid}")
@_told
async def answer(aid: str, request: Request, yes: bool = True):
    _party(request).answer(aid, yes)
    return _host(request)


@router.delete("/guests/songs/{tid}")
@_told
async def veto(tid: str, request: Request):
    _party(request).veto(tid)
    return _host(request)


@router.delete("/guests/people/{gid}")
@_told
async def take_out(gid: str, request: Request):
    _party(request).take_out(gid)
    return _host(request)


class BingoIn(BaseModel):
    playlist: str = Field(max_length=100)


@router.post("/guests/bingo")
@_told
async def bingo(body: BingoIn, request: Request):
    st, p = request.app.state, _party(request)
    if not p.running():
        raise PartyError("Start the party first")
    pl = None if body.playlist == "liked" else shape.whole(st.db, body.playlist)
    tracks = pl["tracks"] if pl else st.db.likes()
    p.start_bingo([t if isinstance(t, Track) else Track(**t) for t in tracks], {"href": "#/party", "title": "Bingo", "kind": "Party"})
    return _host(request)


@router.delete("/guests/bingo")
async def end_bingo(request: Request):
    _party(request).bingo = None
    return _host(request)


# ---- guests' phones ----
class MarkIn(BaseModel):
    at: int = Field(ge=0, le=24)


class JoinIn(BaseModel):
    name: str = Field(max_length=60)


class GuestSong(BaseModel):
    id: str = Field(max_length=100)


class VoteIn(BaseModel):
    id: str = Field(max_length=100)
    way: int = Field(ge=-1, le=1)


def _guest(request: Request, code: str) -> tuple[Party, dict]:
    p = _party(request)
    p.check(code)
    return p, p.guest(request.headers.get("x-guest") or "")


@router.get("/guest/{code}")
@_told
async def guest_state(code: str, request: Request):
    p, g = _guest(request, code)
    return p.for_guest(g)


@router.post("/guest/{code}/join")
@_told
async def join(code: str, body: JoinIn, request: Request):
    p = _party(request)
    p.check(code)
    return p.join(body.name)


@router.get("/guest/{code}/search")
@_told
async def guest_search(code: str, request: Request, q: str = Query(min_length=1, max_length=100)):
    p, g = _guest(request, code)
    p.may_search(g)
    try:
        found = await request.app.state.youtube.search(q, kind="songs")
    except SourceError as e:
        raise HTTPException(502, str(e))
    return {"tracks": p.found(found)}


@router.post("/guest/{code}/songs")
@_told
async def guest_add(code: str, body: GuestSong, request: Request):
    p, g = _guest(request, code)
    return {**p.add(g, body.id), **p.for_guest(g)}


@router.post("/guest/{code}/vote")
@_told
async def guest_vote(code: str, body: VoteIn, request: Request):
    p, g = _guest(request, code)
    p.vote(g, body.id, body.way)
    return p.for_guest(g)


@router.post("/guest/{code}/skip")
@_told
async def guest_skip(code: str, request: Request):
    p, g = _guest(request, code)
    said = p.skip(g)
    return {**said, **p.for_guest(g)}


@router.post("/guest/{code}/mark")
@_told
async def guest_mark(code: str, body: MarkIn, request: Request):
    p, g = _guest(request, code)
    said = p.mark(g, body.at)
    return {**said, **p.for_guest(g)}
