"""For the phone: the secure address, notifications, songs saved on it, and "What song is this?"."""
from __future__ import annotations

import asyncio
import re
import time

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import hear, webfetch
from ..importers import Wanted, acceptable, score
from ..models import Track
from ..push import KINDS
from ..securelink import LinkError
from .library import _decorate
from .settings import _is_local

router = APIRouter()


# ---- the secure address ----
@router.get("/api/secure")
async def secure(request: Request):
    st = request.app.state
    if not _is_local(request):
        return {"here": False, "url": st.secure.url}
    return {"here": True, "shared": st.settings.shared, **await asyncio.to_thread(st.secure.status)}


@router.get("/api/secure/near")
async def near(request: Request):
    """home: this device reaches Pulsar over your own network, also when it came in through the secure address."""
    handed = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    ip = handed or (request.client.host if request.client else "")
    return {"home": await asyncio.to_thread(request.app.state.secure.near, ip)}


class OnIn(BaseModel):
    on: bool


@router.put("/api/secure")
async def set_secure(body: OnIn, request: Request):
    st = request.app.state
    if not _is_local(request):
        raise HTTPException(403, "Turn this on from the computer running Pulsar.")
    if body.on and not (st.settings.shared and st.settings.token):
        raise HTTPException(409, "Turn on \"Use Pulsar on other devices\" first.")
    try:
        return {"here": True, "shared": st.settings.shared, **await asyncio.to_thread(st.secure.turn_on if body.on else st.secure.turn_off)}
    except LinkError as e:
        return {"here": True, "shared": st.settings.shared, "error": str(e), "fix": e.url, **await asyncio.to_thread(st.secure.status)}


# ---- notifications ----
class PushIn(BaseModel):
    endpoint: str = Field(max_length=1000)
    p256dh: str = Field(default="", max_length=200)
    auth: str = Field(default="", max_length=100)
    name: str = Field(default="Phone", max_length=60)
    what: list[str] = Field(default_factory=lambda: list(KINDS), max_length=10)


@router.get("/api/push")
def push_key(request: Request, endpoint: str = ""):
    p = request.app.state.push
    d = p.get(endpoint) if endpoint else None
    return {"key": p.public, "what": d["what"] if d else None}


@router.put("/api/push")
def push_on(body: PushIn, request: Request):
    st = request.app.state
    try:
        return st.push.add(st.people.profiles.active_id, body.endpoint, body.p256dh, body.auth, body.name, body.what)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/push/off")
def push_off(body: PushIn, request: Request):
    request.app.state.push.remove(body.endpoint)
    return {"ok": True}


@router.post("/api/push/test")
async def push_test(body: PushIn, request: Request):
    p = request.app.state.push
    d = p.get(body.endpoint)
    if not d:
        raise HTTPException(404, "Turn notifications on first")
    try:
        await p.send(d, {"title": "Pulsar", "body": "Notifications work on this device.", "url": "#/home", "tag": "test"})
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    return {"ok": True}


# ---- songs saved on the phone ----
class PlayedIn(BaseModel):
    track: Track
    at: float


@router.post("/api/pocket/played")
def played(body: list[PlayedIn], request: Request):
    """What you played from the phone while it was on its own."""
    db, now, n = request.app.state.db, time.time(), 0
    for p in body[:500]:
        if now - 90 * 86400 < p.at <= now + 300 and not p.track.spoken:
            db.add_history(p.track, at=min(p.at, now))
            n += 1
    return {"added": n}


@router.get("/api/pocket/cover")
async def cover(request: Request, u: str):
    """A song's cover from this address, so the phone can keep it (other sites' pictures can't be kept)."""
    st, url = request.app.state, u
    if re.fullmatch(r"/api/cover/[\w:%.-]+", url):
        r = await st.http.get(f"http://127.0.0.1:{st.settings.port}{url}", timeout=10)
        return Response(r.content, status_code=r.status_code, media_type=r.headers.get("content-type", "image/jpeg"))
    try:
        r = await webfetch.get(st.http, url)
        kind, raw = (r.headers.get("content-type") or "").split(";")[0], b""
        async for part in r.aiter_bytes():
            raw += part
            if len(raw) > 5_000_000:
                break
        await r.aclose()
    except (httpx.HTTPError, webfetch.NotPublic):
        raise HTTPException(502, "The cover isn't answering")
    if r.status_code != 200 or kind not in ("image/jpeg", "image/png", "image/webp") or len(raw) > 5_000_000:
        raise HTTPException(404, "No cover")
    return Response(raw, media_type=kind, headers={"Cache-Control": "max-age=86400"})


# ---- what song is this? ----
class PrintIn(BaseModel):
    uri: str = Field(max_length=70_000)
    ms: int = Field(ge=500, le=30_000)


@router.post("/api/hear")
async def what_song(body: PrintIn, request: Request):
    st = request.app.state
    try:
        found = await hear.ask(st.http, body.uri, body.ms)
    except hear.HearError as e:
        raise HTTPException(502, str(e))
    if not found:
        return {"found": None, "track": None}
    want = Wanted(found["title"], [found["artist"]], found["album"], None)
    try:
        options = await st.youtube.search(f"{found['title']} {found['artist']}", limit=8)
    except Exception:
        options = []
    options = [t for t in options if acceptable(want, t)] or options[:1]
    best = max(options, key=lambda t: score(want, t), default=None)
    return {"found": found, "track": _decorate(request, [best])[0] if best else None}
