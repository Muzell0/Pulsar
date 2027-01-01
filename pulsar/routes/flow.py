"""A drive, a path between two songs, scenes, DJ sets, year radio and the discovery cards (flow.py)."""
from __future__ import annotations

import asyncio
import random
import time
import uuid

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import flow, shape
from ..db import song_key
from ..importers import SearchFailed, Wanted, match
from ..models import Track
from .library import _decorate, _source_errors, _st
from .sift import _client, _lasts

router = APIRouter(prefix="/api")


def _plays(st, tracks: list[Track], request: Request, **more) -> str | None:
    """Plays these in place of the queue. Returns the way back."""
    p = st.player
    before = p.replace_snapshot(tracks)
    p.play(tracks, requester=_client(request), shuffle=False, **more)
    return st.undo.add(lambda: p.unreplace(before)) if before else None


# ---- music that ends when you arrive ----
class DriveIn(BaseModel):
    minutes: float = Field(ge=5, le=600)
    source: str = Field(default="liked", pattern=r"^(liked|playlist:[\w-]+)$")


@router.post("/player/drive")
async def drive(body: DriveIn, request: Request):
    st = _st(request)
    pl = None if body.source == "liked" else shape.whole(st.db, body.source.split(":", 1)[1])
    tracks = st.db.likes() if body.source == "liked" else pl["tracks"] if pl else []
    tracks = [t for t in st.rest.without(tracks) if not t.spoken and not st.people.blocked(t)]
    p, marks = st.player, st.songs.all()
    counts: dict[str, int] = {}
    for x in await asyncio.to_thread(st.past.plays):
        counts[x.key] = counts.get(x.key, 0) + 1
    love = {t.id: counts.get(song_key(t.model_dump()), 0) + 40 * ((marks.get(t.id) or {}).get("stars") == 5) for t in tracks}
    lasts, want = _lasts(p), body.minutes * 60 - p.crossfade
    picked = await asyncio.to_thread(flow.drive, tracks, want, love, lasts)
    total = sum(map(lasts, picked)) + p.crossfade
    if not picked or abs(total - body.minutes * 60) > 60:
        raise HTTPException(400, "Not enough songs of the right lengths there. Pick a bigger playlist or a longer drive.")
    p.set_repeat("off")
    undo = _plays(st, picked, request, start=0, finish="drive")
    return {"songs": len(picked), "ends": time.time() + total, "last": picked[-1].title, "undo": undo}


# ---- from this song to that one ----
class PathIn(BaseModel):
    a: Track
    b: Track
    count: int = Field(default=12, ge=4, le=40)


@router.post("/path")
async def path(body: PathIn, request: Request):
    st = _st(request)
    if body.a.id == body.b.id:
        raise HTTPException(400, "Pick two different songs")
    places = await asyncio.to_thread(st.ear.places)
    places = [p for p in places if not st.people.blocked(p["track"])]
    tempo = {k: v.get("bpm") for k, v in st.ear.all().items()}
    try:
        found = flow.path(body.a.model_dump(), body.b.model_dump(), places, tempo, body.count)
    except KeyError as e:
        name = body.a.title if e.args[0] == body.a.id else body.b.title
        raise HTTPException(400, f"Pulsar hasn't listened to {name} yet. Play it once, or like it and let Pulsar listen to your songs under Pick a mood.")
    return {"tracks": _decorate(request, found)}


# ---- scenes: a whole moment, kept ----
class SceneIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    device: dict[str, str] = Field(default={}, max_length=8)  # this device's sound and design, as it keeps them


def _scenes(st) -> list[dict]:
    return st.past.get("scenes", [])


def _about(s: dict) -> dict:
    t = s["queue"][s["index"]] if s["queue"] else None
    return {"id": s["id"], "name": s["name"], "saved": s["saved"], "songs": len(s["queue"]), "track": t, "position": s["position"], "speaker": s["speaker"]["name"] if s["speaker"] else None}


def _speaker(p, was: dict | None) -> str | None:
    """The scene's speaker, if it's open now. A device gets a new id when its window opens again, so then its name decides."""
    if not was or was["id"] in p.clients:
        return was and was["id"]
    return next((c.id for c in sorted(p.clients.values(), key=lambda c: -c.connected_at) if c.name == was["name"]), None)


@router.get("/scenes")
def scenes(request: Request):
    return {"scenes": [_about(s) for s in _scenes(_st(request))]}


@router.post("/scenes")
async def save_scene(body: SceneIn, request: Request):
    st = _st(request)
    p = st.player
    if not p.current:
        raise HTTPException(400, "Play something first. A scene keeps what's playing.")
    if sum(len(v) for v in body.device.values()) > 60_000:
        raise HTTPException(400, "This device's settings are too big to keep")
    out, first = p.clients.get(p.output), max(0, p.index - 20)
    s = {"id": uuid.uuid4().hex[:12], "name": body.name.strip(), "saved": time.time(), "queue": [t.model_dump() for t in p.queue[first:first + 500]], "index": p.index - first,
         "position": round(p.live_position(), 1), "volume": p.volume, "speed": p.speed_song, "pitch": p.pitch, "follows": p.pitch_follows, "repeat": p.repeat, "shuffle": p.shuffle,
         "source": p._source[0] if p._source else None, "speaker": {"id": out.id, "name": out.name} if out else None, "device": body.device}
    st.past.put("scenes", [s, *(x for x in _scenes(st) if x["name"].casefold() != s["name"].casefold())][:40])
    return _about(s)


@router.post("/scenes/{sid}/play")
async def play_scene(sid: str, request: Request):
    st = _st(request)
    p = st.player
    s = next((x for x in _scenes(st) if x["id"] == sid), None)
    if not s:
        raise HTTPException(404, "That scene is gone")
    tracks = [Track(**t) for t in s["queue"]]
    try:
        p._playable(tracks, s["index"])  # before anything changes: this profile may not be allowed to hear it
    except ValueError as e:
        raise HTTPException(400, str(e))
    before, speaker = p.replace_snapshot(tracks), _speaker(p, s["speaker"])
    p._set_shuffle_flag(False)
    if speaker:
        p.set_output(speaker)
    p.speed_song = s["speed"]
    p.set_pitch(s["pitch"], s["follows"])
    p.play(tracks, s["index"], requester=_client(request), source=s["source"], at=s["position"])
    p._set_shuffle_flag(s["shuffle"])
    p.set_repeat(s["repeat"])
    p.set_volume(s["volume"], remember=True)
    return {"name": s["name"], "device": s["device"], "missing": None if speaker or not s["speaker"] else s["speaker"]["name"],
            "undo": st.undo.add(lambda: p.unreplace(before)) if before else None}


@router.delete("/scenes/{sid}")
def drop_scene(sid: str, request: Request):
    st = _st(request)
    was = _scenes(st)
    st.past.put("scenes", [x for x in was if x["id"] != sid])
    return {"undo": st.undo.add(lambda: st.past.put("scenes", was))}


# ---- the songs inside a set ----
class SetIn(BaseModel):
    text: str = Field(default="", max_length=60_000)
    duration: float | None = None


@router.get("/set/{track_id}")
async def set_list(track_id: str, request: Request, duration: float | None = None, look: bool = True):
    """What's in this long mix: kept from last time, or read from the text under the video."""
    st = _st(request)
    kept = st.past.get("tracklists", {})
    if track_id in kept:
        return {"parts": kept[track_id]}
    parts: list[dict] = []
    if look and track_id.startswith("yt:"):
        try:
            d = await st.youtube.details(track_id)
        except Exception:
            return {"parts": [], "failed": True}
        parts = flow.tracklist(d["description"], duration) or flow.tracklist("\n".join(f"{int(c['start']) // 60}:{int(c['start']) % 60:02d} {c['title']}" for c in d["chapters"]), duration)
        st.past.put("tracklists", dict([*kept.items(), (track_id, parts)][-400:]))
    return {"parts": parts}


@router.put("/set/{track_id}")
def write_set(track_id: str, body: SetIn, request: Request):
    """A tracklist you pasted."""
    st = _st(request)
    parts = flow.tracklist(body.text, body.duration)
    if body.text.strip() and not parts:
        raise HTTPException(400, "Pulsar needs at least three lines with a time, like 12:30 Artist - Song")
    kept = st.past.get("tracklists", {})
    st.past.put("tracklists", {**{k: v for k, v in kept.items() if k != track_id}, track_id: parts})
    return {"parts": parts}


class PartIn(BaseModel):
    artist: str = Field(default="", max_length=200)
    song: str = Field(min_length=1, max_length=200)


@router.post("/set-song")
@_source_errors
async def set_song(body: PartIn, request: Request):
    """The real song behind a line in a tracklist."""
    try:
        t = await match(_st(request).youtube, Wanted(body.song, [body.artist] if body.artist else []))
    except SearchFailed:
        raise HTTPException(502, "YouTube didn't answer. Try again in a moment.")
    if not t:
        raise HTTPException(404, f"Couldn't find {body.song} on YouTube Music")
    return {"track": _decorate(request, [t])[0]}


# ---- one year on the radio ----
@router.get("/year/{year}")
async def year(year: int, request: Request):
    if not 1950 <= year <= 2100:
        raise HTTPException(404, "Pick a year from 1950 on")
    st = _st(request)
    mine = await asyncio.to_thread(flow.year_songs, st, year)
    try:
        hits = await asyncio.wait_for(st.youtube.hits(year), 20)
        failed = False
    except Exception:
        hits, failed = [], True
    have = {song_key(t) for t in (await asyncio.to_thread(st.past.songs)).values()} | st.past.ever().keys()
    missed = [t for t in (h.model_dump() for h in hits) if song_key(t) not in have]
    fine = lambda ts: [t for t in ts if not st.people.blocked(t)]
    mine = {k: fine(v) for k, v in mine.items()}
    all_hits, missed = fine([h.model_dump() for h in hits]), fine(missed)
    mix = flow.weave(mine["then"], random.sample(all_hits, len(all_hits)), mine["out"])
    return {"year": year, "failed": failed, "mix": _decorate(request, mix[:150]), "then": _decorate(request, mine["then"][:50]), "out": _decorate(request, mine["out"][:50]), "missed": _decorate(request, missed[:50])}


# ---- discovery cards ----
KEEPERS = "Keepers"


@router.get("/discover/cards")
@_source_errors
async def cards(request: Request, count: int = 12):
    st = _st(request)
    seeds = [t for t in st.db.likes() if t.id.startswith("yt:")]
    if not seeds:
        raise HTTPException(400, "Like a few songs first, so Pulsar knows where to look")
    lately = [Track.model_validate_json(t) for t in {p.key: p.track for p in (await asyncio.to_thread(st.past.plays))[-300:] if p.track}.values()]
    lately = [t for t in lately if t.id.startswith("yt:")]
    picks = random.sample(seeds, min(3, len(seeds))) + random.sample(lately, min(2, len(lately)))
    got = await asyncio.gather(*(st.youtube.radio(t.id, 30) for t in picks), return_exceptions=True)
    lists = [x for x in got if not isinstance(x, BaseException)]
    if not lists:
        raise next(x for x in got if isinstance(x, BaseException))
    have = {song_key(t) for t in (await asyncio.to_thread(st.past.songs)).values()} | st.past.ever().keys()
    never = set(st.past.get("discover_no", []))
    found = [t for i in range(30) for x in lists if i < len(x) for t in [x[i]] if not st.people.blocked(t)]
    why = {t.id: s.title for s, x in zip([p for p, g in zip(picks, got) if not isinstance(g, BaseException)], lists) for t in x}
    return {"cards": [{**t, "because": why.get(t["id"])} for t in _decorate(request, flow.fresh(found, have, never, max(1, min(count, 30))))]}


class KeepIn(BaseModel):
    track: Track
    keep: bool


@router.post("/discover")
def keep(body: KeepIn, request: Request):
    st = _st(request)
    k = song_key(body.track.model_dump())
    if not body.keep:
        no = st.past.get("discover_no", [])
        st.past.put("discover_no", [*(x for x in no if x != k), k][-20_000:])
        return {"undo": st.undo.add(lambda: st.past.put("discover_no", [x for x in st.past.get("discover_no", []) if x != k]))}
    pid = st.past.get("keepers")
    if not pid or not st.db.playlist(pid):
        pid = st.db.create_playlist(KEEPERS, "Songs you kept in Swipe to discover")
        st.past.put("keepers", pid)
    st.db.add_to_playlist(pid, [body.track])
    return {"playlist": pid}
