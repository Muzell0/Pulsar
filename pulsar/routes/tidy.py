"""Keeping your library in order: duplicates, songs that went away, better copies, comparing playlists,
smart playlists, songs you drop on Pulsar, and the map of artists."""
from __future__ import annotations

import asyncio
import hashlib
import re
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from .. import pc, shape, smart, tidy
from ..db import _fold
from ..importers import SearchFailed
from ..incoming import NoMusic
from ..models import Track
from ..sources import local
from .find import _owned
from .library import _decorate, _source_errors, _st

router = APIRouter(prefix="/api")
MAX_SONG = 600 * 1024 * 1024
MAX_ZIP = 3 * 1024 ** 3


def _undo(request: Request, places: int, undo) -> dict:
    return {"places": places, "undo": _st(request).undo.add(undo)}


# ---- the same song twice ----
def _twins(request: Request) -> list[dict]:
    st = _st(request)
    return tidy.duplicates(st.db, set(st.past.get("keep_twins", [])))


@router.get("/tidy/duplicates")
def duplicates(request: Request):
    groups = _twins(request)
    for g in groups[:200]:
        for c, t in zip(g["copies"], _decorate(request, [c["track"] for c in g["copies"]])):
            c["track"] = t
    return {"groups": groups[:200], "count": len(groups)}


class MergeIn(BaseModel):
    key: str = Field(default="", max_length=2000)
    keep: str = Field(default="", max_length=300)   # the copy that stays; empty: the first
    all: bool = False                               # every group, each with its first copy


@router.post("/tidy/merge")
def merge(body: MergeIn, request: Request):
    groups = [g for g in _twins(request) if body.all or g["key"] == body.key]
    if not groups:
        raise HTTPException(404, "Those copies are already one song")
    pairs = []
    for g in groups:
        ids = [c["track"]["id"] for c in g["copies"]]
        keep = body.keep if body.keep in ids and not body.all else ids[0]
        pairs.append(({i for i in ids if i != keep}, Track.model_validate(g["copies"][ids.index(keep)]["track"])))
    places, undo = tidy.swap(_st(request).db, pairs, once=True)
    return {**_undo(request, places, undo), "groups": len(pairs)}


class KeyIn(BaseModel):
    key: str = Field(max_length=2000)


@router.post("/tidy/leave")
def leave(body: KeyIn, request: Request):
    """These are different on purpose: don't show them again."""
    past = _st(request).past
    before = past.get("keep_twins", [])
    past.put("keep_twins", list(dict.fromkeys([*before, body.key])))
    return {"undo": _st(request).undo.add(lambda: past.put("keep_twins", before))}


# ---- songs that went away ----
@router.get("/tidy/dead")
def dead(request: Request):
    st = _st(request)
    return {"songs": st.tidy.dead(), "job": st.tidy.job, "checked": st.past.get("dead_checked"),
            "stand_in": pc.load(st.settings.data_dir).get("stand_in", True)}


@router.post("/tidy/dead/check")
async def check(request: Request):
    return {"job": _st(request).tidy.check()}


class TrackIn(BaseModel):
    track: Track


@router.post("/tidy/instead")
@_source_errors
async def instead(body: TrackIn, request: Request):
    """The best stand-in for a song that's gone, or null."""
    try:
        t = await tidy.replacement(_st(request).youtube, body.track)
    except SearchFailed:
        raise HTTPException(502, "YouTube Music didn't answer. Try again in a moment.")
    return {"track": _decorate(request, [t])[0] if t else None}


class SwapIn(BaseModel):
    old: str = Field(max_length=300)
    track: Track


@router.post("/tidy/swap")
def swap(body: SwapIn, request: Request):
    """This copy in place of that one, everywhere you have it."""
    st = _st(request)
    if body.old == body.track.id:
        raise HTTPException(400, "That's the copy you already have")
    places, undo = tidy.swap(st.db, [({body.old}, body.track)])
    if not places:
        raise HTTPException(404, "That song isn't in your library anymore")
    return _undo(request, places, undo)


@router.post("/tidy/dead/keep")
def keep_dead(body: SwapIn, request: Request):
    _st(request).tidy.alive(body.old, keep=True)
    return {"ok": True}


@router.post("/tidy/copies")
@_source_errors
async def copies(body: TrackIn, request: Request):
    """Other copies of a song to pick from."""
    try:
        found = await _st(request).tidy.copies(body.track)
    except SearchFailed:
        raise HTTPException(502, "YouTube didn't answer. Try again in a moment.")
    return {"copies": [{**c, "track": t} for c, t in zip(found, _decorate(request, [c["track"] for c in found]))],
            "have": body.track.id in _st(request).tidy.library()}


class OnIn(BaseModel):
    on: bool


@router.put("/tidy/stand-in")
def stand_in(body: OnIn, request: Request):
    pc.save(_st(request).settings.data_dir, {"stand_in": body.on})
    if not body.on:
        _st(request).tidy.standing.clear()
    return {"ok": True}


# ---- two playlists next to each other ----
def _list(request: Request, pid: str) -> tuple[str, list[Track]]:
    db = _st(request).db
    if pid == "liked":
        return "Liked Songs", db.likes()
    p = db.playlist(pid)
    if not p:
        raise HTTPException(404, "That playlist doesn't exist anymore")
    return p["name"], [t if isinstance(t, Track) else Track.model_validate(t) for t in p["tracks"]]


@router.get("/compare")
def compare(a: str, b: str, request: Request):
    (name_a, one), (name_b, two) = _list(request, a), _list(request, b)
    editable = lambda pid: pid == "liked" or _st(request).db.playlist_origin(pid) != "spotify-sync"  # noqa: E731
    return {"a": {"id": a, "name": name_a, "count": len(one), "editable": editable(a)}, "b": {"id": b, "name": name_b, "count": len(two), "editable": editable(b)},
            **{k: _decorate(request, v) for k, v in smart.compare(one, two).items()}}


# ---- smart playlists ----
class SmartIn(BaseModel):
    name: str = Field(default="Smart playlist", min_length=1, max_length=120)
    rules: dict


def _rules(d: dict) -> dict:
    try:
        return smart.check(d)
    except (smart.BadRules, TypeError, ValueError) as e:
        raise HTTPException(400, str(e) if isinstance(e, smart.BadRules) else "Those rules can't be read")


@router.get("/smart")
async def smart_fields(request: Request):
    """What a rule can be about."""
    st = _st(request)
    if st.past.get("artist_genres") is None:
        st.facts.start("genres")  # so a rule about genres has something to go by
    return {"fields": {k: {"name": n, "ops": ops, "kind": kind} for k, (n, ops, kind) in smart.FIELDS.items()}, "sorts": smart.SORTS, "genres": sorted(n for n, _ in shape.FAMILIES)}


@router.post("/smart/look")
def smart_look(body: SmartIn, request: Request):
    """How many songs these rules find, and the first few."""
    found = _st(request).smart.tracks(_rules(body.rules))
    return {"count": len(found), "tracks": _decorate(request, found[:5])}


@router.post("/smart")
def smart_new(body: SmartIn, request: Request):
    return {"id": _st(request).smart.save(None, body.name.strip() or "Smart playlist", _rules(body.rules))}


@router.get("/smart/{sid}")
def smart_get(sid: str, request: Request):
    s = _st(request).smart
    try:
        x = s.get(sid)
    except KeyError:
        raise HTTPException(404, "That smart playlist doesn't exist anymore")
    return {**x, "tracks": _decorate(request, s.tracks(x["rules"]))}


@router.put("/smart/{sid}")
def smart_edit(sid: str, body: SmartIn, request: Request):
    try:
        _st(request).smart.save(sid, body.name.strip() or "Smart playlist", _rules(body.rules))
    except KeyError:
        raise HTTPException(404, "That smart playlist doesn't exist anymore")
    return {"ok": True}


@router.delete("/smart/{sid}")
def smart_delete(sid: str, request: Request):
    try:
        name, undo = _st(request).smart.delete(sid)
    except KeyError:
        raise HTTPException(404, "That smart playlist doesn't exist anymore")
    return {"name": name, "undo": _st(request).undo.add(undo)}


# ---- weekly discovery ----
@router.get("/discoveries")
def discoveries(request: Request):
    return {"weeks": _st(request).mixes.weeks()}


# ---- songs dropped on Pulsar ----
@router.post("/files/drop")
async def drop(request: Request, files: list[UploadFile] = File(...)):
    """Audio files from a folder on the computer. One Pulsar already has in your music folders is used from
    there; others are kept in Pulsar's own folder so they still play next week."""
    st = _st(request)
    folder = Path(st.settings.data_dir) / "dropped"
    tracks, skipped = [], []
    for f in files[:200]:
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', " ", Path(f.filename or "song").name).strip(" .") or "song"
        ext = Path(name).suffix.lower()
        if ext not in (*local.AUDIO_EXTS, ".zip"):
            skipped.append(name)
            continue
        folder.mkdir(parents=True, exist_ok=True)
        part, size, sha = folder / f".{hashlib.sha1(name.encode()).hexdigest()[:12]}.part", 0, hashlib.sha1()
        try:
            with open(part, "wb") as out:
                while chunk := await f.read(1024 * 1024):
                    size += len(chunk)
                    if size > (MAX_ZIP if ext == ".zip" else MAX_SONG):
                        raise HTTPException(413, f"{name} is too big")
                    sha.update(chunk)
                    await asyncio.to_thread(out.write, chunk)
            if ext == ".zip":  # an album from a store, like Bandcamp
                try:
                    tracks += await asyncio.to_thread(st.incoming.zip, part)
                except NoMusic:
                    skipped.append(name)
                continue
            have = await asyncio.to_thread(_same_file, st.db, name, size, sha.hexdigest())
            if not have:
                path = folder / name
                if path.exists():
                    path = folder / f"{path.stem[:150]} {sha.hexdigest()[:6]}{ext}"
                part.replace(path)
                try:
                    row = await asyncio.to_thread(local.read_tags, path, path.stat().st_mtime)
                except Exception:
                    path.unlink(missing_ok=True)
                    skipped.append(name)
                    continue
                if not row["duration"]:
                    path.unlink(missing_ok=True)
                    skipped.append(name)
                    continue
                st.db.upsert_local([row])
                have = row["id"]
            tracks.append(st.db.local_track(have))
        finally:
            part.unlink(missing_ok=True)
    return {"tracks": _decorate(request, tracks), "skipped": skipped}


def _same_file(db, name: str, size: int, sha: str) -> str | None:
    """The same file, when Pulsar already knows it from one of your folders."""
    for p in db.local_mtimes():
        path = Path(p)
        try:
            if path.name.casefold() == name.casefold() and path.stat().st_size == size:
                h = hashlib.sha1()
                with open(path, "rb") as f:
                    while chunk := f.read(1024 * 1024):
                        h.update(chunk)
                if h.hexdigest() == sha:
                    return local.track_id_for(path)
        except OSError:
            continue
    return None


# ---- the map of artists ----
@router.get("/artist-map/{channel_id}")
@_source_errors
async def artist_map(channel_id: str, request: Request):
    """One artist, the ones around it, and how much of each you have."""
    st = _st(request)
    a = await st.youtube.artist(channel_id)
    mine: dict[str, int] = {}
    for t, _ in _owned(st).values():
        for x in t.get("artists") or []:
            mine[_fold(x)] = mine.get(_fold(x), 0) + 1
    dot = lambda i, name, cover: {"id": i, "name": name, "cover": cover, "songs": mine.get(_fold(name), 0), "following": st.db.is_following(i)}  # noqa: E731
    return {**dot(channel_id, a["name"], a["cover"]), "tracks": _decorate(request, a["songs"]),
            "near": [dot(r["id"], r["title"], r.get("cover")) for r in a["related"][:10]]}
