"""Festival lineups, pictures of playlists, the globe, and albums that are coming (scout.py)."""
from __future__ import annotations

import asyncio
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from .. import keep, scout
from ..db import _fold
from ..importers import Wanted
from .library import _decorate, _source_errors, _st

router = APIRouter(prefix="/api")


# ---- festivals ----
class LineupIn(BaseModel):
    name: str = Field(default="", max_length=100)
    text: str = Field(min_length=1, max_length=60_000)


class ActIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    count: int = Field(default=3, ge=1, le=10)


def _festival(st, f: dict) -> dict:
    know = scout.who_you_know(st)
    return {**f, "days": [{**d, "acts": sorted(({"name": n, "songs": len((k := know.get(_fold(n)) or {"songs": [], "plays": 0})["songs"]), "plays": k["plays"], "cover": next((t["cover"] for t in k["songs"] if t.get("cover")), None),
                                                "artist_id": next((t["artist_id"] for t in k["songs"] if t.get("artist_id") and _fold((t.get("artists") or [""])[0]) == _fold(n)), None)} for n in d["acts"]), key=lambda a: (-a["plays"], -a["songs"]))} for d in f["days"]]}


@router.get("/festivals")
async def festivals(request: Request):
    return {"festivals": [{"id": f["id"], "name": f["name"], "acts": sum(len(d["acts"]) for d in f["days"])} for f in _st(request).past.get("festivals", [])]}


@router.post("/festivals")
async def new_festival(body: LineupIn, request: Request):
    st = _st(request)
    days = scout.lineup(body.text)
    if not days:
        raise HTTPException(400, "Pulsar couldn't find any names in that. Put one on each line, or commas between them.")
    f = {"id": uuid.uuid4().hex[:10], "name": body.name.strip() or "Festival", "days": days}
    st.past.put("festivals", [f, *st.past.get("festivals", [])][:30])
    return {"id": f["id"]}


@router.get("/festivals/{fid}")
async def festival(fid: str, request: Request):
    st = _st(request)
    f = next((f for f in st.past.get("festivals", []) if f["id"] == fid), None)
    if not f:
        raise HTTPException(404, "That lineup is gone")
    return await asyncio.to_thread(_festival, st, f)


@router.delete("/festivals/{fid}")
async def drop_festival(fid: str, request: Request):
    st = _st(request)
    was = st.past.get("festivals", [])
    st.past.put("festivals", [f for f in was if f["id"] != fid])
    return {"undo": st.undo.add(lambda: st.past.put("festivals", was))}


@router.post("/festival-act")
@_source_errors
async def act(body: ActIn, request: Request):
    """A few songs by one act: your own favorites, then what YouTube Music knows them for."""
    st = _st(request)
    mine = ((await asyncio.to_thread(scout.who_you_know, st)).get(_fold(body.name)) or {"songs": []})["songs"][:body.count]
    if len(mine) < body.count:
        have = {t["id"] for t in mine}
        found = scout.by_them(body.name, await st.youtube.search(body.name, "songs", 12))
        mine = [*mine, *(t.model_dump() for t in found if t.id not in have)][:body.count]
    return {"tracks": _decorate(request, mine)}


# ---- the words in a picture ----
@router.post("/read-picture")
async def read_picture(request: Request, file: UploadFile = File(...)):
    data = await file.read(20_000_001)
    kind = keep.picture_kind(data)
    if not kind or len(data) > 20_000_000:
        raise HTTPException(400, "Pick a PNG or JPG picture under 20 MB")
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / f"picture.{kind}"
        p.write_bytes(data)
        try:
            lines = await asyncio.to_thread(scout.read_picture, p)
        except scout.CantRead as e:
            raise HTTPException(400, str(e))
    songs = scout.songs_in(lines)
    return {"lines": lines, "songs": songs, "acts": sum(len(d["acts"]) for d in scout.lineup("\n".join(lines)))}


class SongsIn(BaseModel):
    name: str = Field(default="", max_length=120)
    text: str = Field(min_length=1, max_length=60_000)


@router.post("/read-songs")
async def read_songs(body: SongsIn, request: Request):
    """Lines like "Title - Artist" become a playlist, looked up in the background."""
    rows = [x.strip() for x in body.text.splitlines() if x.strip()][:500]
    wanted = []
    for x in rows:
        title, _, artist = x.rpartition(" - ") if " - " in x else (x, "", "")
        wanted.append(Wanted(title.strip(), [artist.strip()] if artist.strip() else []))
    name = body.name.strip() or "From a picture"
    return {"job": _st(request).importer.start(name, [(name, wanted)]).public()}


# ---- the globe ----
@router.get("/charts/{country}")
@_source_errors
async def charts(country: str, request: Request, name: str = ""):
    if len(country) != 2 or not country.isalpha():
        raise HTTPException(404, "No such country")
    st = _st(request)
    r = await st.youtube.charts(country.upper(), name[:60])
    return {**r, "tracks": _decorate(request, [t for t in r["tracks"] if not st.people.blocked(t)])}


# ---- coming soon ----
@router.get("/coming")
async def coming(request: Request, force: bool = False):
    c = _st(request).coming
    if force or not c.list()["looked"]:
        _st(request).coming_task = asyncio.get_running_loop().create_task(c.look(force))
        await asyncio.sleep(0)
    return c.list()


class OnIn(BaseModel):
    on: bool


@router.put("/coming/{aid}")
async def coming_play(aid: str, body: OnIn, request: Request):
    _st(request).coming.set_play(aid, body.on)
    return {"ok": True}
