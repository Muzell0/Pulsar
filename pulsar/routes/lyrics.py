"""Lyrics for a song: look up, make with Whisper, or clear wrong ones."""
from __future__ import annotations

import asyncio

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..lyrics import LyricsUnavailable
from ..models import Track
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


@router.delete("/{track_id}")
async def forget(track_id: str, request: Request):
    """Throw away saved lyrics (e.g. wrong ones) so the next look-up starts fresh."""
    request.app.state.db.delete_lyrics(track_id)
    request.app.state.whisper.jobs.pop(track_id, None)
    return {"ok": True}
