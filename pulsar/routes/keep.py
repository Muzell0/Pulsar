"""A playlist's older days, the trash and covers you picked."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import keep
from ..models import Track
from .library import _decorate, _editable, _st

router = APIRouter(prefix="/api")
folder = lambda request: _st(request).settings.data_dir / "covers"  # noqa: E731


def _db(request: Request, pid: str):
    db = _st(request).db
    if db.playlist_origin(pid) is None:
        raise HTTPException(404, "That playlist doesn't exist anymore")
    return db


# ---- history ----
@router.get("/playlists/{pid}/history")
def history(pid: str, request: Request):
    return {"days": keep.history(_db(request, pid), pid), "editable": _st(request).db.playlist_origin(pid) != "spotify-sync"}


@router.get("/playlists/{pid}/history/{day}")
def one_day(pid: str, day: date, request: Request):
    try:
        return {"tracks": _decorate(request, keep.day_tracks(_db(request, pid), pid, day.isoformat()))}
    except KeyError:
        raise HTTPException(404, "That day isn't kept anymore")


@router.post("/playlists/{pid}/history/{day}")
def bring_back(pid: str, day: date, request: Request):
    _editable(request, pid)
    try:
        undo = keep.bring_back(_db(request, pid), pid, day.isoformat())
    except KeyError:
        raise HTTPException(404, "That day isn't kept anymore")
    return {"ok": True, "undo": _st(request).undo.add(undo)}


# ---- the trash ----
@router.get("/trash")
def trash(request: Request):
    return {"playlists": keep.trash(_st(request).db), "days": keep.KEEP_DAYS}


@router.post("/trash/{pid}")
def put_back(pid: str, request: Request):
    try:
        return {"name": keep.put_back(_st(request).db, pid)}
    except KeyError:
        raise HTTPException(404, "That playlist isn't in the trash anymore")


@router.delete("/trash/{pid}")
def delete_one(pid: str, request: Request):
    keep.empty(_st(request).db, pid)
    return {"ok": True}


@router.delete("/trash")
def empty(request: Request):
    keep.empty(_st(request).db)
    return {"ok": True}


# ---- covers ----
class CoverIn(BaseModel):
    track: Track | None = Field(default=None)  # a song's cover. Neither this nor a file: back to its own


@router.put("/playlists/{pid}/cover")
def song_cover(pid: str, body: CoverIn, request: Request):
    db = _db(request, pid)
    if body.track and not body.track.cover:
        raise HTTPException(400, "That song doesn't have a cover")
    keep.set_cover(db, pid, body.track.cover if body.track else None)
    return {"ok": True}


@router.post("/playlists/{pid}/cover")
async def upload_cover(pid: str, request: Request, file: UploadFile = File(...)):
    db = _db(request, pid)
    try:
        url = keep.save_cover(folder(request), await file.read(keep.MAX_COVER + 1))
    except ValueError as e:
        raise HTTPException(400, str(e))
    keep.set_cover(db, pid, url)
    return {"cover": url}


@router.get("/playlist-cover/{name}")
def cover(name: str, request: Request):
    path = folder(request) / name
    if not keep.COVER_NAME.fullmatch(name) or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, headers={"Cache-Control": "max-age=31536000, immutable"})
