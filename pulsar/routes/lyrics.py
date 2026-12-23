"""Lyrics for a song: look up, make with Whisper, or clear wrong ones."""
from __future__ import annotations

import asyncio

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..lyrics import LyricsUnavailable
from ..models import Track
from ..translate import NoTranslation, translate
from .library import _decorate

router = APIRouter(prefix="/api/lyrics")


@router.post("")
async def lyrics(track: Track, request: Request):
    try:
        return await request.app.state.lyrics.get(track)
    except LyricsUnavailable as e:
        raise HTTPException(502, str(e))


@router.post("/generate")
async def generate(track: Track, request: Request):
    """Make lyrics with Whisper on this computer. Poll POST /api/lyrics for progress."""
    st = request.app.state
    try:
        job = st.whisper.start(track)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"job": job}


# ---- finding a song by its words ----
@router.get("/search")
async def search(request: Request, q: str = Query(min_length=1, max_length=300)):
    w = request.app.state.words
    hits = await asyncio.to_thread(w.search, q)
    return {"tracks": _decorate(request, hits), **await asyncio.to_thread(w.status)}


@router.post("/get-all")
async def get_all(request: Request):
    request.app.state.words.get_all()
    return request.app.state.words.status()


# ---- sing-along spelling ----
class LinesIn(BaseModel):
    lines: list[str] = Field(max_length=2000)


@router.post("/spelling")
def spelling(body: LinesIn, request: Request):
    return request.app.state.spelling.lines([x[:500] for x in body.lines])


@router.post("/spelling/dictionary")
async def dictionary(request: Request):
    try:
        await asyncio.to_thread(request.app.state.spelling.download)
    except (httpx.HTTPError, RuntimeError, OSError, KeyError) as e:
        raise HTTPException(502, f"The dictionary didn't download. {e if isinstance(e, RuntimeError) else 'Check your internet connection and try again.'}")
    return {"ok": True}


# ---- in your language ----
class TranslateIn(LinesIn):
    to: str = Field(pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")


@router.post("/translate")
async def translated(body: TranslateIn, request: Request):
    st = request.app.state
    try:
        return await translate(st.db, st.http, [x[:500] for x in body.lines], body.to)
    except NoTranslation as e:
        raise HTTPException(502, str(e))


# ---- your own words and timing ----
class NudgeIn(BaseModel):
    track_id: str = Field(max_length=300)
    by: float = Field(ge=-30, le=30)


@router.post("/nudge")
def nudge(body: NudgeIn, request: Request):
    try:
        request.app.state.lyrics.nudge(body.track_id, body.by)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


class LineIn(BaseModel):
    t: float = Field(ge=0, le=36000)
    text: str = Field(max_length=500)


class WriteIn(BaseModel):
    track_id: str = Field(max_length=300)
    lines: list[LineIn] | None = Field(default=None, max_length=2000)
    plain: str | None = Field(default=None, max_length=60000)


@router.put("")
def write(body: WriteIn, request: Request):
    """Lyrics you timed by tapping along, or typed in yourself."""
    if not body.lines and not (body.plain or "").strip():
        raise HTTPException(400, "There are no words in that")
    st = request.app.state
    back = st.lyrics.write(body.track_id, [x.model_dump() for x in body.lines or []], body.plain)
    return {"ok": True, "undo": st.undo.add(back)}


@router.delete("/{track_id}")
async def forget(track_id: str, request: Request):
    """Throw away saved lyrics (e.g. wrong ones) so the next look-up starts fresh."""
    request.app.state.db.delete_lyrics(track_id)
    request.app.state.whisper.jobs.pop(track_id, None)
    return {"ok": True}
