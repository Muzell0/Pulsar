"""Podcasts, audiobooks, chapters and bookmarks."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..podcasts import PodcastError, chapters
from .library import _decorate, _st

router = APIRouter(prefix="/api")


async def _pod(work):
    try:
        return await work
    except PodcastError as e:
        raise HTTPException(502, str(e))


def _rows(request: Request, eps: list[dict]) -> list[dict]:
    for e, t in zip(eps, _decorate(request, [e["track"] for e in eps])):
        e["track"] = t
    return eps


class FeedIn(BaseModel):
    url: str = Field(min_length=4, max_length=1000)


class FollowIn(BaseModel):
    follow: bool


class HeardIn(BaseModel):
    heard: bool = True


class FileIn(BaseModel):
    text: str = Field(max_length=5_000_000)


@router.get("/podcasts")
def podcasts(request: Request):
    d = _st(request).podcasts.home()
    return {**d, "going": _rows(request, d["going"]), "new": _rows(request, d["new"])}


@router.get("/podcasts/search")
async def search(request: Request, q: str = Query(min_length=1, max_length=200)):
    return {"shows": await _pod(_st(request).podcasts.search(q))}


@router.post("/podcasts")
async def open_show(body: FeedIn, request: Request):
    return {"id": await _pod(_st(request).podcasts.open(body.url))}


@router.post("/podcasts/file")
async def from_file(body: FileIn, request: Request):
    return await _pod(_st(request).podcasts.add_file(body.text.encode()))


@router.get("/podcasts/{pid}")
def show(pid: str, request: Request):
    p = _st(request).podcasts
    s = p.show(pid)
    if not s:
        raise HTTPException(404, "That show isn't here anymore")
    return {**{k: s[k] for k in ("id", "url", "title", "author", "about", "cover", "site", "error")}, "followed": bool(s["followed"]), "episodes": _rows(request, p.episodes(pid))}


@router.put("/podcasts/{pid}")
def follow(pid: str, body: FollowIn, request: Request):
    _st(request).podcasts.follow(pid, body.follow)
    return {"followed": body.follow}


@router.post("/podcasts/{pid}/refresh")
async def refresh(pid: str, request: Request):
    return {"new": len(await _pod(_st(request).podcasts.refresh(pid)))}


@router.put("/episodes/{eid}")
def heard(eid: str, body: HeardIn, request: Request):
    _st(request).podcasts.set_heard(eid, body.heard)
    return {"heard": body.heard}


# ---- audiobooks ----
class BookIn(BaseModel):
    track: str = Field(max_length=100)
    yes: bool = True


@router.get("/books")
def books(request: Request):
    return {"books": _st(request).books.all()}


@router.put("/books")
def is_book(body: BookIn, request: Request):
    try:
        _st(request).books.set_folder(body.track, body.yes)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0]))
    return {"ok": True}


@router.get("/books/{bid}")
def book(bid: str, request: Request):
    b = _st(request).books.book(bid)
    if not b:
        raise HTTPException(404, "That book isn't here anymore")
    return b


@router.delete("/books/{bid}/spot")
def start_over(bid: str, request: Request):
    _st(request).books.start_over(bid)
    return {"ok": True}


# ---- chapters and bookmarks ----
class MarkIn(BaseModel):
    track: str = Field(max_length=100)
    position: float = Field(ge=0, le=400000)
    note: str = Field("", max_length=200)


@router.get("/spoken/{track_id}")
async def about(track_id: str, request: Request):
    st = _st(request)
    marks = st.books.marks([track_id])
    if track_id.startswith("pod:"):
        e = st.podcasts.episode(track_id)
        return {"chapters": chapters(e["about"], e["track"].duration) if e else [], "marks": marks, "page": f"#/podcast/{e['podcast']}" if e else None}
    bid = st.books.of(track_id)
    return {"chapters": await asyncio.to_thread(st.books.chapters, track_id), "marks": marks, "page": f"#/book/{bid}" if bid else None}


@router.post("/bookmarks")
def mark(body: MarkIn, request: Request):
    return _st(request).books.mark(body.track, body.position, body.note)


@router.delete("/bookmarks/{mid}")
def unmark(mid: str, request: Request):
    _st(request).books.unmark(mid)
    return {"ok": True}
