"""Mixtapes, album swaps, battles, voice notes (gifts.py), and clips for a story."""
from __future__ import annotations

import asyncio
import subprocess
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from ..models import Track
from ..sources.tools import ffmpeg_path
from .people import _friends, _people, _said_no

router = APIRouter(prefix="/api")
PAGE = "https://muzell0.github.io/pulsar/list/"


class TapeSong(BaseModel):
    track: Track
    words: str = Field("", max_length=140)


class TapeIn(BaseModel):
    friend: str = Field(max_length=64)
    name: str = Field(max_length=60)
    note: str = Field("", max_length=600)
    look: int = Field(0, ge=0, le=5)
    sides: list[list[TapeSong]] = Field(min_length=2, max_length=2)


class SwapIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    artist: str = Field("", max_length=80)
    album_id: str | None = Field(None, max_length=80)
    cover: str | None = Field(None, max_length=600)
    why: str = Field("", max_length=280)


class RateIn(BaseModel):
    stars: int = Field(ge=1, le=5)
    said: str = Field("", max_length=280)


class BattleIn(BaseModel):
    theme: str = Field("", max_length=80)
    weekly: bool = False


def _blocks(request: Request, songs: list[dict]) -> None:
    for t in songs:
        t["blocked"] = _people(request).blocked(t)


@router.get("/gifts")
@_said_no
async def gifts(request: Request):
    f = _friends(request)
    return f.gifts.status() if f.me else {"tapes": [], "swaps": [], "given": [], "battles": {}}


@router.post("/tapes")
@_said_no
async def send_tape(body: TapeIn, request: Request):
    return _friends(request).gifts.send_tape(body.friend, body.name, body.note, body.look, [[(s.track, s.words) for s in side] for side in body.sides])


@router.get("/tapes/{tid}")
@_said_no
async def tape(tid: str, request: Request):
    t = _friends(request).gifts.tape(tid)
    for side in t["sides"]:
        _blocks(request, side)
    return t


@router.post("/tapes/{tid}/open")
@_said_no
async def open_tape(tid: str, request: Request):
    _friends(request).gifts.open_tape(tid)
    return await tape(tid, request)


@router.delete("/tapes/{tid}")
@_said_no
async def drop_tape(tid: str, request: Request):
    _friends(request).gifts.drop_tape(tid)
    return {"ok": True}


@router.get("/swaps/{fid}")
@_said_no
async def swaps(fid: str, request: Request):
    f = _friends(request)
    return {"name": f._get(fid)["name"], "swaps": f.gifts.swaps(fid)}


@router.post("/swaps/{fid}")
@_said_no
async def give(fid: str, body: SwapIn, request: Request):
    _friends(request).gifts.give(fid, body.title, body.artist, body.album_id, body.cover, body.why)
    return await swaps(fid, request)


@router.post("/swaps/{fid}/{sid}/rate")
@_said_no
async def rate(fid: str, sid: str, body: RateIn, request: Request):
    _friends(request).gifts.rate(sid, body.stars, body.said)
    return await swaps(fid, request)


@router.get("/battles/{gid}")
@_said_no
async def battles(gid: str, request: Request):
    f = _friends(request)
    g = f.circles.group(gid)
    out = f.gifts.battles(gid)
    for b in out:
        _blocks(request, b["songs"])
    return {"name": g["name"], "mine": g["owner"] == f.keys.public.hex(), "battles": out}


@router.post("/battles/{gid}")
@_said_no
async def start_battle(gid: str, body: BattleIn, request: Request):
    _friends(request).gifts.start_battle(gid, body.theme, body.weekly)
    return await battles(gid, request)


@router.post("/battles/{gid}/{bid}/enter")
@_said_no
async def enter(gid: str, bid: str, body: Track, request: Request):
    _friends(request).gifts.enter(bid, body)
    return await battles(gid, request)


@router.post("/battles/{gid}/{bid}/vote/{at}")
@_said_no
async def vote(gid: str, bid: str, at: int, request: Request):
    _friends(request).gifts.vote(bid, at)
    return await battles(gid, request)


@router.post("/battles/{gid}/{bid}/next")
@_said_no
async def next_part(gid: str, bid: str, request: Request):
    _friends(request).gifts.next(bid)
    return await battles(gid, request)


@router.delete("/battles/{gid}/{bid}/weekly")
@_said_no
async def not_weekly(gid: str, bid: str, request: Request):
    _friends(request).gifts.end_battles(bid)
    return await battles(gid, request)


@router.post("/friends/{fid}/voice")
@_said_no
async def send_voice(fid: str, request: Request, sound: UploadFile = File(), track: str = Form(""), text: str = Form("", max_length=1000), start: float | None = Form(None)):
    data = await sound.read(4_000_001)
    if len(data) > 4_000_000:
        raise HTTPException(413, "That recording is too long")
    try:
        t = Track.model_validate_json(track) if track else None
    except ValueError:
        raise HTTPException(422, "That isn't a song")
    return await asyncio.to_thread(_friends(request).gifts.send_voice, fid, data, text, t, start)


@router.get("/friends/voice/{mid}.mp3")
@_said_no
async def voice(mid: str, request: Request):
    p = await asyncio.to_thread(_friends(request).gifts.voice, mid)
    if not p:
        raise HTTPException(404, "The voice note hasn't arrived yet")
    return FileResponse(p, media_type="audio/mpeg" if p.suffix == ".mp3" else "audio/ogg")


@router.get("/list-page")
async def list_page(request: Request):
    """Whether the web page playlists open on is up. The songs travel in the link itself, so that page never sees or stores them."""
    try:
        up = (await request.app.state.http.get(PAGE, timeout=6, follow_redirects=True)).status_code == 200
    except Exception:
        up = False
    return {"url": PAGE if up else None}


def _to_mp4(data: bytes) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        a, b = Path(d) / "in.webm", Path(d) / "out.mp4"
        a.write_bytes(data)
        subprocess.run([ffmpeg_path(), "-y", "-loglevel", "error", "-protocol_whitelist", "file", "-f", "matroska", "-i", str(a), "-an", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(b)],
                       check=True, capture_output=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return b.read_bytes()


@router.post("/clip")
async def clip(video: UploadFile = File()):
    """The clip as an MP4, because story apps don't take WebM."""
    data = await video.read(80_000_001)
    if len(data) > 80_000_000:
        raise HTTPException(413, "That clip is too big")
    if not ffmpeg_path():
        raise HTTPException(501, "This PC can't make an MP4 yet. Turn on Downloads once, and Pulsar gets what it needs.")
    try:
        return Response(await asyncio.to_thread(_to_mp4, data), media_type="video/mp4")
    except (subprocess.SubprocessError, OSError):
        raise HTTPException(422, "Couldn't turn that into an MP4")
