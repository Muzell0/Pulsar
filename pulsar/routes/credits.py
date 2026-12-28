"""Who made a song, facts about artists, concerts you've been to, and shows for your calendar."""
from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import credits, family, keep
from ..gigs import calendar
from ..models import Track
from .find import _mb
from .library import _st

router = APIRouter(prefix="/api")


@router.post("/credits")
async def song(track: Track, request: Request):
    return {"groups": await _mb(credits.of_song(_st(request).musicbrainz, track.title, (track.artists or [""])[0]))}


@router.get("/credits/{mbid}")
async def person(mbid: str, request: Request):
    if not credits.MBID.match(mbid):
        raise HTTPException(400, "That isn't someone MusicBrainz knows")
    return await _mb(credits.of_person(_st(request).musicbrainz, mbid))


@router.get("/artist-facts")
async def facts(name: str, request: Request):
    return await _mb(credits.facts(_st(request).musicbrainz, name[:200]))


# ---- a band's people, and an album's booklet ----
@router.get("/band")
async def band(name: str, request: Request):
    return await _mb(family.band(_st(request).musicbrainz, name[:200]))


@router.get("/band/{mbid}")
async def bands(mbid: str, request: Request):
    if not credits.MBID.match(mbid):
        raise HTTPException(400, "That isn't someone MusicBrainz knows")
    return {"bands": await _mb(family.bands_of(_st(request).musicbrainz, mbid))}


class AlbumIn(BaseModel):
    album: str = Field(min_length=1, max_length=300)
    artist: str = Field("", max_length=300)
    count: int = Field(0, ge=0, le=1000)


@router.post("/booklet")
async def booklet(body: AlbumIn, request: Request):
    return await _mb(family.booklet(_st(request).musicbrainz, body.album, body.artist, body.count))


# ---- concerts you've been to ----
class GigIn(BaseModel):
    artist: str = Field(min_length=1, max_length=200)
    day: str = Field(pattern=r"^(19|20)\d\d-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
    venue: str = Field("", max_length=200)
    city: str = Field("", max_length=200)
    note: str = Field("", max_length=2000)


def _gig(request: Request, gid: str):
    if not _st(request).gigs.get(gid):
        raise HTTPException(404, "That concert isn't in your list anymore")
    return _st(request).gigs


@router.get("/gigs")
def gigs(request: Request):
    return {"gigs": _st(request).gigs.all(), "coming": _st(request).gigs.all(coming=True), "ready": _st(request).ready.made()}


@router.post("/gigs")
def add_gig(body: GigIn, request: Request):
    return _st(request).gigs.save(body.model_dump())


@router.put("/gigs/{gid}")
def change_gig(gid: str, body: GigIn, request: Request):
    return _gig(request, gid).save(body.model_dump(), gid)


@router.delete("/gigs/{gid}")
def delete_gig(gid: str, request: Request):
    _gig(request, gid).delete(gid)
    return {"ok": True}


@router.post("/gigs/{gid}/photos")
async def add_photo(gid: str, request: Request, file: UploadFile = File(...)):
    try:
        return _gig(request, gid).add_photo(gid, await file.read(keep.MAX_COVER + 1))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/gigs/{gid}/photos/{name}")
def drop_photo(gid: str, name: str, request: Request):
    return _gig(request, gid).drop_photo(gid, name)


@router.get("/gig-photo/{name}")
def photo(name: str, request: Request):
    path = _st(request).gigs.folder / name
    if not keep.COVER_NAME.fullmatch(name) or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, headers={"Cache-Control": "max-age=31536000, immutable"})


@router.get("/concerts/{cid}/calendar.ics")
def show_file(cid: str, request: Request):
    show = next((c for c in _st(request).db.concerts() if c["id"] == cid), None)
    if not show:
        raise HTTPException(404, "That show isn't in the list anymore")
    return Response(calendar(show), media_type="text/calendar; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="concert.ics"'})
