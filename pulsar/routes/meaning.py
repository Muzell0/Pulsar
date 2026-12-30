"""What a line means, names for a playlist (brain.py), and words to learn from songs (vocab.py)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import vocab
from ..brain import BrainError, NoKey
from ..models import Track
from ..translate import NoTranslation, translate
from .library import _st
from .settings import _is_local

router = APIRouter(prefix="/api")


async def _asked(coro):
    try:
        return await coro
    except NoKey as e:
        raise HTTPException(409, str(e))
    except BrainError as e:
        raise HTTPException(502, str(e))


# ---- your Claude key ----
class BrainIn(BaseModel):
    key: str | None = Field(None, max_length=400)  # "" forgets it
    model: str | None = Field(None, max_length=100)


@router.get("/brain")
def brain(request: Request):
    return {**_st(request).brain.status(), "here": _is_local(request)}


@router.put("/brain")
async def set_brain(body: BrainIn, request: Request):
    if not _is_local(request):
        raise HTTPException(403, "Add your Claude key in Pulsar on your PC")
    b = _st(request).brain
    try:
        if body.key is not None:
            key = body.key.strip()
            await b.set_key(key) if key else b.forget()
        if body.model:
            b.pick(body.model)
    except BrainError as e:
        raise HTTPException(400, str(e))
    return brain(request)


class LineIn(BaseModel):
    title: str = Field(max_length=300)
    artist: str = Field("", max_length=300)
    lines: list[str] = Field(min_length=1, max_length=1000)
    at: int = Field(ge=0)


@router.post("/brain/line")
async def line(body: LineIn, request: Request):
    lines = [x[:500] for x in body.lines]
    if body.at >= len(lines) or not lines[body.at].strip():
        raise HTTPException(400, "Pick a line with words in it")
    return (await _asked(_st(request).brain.line(body.title, body.artist, lines, body.at))).model_dump()


@router.post("/brain/playlist/{pid}")
async def names(pid: str, request: Request, again: bool = False):
    st = _st(request)
    p = await asyncio.to_thread(st.db.playlist, pid)
    if not p:
        raise HTTPException(404, "That playlist isn't there anymore")
    songs = [t if isinstance(t, dict) else t.model_dump() for t in p["tracks"]]
    if len(songs) < 3:
        raise HTTPException(400, "Put at least three songs in it first")
    step = max(1, len(songs) / 120)  # a long one: songs from all of it
    some = [songs[int(i * step)] for i in range(min(120, len(songs)))]
    return (await _asked(st.brain.names(p["name"], [f"{t['title']} by {', '.join(t['artists'])}"[:200] for t in some], again))).model_dump()


# ---- words to learn ----
class WordIn(BaseModel):
    word: str = Field(min_length=1, max_length=80)
    line: str = Field(max_length=500)
    to: str = Field(pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")


@router.post("/words/meaning")
async def meaning(body: WordIn, request: Request):
    """A word and the line it's in, in your language."""
    st = _st(request)
    try:
        whole = await translate(st.db, st.http, [body.line], body.to)
        alone = await translate(st.db, st.http, [body.word], body.to)
    except NoTranslation as e:
        raise HTTPException(502, str(e))
    lang = whole["from"] or alone["from"]
    first = lambda r: next(iter(r["lines"]), "")  # noqa: E731
    return {"lang": lang, "same": lang.split("-")[0] == body.to.split("-")[0], "word": first(alone), "line": first(whole)}


class KeepIn(BaseModel):
    word: str = Field(min_length=1, max_length=80)
    lang: str = Field(pattern=r"^[a-zA-Z-]{2,10}$")
    meaning: str = Field(min_length=1, max_length=200)
    line: str = Field("", max_length=500)
    line_meaning: str = Field("", max_length=500)
    track: Track | None = None
    at: float | None = Field(None, ge=0, le=36000)


@router.get("/words")
def kept(request: Request):
    return {"words": vocab.all_of(_st(request).db)}


@router.post("/words")
def keep(body: KeepIn, request: Request):
    return {"id": vocab.add(_st(request).db, body.word, body.lang, body.meaning, body.line, body.line_meaning, body.track.model_dump() if body.track else None, body.at)}


class KnewIn(BaseModel):
    knew: bool


@router.post("/words/{wid}")
def answer(wid: int, body: KnewIn, request: Request):
    if not (r := vocab.answer(_st(request).db, wid, body.knew)):
        raise HTTPException(404, "That word isn't there anymore")
    return r


@router.delete("/words/{wid}")
def drop(wid: int, request: Request):
    st = _st(request)
    if not (back := vocab.drop(st.db, wid)):
        raise HTTPException(404, "That word isn't there anymore")
    return {"undo": st.undo.add(back)}
