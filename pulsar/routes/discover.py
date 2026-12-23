"""Mixes made from your listening, songs that fit a playlist, genres, and your play history."""
from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter, HTTPException, Query, Request

from .library import _decorate, _source_errors, _st

router = APIRouter(prefix="/api")
_BROWSE_FOR = 12 * 3600  # genres hardly change: ask YouTube Music twice a day at most


@router.get("/mixes")
async def mixes(request: Request):
    """The Made for you shelf. Songs come from /api/mixes/<id>."""
    out = []
    st = _st(request)
    for m in [*await asyncio.to_thread(st.friends.together.mixes), *await st.mixes.all()]:
        covers = list(dict.fromkeys(t.cover for t in m["tracks"] if t.cover))[:4]
        out.append({"type": "mix", "id": m["id"], "title": m["name"], "subtitle": m["description"], "covers": covers})
    return {"mixes": out}


@router.get("/mixes/{mid}")
async def mix(mid: str, request: Request):
    st = _st(request)
    m = await asyncio.to_thread(st.friends.together.mix, mid[6:]) if mid.startswith("blend-") else await st.mixes.get(mid)
    if not m:
        raise HTTPException(404, "That mix isn't ready. Play some more music and look again.")
    return {**m, "tracks": _decorate(request, m["tracks"])}


@router.get("/playlists/{pid}/suggestions")
@_source_errors
async def suggestions(pid: str, request: Request):
    """Songs that fit a playlist and aren't in it yet. Different ones each time."""
    st = _st(request)
    p = st.db.playlist(pid)
    if not p:
        raise HTTPException(404, "That playlist doesn't exist anymore")
    if not p["tracks"]:
        return {"tracks": []}
    return {"tracks": _decorate(request, await st.mixes.similar_to(p["tracks"], 10))}


@router.get("/browse")
@_source_errors
async def browse(request: Request):
    """Moods and genres, for the Search page."""
    st = _st(request)
    kept = getattr(st, "browse_kept", None)
    if not kept or time.time() - kept[0] > _BROWSE_FOR:
        kept = st.browse_kept = (time.time(), await st.youtube.genres())
    return {"sections": kept[1]}


@router.get("/browse/{params}")
@_source_errors
async def browse_genre(params: str, request: Request):
    return {"playlists": await _st(request).youtube.genre(params)}


@router.get("/history")
def history(request: Request, before: float = 0, limit: int = Query(100, ge=1, le=500)):
    """Everything you've played, newest first. `next` is the `before` for the page after."""
    rows = _st(request).db.history(before or None, limit)
    tracks = _decorate(request, [t for _, t, _ in rows])
    for d, (at, _, source) in zip(tracks, rows):
        d["played_at"], d["played_from"] = at, source
    return {"tracks": tracks, "next": rows[-1][0] if len(rows) == limit else None}
