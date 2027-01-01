"""Going through your library (sift.py), playing it in other ways, and what Home says about today."""
from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from collections import defaultdict
from datetime import date, datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import lore, past, shape, sift, smart
from ..db import song_key
from ..importers import Wanted
from ..models import Track
from ..sources import local
from .library import _decorate, _source_errors, _st

log = logging.getLogger("pulsar.sift")
router = APIRouter(prefix="/api")
ALBUMS = 12   # shuffled albums put in the queue at once
_later: set[asyncio.Task] = set()


def in_background(job) -> None:
    task = asyncio.get_running_loop().create_task(job)
    _later.add(task)
    task.add_done_callback(_later.discard)


def _client(request: Request) -> str | None:
    return request.headers.get("x-pulsar-client")


# ---- playing ----
class OnIn(BaseModel):
    on: bool = True


@router.post("/player/once")
async def once(body: OnIn, request: Request):
    p = _st(request).player
    if not p.current:
        raise HTTPException(400, "Nothing is playing")
    p.set_once(body.on)
    return {"once": bool(p.once)}


class TimerIn(BaseModel):
    minutes: float = Field(ge=2, le=240)
    source: str = Field(default="liked", pattern=r"^(liked|playlist:[\w-]+)$")


def _lasts(p):
    def f(t: Track) -> float:
        trim = p.trim(t) or {}
        d = (trim.get("end") or t.duration or 0) - (trim.get("start") or 0)
        return max(0.0, d / (p.speed_song or 1) - p.crossfade)
    return f


@router.post("/player/timer")
async def timer(body: TimerIn, request: Request):
    """Songs that end exactly when the time's up."""
    st = _st(request)
    if body.source == "liked":
        tracks = st.db.likes()
    else:
        pl = shape.whole(st.db, body.source.split(":", 1)[1])
        tracks = pl["tracks"] if pl else []
    tracks = [t for t in st.rest.without(tracks) if not t.spoken and not st.people.blocked(t)]
    p = st.player
    picked = sift.fit(tracks, body.minutes * 60 - p.crossfade, _lasts(p))
    total = sum(map(_lasts(p), picked)) + (p.crossfade if picked else 0)
    if not picked or abs(total - body.minutes * 60) > 45:
        raise HTTPException(400, "Not enough songs of the right lengths there. Pick a bigger playlist or more minutes.")
    before = p.replace_snapshot(picked)
    p.set_repeat("off")
    p.play(picked, start=0, requester=_client(request), shuffle=False, finish="timer")
    return {"songs": len(picked), "ends": time.time() + total, "undo": st.undo.add(lambda: p.unreplace(before)) if before else None}


class AlbumsIn(BaseModel):
    artist_id: str | None = Field(default=None, max_length=100)


@router.post("/player/albums")
@_source_errors
async def shuffle_albums(body: AlbumsIn, request: Request):
    """Albums in a random order, each one front to back: from YouTube Music and your own files."""
    st = _st(request)
    if body.artist_id:
        a = await st.youtube.artist(body.artist_id)
        ids: list = [c["id"] for c in a["albums"]] or [c["id"] for c in a["singles"]]
    else:
        ids = await asyncio.to_thread(st.db.local_albums)
        have = {str(t.album).casefold() for songs in ids for _, t in songs}  # no need to play those from YouTube as well
        ids += {t["album_id"] for t in (await asyncio.to_thread(st.past.songs)).values()
                if str(t.get("album_id") or "").startswith("MPRE") and str(t.get("album")).casefold() not in have}
    random.shuffle(ids)
    ids = ids[:ALBUMS]
    names: list[str] = []

    async def songs(a: str | list) -> list[Track]:
        if isinstance(a, list):
            got, name = await asyncio.to_thread(local.album_order, a), a[0][1].album
        else:
            d = await st.youtube.album(a)
            got, name = [Track.model_validate(t) for t in d["tracks"]], d["name"]
        got = [t for t in got if not st.people.blocked(t)]
        if got:
            names.append(name)
        return got
    first: list[Track] = []
    while ids and not first:
        first = await songs(ids.pop())
    if not first:
        raise HTTPException(400, "No albums to play yet. Like a few songs from albums first.")
    p, mark = st.player, object()
    before = p.replace_snapshot(first)
    p.play(first, start=0, requester=_client(request), shuffle=False, coming=mark)

    async def rest():
        for a in ids:
            try:
                more = await songs(a)
            except Exception as e:
                log.info("Skipping an album: %s", e)
                continue
            if p.coming is not mark:
                return
            p.arrive(more)
        if p.coming is mark:
            p.all_arrived()
    in_background(rest())
    return {"name": names[0], "more": len(ids), "undo": st.undo.add(lambda: p.unreplace(before)) if before else None}


# ---- a song that needs a rest ----
class RestIn(BaseModel):
    track: Track
    days: float = Field(default=30, ge=1, le=366)


@router.post("/rest")
async def rest(body: RestIn, request: Request):
    st = _st(request)
    until = st.rest.start(body.track, body.days * 86400)
    p = st.player
    for i in reversed(range(max(p.index + 1, 0), len(p.queue))):  # it leaves what's coming up too
        if p.queue[i].id == body.track.id:
            p.remove(i)
    return {"until": until}


@router.delete("/rest/{track_id}")
def unrest(track_id: str, request: Request, track: Track | None = None):
    _st(request).rest.stop(track_id, track)
    return {"ok": True}


# ---- lists Pulsar puts together from what you do ----
@router.get("/picks/{kind}")
async def picks(kind: str, request: Request):
    st = _st(request)
    if kind == "resting":
        rows = [{**r["track"], "where": f"Back on {datetime.fromtimestamp(r['until']):%B} {datetime.fromtimestamp(r['until']).day}"} for r in sorted(st.rest.all().values(), key=lambda r: r["until"])]
    elif kind in ("second", "skipped", "unsorted"):
        rows = await asyncio.to_thread({"second": sift.second_chances, "skipped": sift.always_skipped, "unsorted": sift.unsorted}[kind], st.db)
        if kind == "second":
            rows = st.rest.without(rows)
    else:
        raise HTTPException(404, "There's no list like that")
    return {"tracks": _decorate(request, rows)}


class IdsIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=5000)


@router.post("/picks/skipped/clear")
def clear_out(body: IdsIn, request: Request):
    st = _st(request)
    n, undo = sift.clear_out(st.db, set(body.ids))
    return {"removed": n, "undo": st.undo.add(undo)}


@router.get("/deep/{channel_id}")
@_source_errors
async def deep(channel_id: str, request: Request):
    """An artist's songs that hardly anyone plays: everything that isn't in their Popular list."""
    st = _st(request)
    a = await st.youtube.artist(channel_id)
    known = {song_key(t) for t in a["songs"]}
    shelf = a["albums"][:14] + a["singles"][:10]
    gate = asyncio.Semaphore(4)

    async def one(c: dict) -> list[dict]:
        async with gate:
            try:
                return (await st.youtube.album(c["id"]))["tracks"]
            except Exception:
                return []
    views, out = getattr(st.youtube, "views", {}), {}
    for tracks in await asyncio.gather(*(one(c) for c in shelf)):
        for t in tracks:
            if song_key(t) not in known:
                out.setdefault(song_key(t), t)
    seen = sorted((views[t["id"]] for t in out.values() if t["id"] in views))
    mid = seen[len(seen) // 2] if len(seen) > 6 else None
    rows = [t for t in out.values() if mid is None or views.get(t["id"], 0) <= mid]
    random.shuffle(rows)
    return {"name": a["name"], "cover": a["cover"], "tracks": _decorate(request, rows[:60])}


# ---- playlists: together, apart, from text ----
class MergeIn(BaseModel):
    ids: list[str] = Field(min_length=2, max_length=50)
    name: str = Field(min_length=1, max_length=120)


@router.post("/playlists/merge")
def merge(body: MergeIn, request: Request):
    db = _st(request).db
    if missing := [i for i in body.ids if i != "liked" and db.playlist_origin(i) is None]:
        raise HTTPException(404, f"{len(missing)} of those playlists don't exist anymore")
    tracks, dates, doubles = sift.merged(db, body.ids)
    pid = db.create_playlist(body.name)
    if tracks:
        db.add_to_playlist(pid, tracks, dates)
    return {"id": pid, "count": len(tracks), "doubles": doubles}


class SplitIn(BaseModel):
    by: str = Field(pattern=r"^(artist|decade|mood|tempo)$")
    make: list[str] | None = Field(default=None, max_length=400)  # names of the groups to make. None: only look


@router.post("/playlists/{pid}/split")
async def split(pid: str, body: SplitIn, request: Request):
    st = _st(request)
    p = {"name": "Liked Songs", "tracks": st.db.likes()} if pid == "liked" else st.db.playlist(pid)
    if not p:
        raise HTTPException(404, "That playlist doesn't exist anymore")
    years = await asyncio.to_thread(st.facts.years) if body.by == "decade" else {}
    groups = sift.split(p["tracks"], body.by, st.ear.all(), years)
    if body.make is None:
        looking = None
        if body.by == "decade" and any(g["name"] == "Everything else" for g in groups):
            looking = st.facts.start("albums")
        return {"groups": [{"name": g["name"], "count": len(g["tracks"]), "covers": list(dict.fromkeys(t.cover for t in g["tracks"] if t.cover))[:4]} for g in groups], "looking": looking}
    want = [g for g in groups if g["name"] in set(body.make)]
    if not want:
        raise HTTPException(400, "Pick at least one")
    folder = st.db.create_folder(p["name"])
    for g in reversed(want):
        new = st.db.create_playlist(g["name"], f"From {p['name']}", tracks=g["tracks"])
        st.db.move_playlist(new, folder)
    return {"folder": folder, "made": len(want)}


class PasteIn(BaseModel):
    name: str = Field(default="Pasted list", min_length=1, max_length=120)
    text: str = Field(min_length=2, max_length=200_000)


@router.post("/list/paste")
@_source_errors
async def paste(body: PasteIn, request: Request):
    """Text with one song on each line becomes a playlist, looked up in the background like an import."""
    st = _st(request)
    rows = sift.read_list(body.text)
    if not rows:
        raise HTTPException(400, "Pulsar couldn't find any songs in that. Put one on each line, like: Artist - Title")
    rows = await sift.which_way(rows, lambda title, artist: st.past.find(st.youtube, title, artist))
    job = st.importer.start(body.name, [(body.name, [Wanted(t, [a] if a else []) for t, a in rows])], origin="pulsar")
    return {"job": job.public()}


@router.get("/library/spreadsheet")
async def spreadsheet(request: Request):
    st = _st(request)

    def make() -> str:
        return sift.spreadsheet(smart.rows(st.db, st.past, st.songs), {p["id"]: p["name"] for p in st.db.playlists()}, {t["id"]: t["note"] for t in st.songs.notes()})
    return Response(await asyncio.to_thread(make), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="Pulsar library {date.today().isoformat()}.csv"'})


# ---- time capsules ----
class SealIn(BaseModel):
    opens: float


@router.get("/capsules")
def capsules(request: Request):
    st = _st(request)
    return {"opened": st.capsules.open_due(), "capsules": st.capsules.public()}


@router.post("/capsules/{pid}")
def seal(pid: str, body: SealIn, request: Request):
    st = _st(request)
    if st.db.playlist_origin(pid) == "spotify-sync":
        raise HTTPException(409, "This playlist mirrors Spotify, so it would come right back. Make a copy and seal that.")
    try:
        st.capsules.seal(pid, body.opens)
    except KeyError:
        raise HTTPException(404, "That playlist doesn't exist anymore")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"undo": st.undo.add(lambda: st.capsules.open_due(only=pid))}


# ---- what MusicBrainz knows ----
@router.post("/facts/{what}")
async def look_up(what: str, request: Request):
    if what not in ("albums", "artists"):
        raise HTTPException(404, "Nothing like that to look up")
    return _st(request).facts.start(what)


# ---- today, on Home ----
async def _album_of_the_day(st) -> dict | None:
    """One album you know a song or two from and never got into, and why today."""
    today, kept = date.today().isoformat(), st.past.get("day_album")
    if kept and kept["day"] == today:
        return kept["album"]
    plays: dict[str, list] = defaultdict(list)
    for p in await asyncio.to_thread(st.past.plays):
        plays[p.key].append(p.at)
    mine: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for k, t in (await asyncio.to_thread(st.past.songs)).items():
        if str(t.get("album_id") or "").startswith("MPRE"):
            mine[t["album_id"]].append((k, t))
    before, kept_keys = st.past.get("day_albums_before", []), st.past.get("album_keys", {})
    ids = sorted(a for a, songs in mine.items() if len(songs) <= 3)
    random.Random(today).shuffle(ids)
    ids = [a for a in ids if a not in before] + [a for a in before[:-14] if a in ids]  # then the ones from longest ago
    album, asked, failed = None, 0, 0

    def fits(keys: set[str]) -> bool:
        return len(keys) >= 6 and sum(k in plays for k in keys) <= len(keys) / 2

    for aid in ids:
        if aid in kept_keys and not fits(set(kept_keys[aid])):
            continue  # seen before: too small, or you know it by now
        if asked == 8 or failed == 2:
            return None  # the next visit goes on from here
        try:
            asked += 1
            keys = set(await lore.album_keys(st, aid))  # remembered, so each one is only looked at once
            if not fits(keys):
                continue
            d = await st.youtube.album(aid)
        except Exception:
            failed += 1  # this one is gone, or YouTube doesn't answer
            continue
        heard = [k for k in keys if k in plays]
        k, t = max(mine[aid], key=lambda x: len(plays[x[0]]))
        n, last = len(plays[k]), max(plays[k], default=0)
        ago = (time.time() - last) / 86400
        why = (f"You've played {t['title']} {n} times and never heard the other {len(keys) - len(heard)}." if n >= 5
               else f"You last played {t['title']} in {datetime.fromtimestamp(last):%B %Y}. There are {len(keys) - len(heard)} more where that came from." if ago > 60 and last
               else f"You have {t['title']} from it. The other {len(keys) - len(heard)} songs are still waiting.")
        album = {"id": aid, "name": d["name"], "artists": d["artists"], "cover": d["cover"], "why": why, "songs": len(d["tracks"])}
        break
    if not album and failed:
        return None
    st.past.put("day_album", {"day": today, "album": album})
    if album:
        st.past.put("day_albums_before", [*(x for x in before if x != album["id"]), album["id"]][-60:])
    return album


@router.get("/today")
async def today(request: Request):
    st = _st(request)
    opened = st.capsules.open_due()
    births = await asyncio.to_thread(st.facts.birthdays) if st.facts.dates() else []
    return {"album": await _album_of_the_day(st), "birthdays": births[:6], "opened": opened, "then": await asyncio.to_thread(_on_this_day, request)}


def _on_this_day(request: Request) -> dict | None:
    """What you played on this date in the earlier year with the most music."""
    p = _st(request).past
    then = max((d for d in past.on_this_day(p.plays()) if d["plays"] >= 3), key=lambda d: d["plays"], default=None)
    if not then:
        return None
    return {"year": then["year"], "plays": then["plays"], "times": then["top"][0][1], "tracks": _decorate(request, [p.song(x) for x, _ in then["top"]])}
