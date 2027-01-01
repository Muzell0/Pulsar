"""Profiles and parental controls, friends and messages, concerts."""
from __future__ import annotations

from functools import wraps

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..concerts import ConcertError
from ..friends import FriendError
from ..models import Track
from ..profiles import ProfileError, WrongPin
from .library import _decorate

router = APIRouter(prefix="/api")


def _said_no(fn):
    @wraps(fn)
    async def wrapped(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except WrongPin as e:
            raise HTTPException(403, str(e))
        except (ProfileError, FriendError, ConcertError) as e:
            raise HTTPException(400, str(e))
    return wrapped


# ---- profiles ----------------------------------------------------------------------------
class ProfileIn(BaseModel):
    name: str | None = Field(None, max_length=40)
    color: str | None = Field(None, max_length=9)
    kid: bool | None = None
    limits: dict | None = None


class SwitchIn(BaseModel):
    id: str = Field(max_length=20)
    pin: str | None = Field(None, max_length=8)


class PinIn(BaseModel):
    new: str | None = Field(None, max_length=8)
    old: str | None = Field(None, max_length=8)


def _people(request: Request):
    return request.app.state.people


@router.get("/profiles")
async def profiles(request: Request):
    return _people(request).profiles.public()


@router.post("/profiles")
@_said_no
async def create_profile(body: ProfileIn, request: Request):
    return _people(request).create(name=body.name or "", color=body.color, kid=bool(body.kid))


@router.post("/profiles/switch")
@_said_no
async def switch_profile(body: SwitchIn, request: Request):
    _people(request).switch(body.id, body.pin)
    return _people(request).profiles.public()


@router.put("/profiles/pin")
@_said_no
async def set_pin(body: PinIn, request: Request):
    _people(request).profiles.set_pin(body.new, body.old)
    return _people(request).profiles.public()


@router.patch("/profiles/{pid}")
@_said_no
async def change_profile(pid: str, body: ProfileIn, request: Request):
    return _people(request).change(pid, body.model_dump(exclude_none=True))


@router.delete("/profiles/{pid}")
@_said_no
async def delete_profile(pid: str, request: Request):
    await _people(request).delete(pid)
    return _people(request).profiles.public()


# ---- friends ------------------------------------------------------------------------------
class MeIn(BaseModel):
    name: str | None = Field(None, max_length=40)
    share: bool | None = None


class CodeIn(BaseModel):
    code: str = Field(min_length=1, max_length=1000)


class WriteIn(BaseModel):
    text: str = Field("", max_length=4000)
    track: Track | None = None
    react: bool = False
    start: float | None = Field(None, ge=0, le=86400)


def _friends(request: Request):
    if not _people(request).limits()["friends"]:
        raise HTTPException(403, "Friends and messages are off on this profile")
    return request.app.state.friends


@router.get("/friends")
async def friends(request: Request):
    if not _people(request).limits()["friends"]:
        return {"on": False, "off_here": True, "friends": [], "unread": 0}
    out = request.app.state.friends.status()
    kid = _people(request).profiles.active["kid"]
    for f in out["friends"]:  # what friends play and send follows this profile's limits too
        for t in [f["song"], *((f["week"] or {}).get("songs") or [])]:
            if t:
                t["blocked"] = _people(request).blocked(t)
    if kid:
        out.pop("code", None)
        out["friends"] = [f for f in out["friends"] if f["state"] == "friend"]
    return out


@router.put("/friends/me")
@_said_no
async def friends_me(body: MeIn, request: Request):
    _friends(request).setup(body.name, body.share)
    return _friends(request).status()


@router.delete("/friends/me")
@_said_no
async def friends_off(request: Request):
    _friends(request).turn_off()
    return _friends(request).status()


@router.post("/friends/code")
@_said_no
async def friends_new_code(request: Request):
    _friends(request).new_code()
    return _friends(request).status()


@router.post("/friends")
@_said_no
async def add_friend(body: CodeIn, request: Request):
    f = _friends(request).add(body.code)
    return {"id": f["id"], "name": f["name"], "state": f["state"]}


@router.post("/friends/{fid}/accept")
@_said_no
async def accept_friend(fid: str, request: Request):
    f = _friends(request).accept(fid)
    return {"id": f["id"], "name": f["name"], "state": f["state"]}


@router.delete("/friends/{fid}")
@_said_no
async def remove_friend(fid: str, request: Request):
    _friends(request).remove(fid)
    return {"ok": True}


@router.get("/friends/{fid}/messages")
@_said_no
async def messages(fid: str, request: Request, before: float | None = None, limit: int = Query(50, ge=1, le=200)):
    got = _friends(request).messages(fid, before, limit)
    for m in got:
        if m["track"]:
            m["track"]["blocked"] = _people(request).blocked(m["track"])
    return {"messages": got, "more": len(got) == limit}


@router.post("/friends/{fid}/messages")
@_said_no
async def write(fid: str, body: WriteIn, request: Request):
    return _friends(request).write(fid, body.text, body.track, body.react, body.start)


@router.post("/friends/{fid}/read")
@_said_no
async def read(fid: str, request: Request):
    _friends(request).read(fid)
    return {"unread": _friends(request).unread()}


# ---- groups, the song of the day, taste (circles.py) ----
class GroupIn(BaseModel):
    name: str | None = Field(None, max_length=40)
    add: list[str] | None = Field(None, max_length=20)
    remove: list[str] | None = Field(None, max_length=20)


class PickBody(BaseModel):
    track: Track
    note: str = Field("", max_length=140)


def _blocked(request: Request, rows: list[dict], key: str = "track") -> list[dict]:
    for r in rows:
        if r.get(key):
            r[key]["blocked"] = _people(request).blocked(r[key])
    return rows


@router.post("/groups")
@_said_no
async def new_group(body: GroupIn, request: Request):
    return _friends(request).circles.create(body.name or "", body.add or [])


@router.patch("/groups/{gid}")
@_said_no
async def change_group(gid: str, body: GroupIn, request: Request):
    return _friends(request).circles.change(gid, body.name, body.add, body.remove)


@router.delete("/groups/{gid}")
@_said_no
async def leave_group(gid: str, request: Request):
    _friends(request).circles.leave(gid)
    return {"ok": True}


@router.get("/groups/{gid}/messages")
@_said_no
async def group_messages(gid: str, request: Request, before: float | None = None, limit: int = Query(50, ge=1, le=200)):
    got = _blocked(request, _friends(request).circles.messages(gid, before, limit))
    return {"messages": got, "more": len(got) == limit}


@router.post("/groups/{gid}/messages")
@_said_no
async def group_write(gid: str, body: WriteIn, request: Request):
    return _friends(request).circles.write(gid, body.text, body.track, body.react, body.start)


@router.post("/groups/{gid}/read")
@_said_no
async def group_read(gid: str, request: Request):
    _friends(request).circles.read(gid)
    return {"unread": _friends(request).unread()}


@router.get("/day-songs")
@_said_no
async def day_songs(request: Request):
    f = _friends(request)
    days = f.circles.days() if f.me else []
    for d in days:
        _blocked(request, d["picks"], "song")
    return {"on": bool(f.me), "share": bool(f.me and f.me["share"]), "days": days}


@router.put("/day-songs")
@_said_no
async def pick_day_song(body: PickBody, request: Request):
    _friends(request).circles.pick(body.track, body.note)
    return await day_songs(request)


@router.post("/friends/{fid}/taste")
@_said_no
async def compare_taste(fid: str, request: Request):
    """Send them your top artists and ask for theirs. What's known now comes back; news follows as an event."""
    return _friends(request).circles.ask_taste(fid)


@router.get("/friends/{fid}/taste")
@_said_no
async def taste(fid: str, request: Request):
    f = _friends(request)
    f._get(fid)
    return f.circles.taste(fid)


class FiveIn(BaseModel):
    tracks: list[Track] = Field(max_length=5)


@router.put("/friends/me/five")
@_said_no
async def set_five(body: FiveIn, request: Request):
    """The songs that sum you up, on your page for friends."""
    return {"five": _friends(request).circles.set_five(body.tracks)}


# ---- Blend and shared playlists (together.py) ----
class ShareIn(BaseModel):
    playlist: str = Field(max_length=40)
    friends: list[str] = Field(min_length=1, max_length=20)


@router.post("/blends/{fid}")
@_said_no
async def blend(fid: str, request: Request):
    """Ask a friend for a Blend, or say yes to theirs."""
    return _friends(request).together.blend(fid)


@router.get("/blends/{fid}/songs")
@_said_no
async def blend_songs(fid: str, request: Request):
    """What they play most, for Guess the song."""
    return {"tracks": _decorate(request, _friends(request).together.theirs(fid))}


@router.delete("/blends/{fid}")
@_said_no
async def end_blend(fid: str, request: Request):
    _friends(request).together.end_blend(fid)
    return {"ok": True}


@router.post("/shared")
@_said_no
async def share_playlist(body: ShareIn, request: Request):
    return _friends(request).together.share(body.playlist, body.friends)


@router.post("/shared/{sid}/join")
@_said_no
async def join_playlist(sid: str, request: Request):
    return _friends(request).together.join(sid)


@router.delete("/shared/{sid}")
@_said_no
async def stop_sharing(sid: str, request: Request, friend: str = ""):
    """Stop sharing, leave, or say no. With friend: take that one person out."""
    t = _friends(request).together
    if friend:
        return t.take_out(sid, friend)
    t.leave(sid)
    return {"ok": True}


# ---- concerts -----------------------------------------------------------------------------
class ConcertsIn(BaseModel):
    key: str | None = Field(None, max_length=200)
    place: str | None = Field(None, max_length=100)
    radius: int | None = Field(None, ge=1, le=500)


@router.get("/concerts")
async def concerts(request: Request, artist: str | None = Query(None, max_length=300)):
    st = request.app.state
    rows = st.db.concerts()
    if artist:
        from ..db import _fold
        rows = [r for r in rows if _fold(r["artist"]) == _fold(artist)]
    return {**st.concerts.status(), "concerts": rows}


@router.put("/concerts/setup")
@_said_no
async def concerts_setup(body: ConcertsIn, request: Request):
    c = request.app.state.concerts
    await c.setup(body.key, body.place, body.radius)
    return c.status()


@router.post("/concerts/check")
@_said_no
async def concerts_check(request: Request):
    c = request.app.state.concerts
    await c.check()
    return {**c.status(), "concerts": c.db.concerts()}


@router.post("/concerts/seen")
async def concerts_seen(request: Request):
    request.app.state.db.mark_concerts_seen()
    return {"ok": True}
