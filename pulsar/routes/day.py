"""Your day as a soundtrack, the morning show, getting ready for a concert, and Home Assistant."""
from __future__ import annotations

import io
import zipfile
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import __version__, say, shape
from ..day import FEELS, SHOW, DayError
from ..setlists import SetlistError
from .flow import _plays
from .library import _source_errors, _st
from .settings import _addresses, _is_local

router = APIRouter(prefix="/api")


# ---- your day ----
@router.get("/day")
async def day(request: Request, on: date | None = None):
    st = _st(request)
    out = {**st.day.status(), "blocks": [], "whole": [], "error": None}
    if out["calendar"]:
        try:
            out |= await st.day.plan(on)
        except DayError as e:
            out["error"] = str(e)
    return out


class SetIn(BaseModel):
    calendar: str | None = Field(None, max_length=1000)
    place: str | None = Field(None, max_length=100)
    f: bool | None = None
    auto: bool | None = None


@router.put("/day")
async def setup(body: SetIn, request: Request):
    try:
        await _st(request).day.setup(**body.model_dump())
    except DayError as e:
        raise HTTPException(400, str(e))
    return _st(request).day.status()


class FeelIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    feel: Literal["calm", "focus", "happy", "loud", "usual"]


@router.put("/day/feel")
async def feel(body: FeelIn, request: Request):
    """The music for this event, from now on."""
    _st(request).day.feel(body.title, body.feel)
    return {"ok": True}


class PlayIn(BaseModel):
    feel: str | None = Field(None, max_length=20)  # one stretch of the day. Left out: from now to the next thing
    minutes: float = Field(30, ge=5, le=240)
    name: str = Field("", max_length=200)


@router.post("/player/day")
@_source_errors
async def play(body: PlayIn, request: Request):
    st = _st(request)
    if body.feel and body.feel not in FEELS:
        raise HTTPException(400, "Pick one of the feelings")
    coming = None
    try:
        tracks, coming = (await st.day.songs(body.feel, body.minutes), None) if body.feel else await st.day.queue()
    except DayError as e:
        raise HTTPException(400, str(e))
    if not tracks:
        raise HTTPException(409, "Nothing fits right now. Like some songs first.")
    undo = _plays(st, tracks, request, source={"href": "#/day", "title": body.name or "Your day", "kind": "Your day"})
    return {"songs": len(tracks), "until": coming and {"title": coming["title"], "start": coming["start"].isoformat()}, "undo": undo}


@router.post("/player/morning")
async def morning(request: Request):
    """The morning show, now."""
    import random
    st = _st(request)
    tracks = list(st.alarm.tracks() or st.db.likes())
    if not tracks:
        raise HTTPException(409, "Like some songs first, so there's something to play")
    random.shuffle(tracks)
    tracks, source = await st.day.morning(tracks[:60])
    undo = _plays(st, tracks, request, source=source)
    return {"lines": list(st.dj.shows[SHOW].values()), "undo": undo}


@router.post("/gigs/{gid}/ready")
@_source_errors
async def ready(gid: str, request: Request):
    """The likely setlist as a playlist, now instead of two weeks before."""
    st = _st(request)
    g = st.gigs.get(gid)
    if not g:
        raise HTTPException(404, "That concert isn't in your list anymore")
    try:
        return await st.ready.make(g)
    except SetlistError as e:
        raise HTTPException(400, str(e))


# ---- Home Assistant (web/ha) ----
@router.get("/ha")
def ha(request: Request):
    """What to paste there. Only on the PC itself: the address has the key in it."""
    s, ips = _st(request).settings, _addresses()
    return {"shared": s.shared, "address": f"http://{ips[0]}:{s.port}/?token={s.token}" if s.shared and ips and _is_local(request) else None}


@router.get("/ha/addon.zip")
def ha_zip():
    """The integration, ready to unpack into Home Assistant's config folder."""
    root, out = Path(__file__).parents[1] / "web" / "ha", io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(root.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                z.writestr(f"custom_components/{f.relative_to(root).as_posix()}", f.read_text("utf-8").replace("0.0.0", __version__))
    return Response(out.getvalue(), media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="pulsar-home-assistant.zip"'})


@router.get("/ha/lists")
def lists(request: Request):
    st = _st(request)
    return {"lists": [{"id": "liked", "name": "Liked Songs", "cover": None, "count": len(st.db.likes())},
                      *({"id": f"playlist:{p['id']}", "name": p["name"], "cover": p.get("cover") or (p.get("covers") or [None])[0], "count": p["count"]} for p in st.db.playlists())]}


class HaPlay(BaseModel):
    what: str = Field(min_length=1, max_length=300)  # "liked", "playlist:<id>", or words to look up
    when: Literal["play", "next", "add"] = "play"
    shuffle: bool | None = None


@router.post("/ha/play")
@_source_errors
async def ha_play(body: HaPlay, request: Request):
    st, source = _st(request), None
    if body.what == "liked":
        tracks, source = st.db.likes(), {"href": "#/liked", "title": "Liked Songs", "kind": "Playlist"}
    elif body.what.startswith("playlist:"):
        p = shape.whole(st.db, body.what.split(":", 1)[1])
        if not p:
            raise HTTPException(404, "That playlist isn't there anymore")
        tracks, source = p["tracks"], {"href": f"#/playlist/{p['id']}", "title": p["name"], "kind": "Playlist"}
    else:
        try:
            _, tracks, source = await say._what(st, body.what)
        except say.Unclear as e:
            raise HTTPException(404, str(e))
    if not tracks:
        raise HTTPException(409, "There's nothing in there")
    if body.when == "play":
        st.player.play(list(tracks), None, shuffle=body.shuffle, source=source)
    else:
        (st.player.play_next if body.when == "next" else st.player.add)(list(tracks))
    return {"songs": len(tracks)}
