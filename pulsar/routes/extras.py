"""Last.fm and ListenBrainz, setlists, places, and samples and covers."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import credits
from ..models import Track
from ..scrobble import NotNow, ScrobbleError
from ..setlists import SetlistError, wanted
from .find import _mb
from .library import _decorate, _source_errors, _st

router = APIRouter(prefix="/api")


# ---- saving plays to other sites ----
async def _site(work):
    try:
        return await work
    except NotNow as e:
        raise HTTPException(502, str(e))
    except ScrobbleError as e:
        raise HTTPException(400, str(e))


@router.get("/scrobble")
def scrobble(request: Request):
    return _st(request).scrobble.status()


class LastfmKeys(BaseModel):
    key: str = Field(max_length=64)
    secret: str = Field(max_length=64)


@router.post("/scrobble/lastfm")
async def scrobble_lastfm(body: LastfmKeys, request: Request):
    return {"url": await _site(_st(request).scrobble.lastfm_start(body.key.strip().lower(), body.secret.strip().lower()))}


@router.post("/scrobble/lastfm/done")
async def scrobble_lastfm_done(request: Request):
    await _site(_st(request).scrobble.lastfm_finish())
    return _st(request).scrobble.status()


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=100, pattern=r"^\s*[\w-]+\s*$")


@router.post("/scrobble/listenbrainz")
async def scrobble_brainz(body: TokenIn, request: Request):
    await _site(_st(request).scrobble.listenbrainz(body.token.strip()))
    return _st(request).scrobble.status()


@router.delete("/scrobble/{site}")
def scrobble_off(site: Literal["lastfm", "listenbrainz"], request: Request):
    _st(request).scrobble.leave(site)
    return _st(request).scrobble.status()


# ---- setlists ----
class KeyIn(BaseModel):
    key: str = Field(max_length=80)


def _setlist(e: SetlistError):
    return HTTPException(400, str(e))


@router.get("/setlists")
async def setlists(request: Request, artist: str, year: str = "", day: str = ""):
    s = _st(request).setlists
    if not s.key:
        return {"has_key": False, "shows": []}
    try:
        return {"has_key": True, "shows": await s.of(artist[:200], year if year.isdigit() else "", day if len(day) == 10 else "")}
    except SetlistError as e:
        raise _setlist(e)


@router.put("/setlists/key")
def setlist_key(body: KeyIn, request: Request):
    try:
        _st(request).setlists.set_key(body.key.strip())
    except SetlistError as e:
        raise _setlist(e)
    return {"ok": True}


class ShowSong(BaseModel):
    title: str = Field(max_length=300)
    by: str | None = Field(None, max_length=200)


class ShowIn(BaseModel):
    artist: str = Field(max_length=200)
    name: str = Field(min_length=1, max_length=120)
    songs: list[ShowSong] = Field(min_length=1, max_length=120)


@router.post("/setlists/save")
async def setlist_save(body: ShowIn, request: Request):
    """Looks the songs up on YouTube Music and makes a playlist, in the background like an import."""
    job = _st(request).importer.start(body.name, [(body.name, wanted(body.model_dump()))])
    return {"job": job.public()}


# ---- samples and covers ----
@router.post("/kin")
async def kin(track: Track, request: Request):
    return await _mb(credits.kin(_st(request).musicbrainz, track.title, (track.artists or [""])[0]))


class NameIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    artist: str = Field("", max_length=200)


@router.post("/song-by-name")
@_source_errors
async def by_name(body: NameIn, request: Request):
    """A song that can play, for one we only know the name of."""
    st = _st(request)
    t = await st.past.find(st.youtube, body.title, body.artist)
    if not t:
        raise HTTPException(404, f"{body.title} isn't on YouTube Music")
    return {"track": _decorate(request, [t.model_dump()])[0]}


# ---- where you were ----
class PlacesOn(BaseModel):
    on: bool


class HereIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class PlaceName(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"\S")


@router.get("/places")
def places(request: Request):
    p = _st(request).places
    found = p.all()
    for x in found:
        x["tracks"] = _decorate(request, x["tracks"])
    return {"on": p.on, "places": found}


@router.put("/places")
def places_on(body: PlacesOn, request: Request):
    _st(request).places.turn(body.on)
    return {"on": body.on}


@router.post("/places/here")
def here(body: HereIn, request: Request):
    p = _st(request).places
    if not p.on:
        raise HTTPException(409, "Remembering places is off")
    return {"place": p.here(body.lat, body.lon)}


@router.post("/places/pick")
def pick(body: PlaceName, request: Request):
    p = _st(request).places
    p.turn(True)
    return {"place": p.pick(body.name)}


@router.delete("/places/pick")
def unpick(request: Request):
    _st(request).places.leave()
    return {"ok": True}


@router.put("/places/{pid}")
def rename(pid: str, body: PlaceName, request: Request):
    _st(request).places.rename(pid, body.name)
    return {"ok": True}


@router.delete("/places/{pid}")
def delete(pid: str, request: Request):
    _st(request).places.delete(pid)
    return {"ok": True}
