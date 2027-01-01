"""Headings in a playlist, playlists inside playlists, corrected details, genres, and where a song goes (shape.py)."""
from __future__ import annotations

import asyncio
from collections import Counter
from pathlib import Path

import httpx
from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from .. import keep, shape
from ..db import song_key
from ..models import Track
from ..sources import local
from .library import _decorate, _editable, _st
from .settings import _is_local

router = APIRouter(prefix="/api")


def _ids(st, pid: str) -> list[str]:
    p = st.db.playlist(pid)
    if not p:
        raise HTTPException(404, "That playlist doesn't exist anymore")
    return [t.id for t in p["tracks"]]


# ---- headings ----
class SectionIn(BaseModel):
    index: int = Field(ge=0)
    name: str = Field(min_length=1, max_length=80)


class SectionEdit(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    folded: bool | None = None


class StepIn(BaseModel):
    by: int = Field(ge=-1, le=1)


@router.post("/playlists/{pid}/sections")
def new_section(pid: str, body: SectionIn, request: Request):
    st = _st(request)
    ids = _ids(st, pid)
    if body.index >= len(ids):
        raise HTTPException(400, "No song at that spot in the playlist")
    return {"id": st.sections.add(pid, ids, body.index, body.name.strip())}


@router.patch("/playlists/{pid}/sections/{sid}")
def edit_section(pid: str, sid: str, body: SectionEdit, request: Request):
    _st(request).sections.change(pid, sid, **body.model_dump(exclude_none=True))
    return {"ok": True}


@router.delete("/playlists/{pid}/sections/{sid}")
def drop_section(pid: str, sid: str, request: Request):
    st = _st(request)
    before = st.sections.drop(pid, _ids(st, pid), sid)
    return {"undo": st.undo.add(lambda: st.sections.put(pid, before))}


@router.post("/playlists/{pid}/sections/{sid}/move")
def move_section(pid: str, sid: str, body: StepIn, request: Request):
    _editable(request, pid)
    st = _st(request)
    order = st.sections.order(pid, _ids(st, pid), sid, body.by)
    if order:
        with st.db.conn() as c:
            rows = c.execute("SELECT * FROM playlist_items WHERE playlist_id = ? ORDER BY pos", (pid,)).fetchall()
            st.db._rewrite_items(c, pid, [rows[i] for i in order])
    return {"moved": bool(order)}


# ---- playlists inside playlists ----
class InsideIn(BaseModel):
    ids: list[str] = Field(max_length=50)


@router.put("/playlists/{pid}/inside")
def put_inside(pid: str, body: InsideIn, request: Request):
    st = _st(request)
    _ids(st, pid)
    try:
        before = shape.set_children(st.db, pid, body.ids)
    except KeyError:
        raise HTTPException(404, "One of those playlists doesn't exist anymore")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"undo": st.undo.add(lambda: shape.set_children(st.db, pid, before))}


# ---- details you corrected ----
class FixIn(BaseModel):
    track: Track
    title: str = Field(default="", max_length=300)
    artists: list[str] = Field(default=[], max_length=20)
    album: str = Field(default="", max_length=300)
    year: int | None = Field(default=None, ge=1000, le=2200)
    genre: str = Field(default="", max_length=60)
    cover: str | None = Field(default=None, max_length=2000)
    file: bool = False  # write it into the file too


@router.get("/fix/{track_id}")
def fix_now(track_id: str, request: Request):
    """What you typed before, and how the song came."""
    st = _st(request)
    f = st.fixes.all().get(track_id) or {}
    return {"fix": {k: v for k, v in f.items() if k != "was"} or None, "was": f.get("was"), "genres": sorted(n for n, _ in shape.FAMILIES),
            "year": f.get("year") or next((y for k, y in st.facts.years().items() if (t := st.past.songs().get(k)) and t["id"] == track_id), None)}


@router.put("/fix")
async def fix(body: FixIn, request: Request):
    st = _st(request)
    new = {"title": body.title.strip(), "artists": [a.strip() for a in body.artists if a.strip()], "album": body.album.strip(), "year": body.year, "genre": body.genre.strip(), "cover": body.cover}
    if body.file:
        if not _is_local(request):
            raise HTTPException(403, "Changing the file itself only works on the PC Pulsar runs on")
        path = st.db.local_path(body.track.id)
        if not path:
            raise HTTPException(400, "That song isn't one of your own files")
        picked = body.cover if str(body.cover or "").startswith(("/api/playlist-cover/", "https://", "http://")) else None
        try:
            wrote = await asyncio.to_thread(shape.write_file, path, new, await _picture(st, picked) if picked else None)
            st.db.upsert_local([await asyncio.to_thread(local.read_tags, Path(path), Path(path).stat().st_mtime)])
        except Exception as e:
            raise HTTPException(400, f"Couldn't write into the file: {e}")
    before = st.fixes.set(body.track, new)
    st.player._changed()
    t = body.track

    def undo() -> None:
        st.fixes.set(t, before and {k: v for k, v in before.items() if k != "was"})
        st.player._changed()
    return {"track": _decorate(request, [body.track])[0], "undo": None if body.file else st.undo.add(undo),
            **({"wrote": wrote, "cover_left_out": bool(picked) and "cover" not in wrote} if body.file else {})}


async def _picture(st, url: str) -> bytes | None:
    """A cover you picked, or one from the web."""
    name = url.rsplit("/", 1)[-1]
    if url.startswith("/api/playlist-cover/"):
        path = st.settings.data_dir / "covers" / name
        return path.read_bytes() if keep.COVER_NAME.fullmatch(name) and path.is_file() else None
    try:
        r = await st.http.get(url, timeout=20)
        return r.content if r.status_code == 200 and len(r.content) <= keep.MAX_COVER else None
    except httpx.HTTPError:
        return None


@router.post("/fix/{track_id}/back")
async def fix_back(track_id: str, track: Track, request: Request):
    """How the song came."""
    st = _st(request)
    st.fixes.set(track, None)
    st.player._changed()
    return {"ok": True}


@router.post("/fix-cover")
async def fix_cover(request: Request, file: UploadFile = File(...)):
    try:
        return {"cover": keep.save_cover(_st(request).settings.data_dir / "covers", await file.read(keep.MAX_COVER + 1))}
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---- genres ----
def _genres(st) -> dict[str, list[dict]]:
    plays = Counter(p.key for p in st.past.plays())
    songs = [t for t in st.past.songs().values() if not t.get("spoken")]
    have = {song_key(t) for t in songs}
    songs += [t.model_dump() for t in st.db.local_tracks(limit=-1) if song_key(t) not in have]
    return shape.by_genre(songs, st.facts.genres(), st.fixes.all(), plays, shape.own_genres(st.db))


@router.get("/genres-mine")
async def genres(request: Request):
    st = _st(request)
    looking = st.facts.start("genres")
    got = await asyncio.to_thread(_genres, st)
    return {"genres": [{"name": g, "songs": len(ts), "covers": list(dict.fromkeys(t["cover"] for t in ts if t.get("cover")))[:4]} for g, ts in got.items()], "looking": looking["left"]}


@router.get("/genres-mine/{name:path}")
async def genre(name: str, request: Request):
    st = _st(request)
    ts = (await asyncio.to_thread(_genres, st)).get(name)
    if not ts:
        raise HTTPException(404, "Nothing in that genre")
    return {"name": name, "tracks": _decorate(request, ts[:1000])}


# ---- where does this go? ----
@router.post("/fits")
async def fits(track: Track, request: Request):
    st = _st(request)

    def look() -> list[dict]:
        lists = [{**p, "tracks": [t.model_dump() for t in st.db.playlist(p["id"])["tracks"]]} for p in st.db.playlists() if p["origin"] != "spotify-sync" and p["count"] >= 4]
        return shape.fits(track.model_dump(), lists, st.ear.all(), st.facts.genres(), st.fixes.all(), own=shape.own_genres(st.db))
    return {"fits": await asyncio.to_thread(look)}
