"""Lyrics for a song: look up, make with Whisper, or clear wrong ones."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..lyrics import LyricsUnavailable
from ..models import Track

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


@router.delete("/{track_id}")
async def forget(track_id: str, request: Request):
    """Throw away saved lyrics (e.g. wrong ones) so the next look-up starts fresh."""
    request.app.state.db.delete_lyrics(track_id)
    request.app.state.whisper.jobs.pop(track_id, None)
    return {"ok": True}
