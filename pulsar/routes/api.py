"""JSON API: search, library, likes, player control, live events.

Every player command accepts an optional `X-Pulsar-Client` header so Pulsar
knows which device asked. Requests without it (Stella, scripts, curl) still
work and play on the most recently opened Pulsar tab.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import time
import uuid

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..plugins import PluginError
from ..models import Track
from ..sources import local
from ..sources.soundcloud import SoundCloudError
from ..sources.youtube import SourceError
from .settings import _is_local
from .sift import in_background

router = APIRouter(prefix="/api")


def _state(request: Request):
    return request.app.state


# ---- search & discovery ------------------------------------------------------
@router.get("/search")
async def search(request: Request, q: str = Query(min_length=1, max_length=200), kind: str = "songs"):
    """kind: songs (YouTube Music), videos (all of YouTube), soundcloud."""
    st = _state(request)
    try:
        if kind == "soundcloud":
            tracks = await st.soundcloud.search(q)
        elif kind.startswith("plug:"):
            tracks = await st.plugins.find(kind[5:], q)
        else:
            tracks = await st.youtube.search(q, kind=kind)
    except (SourceError, SoundCloudError, PluginError) as e:
        raise HTTPException(502, str(e))
    return {"tracks": _with_likes(request, tracks)}


@router.get("/radio/{track_id}")
async def radio(track_id: str, request: Request, title: str = "", artist: str = ""):
    try:
        ear = _state(request).ear
        seed = Track(id=track_id, source="youtube", title=title, artists=[artist] if artist else [])
        tracks = await _state(request).youtube.radio(track_id, limit=60 if ear.tuned() else 25)
        if title:  # so Why this song? can say where they came from
            _state(request).mixes.note(seed, tracks)
    except SourceError as e:
        raise HTTPException(502, str(e))
    tracks = _state(request).db.radio_filter(tracks)
    return {"tracks": _with_likes(request, ear.tune(tracks, 30, [seed]) if ear.tuned() else tracks)}


# ---- songs and artists you don't want in radio -------------------------------------
class HideBody(BaseModel):
    kind: str = Field(pattern=r"^(song|artist)$")
    key: str = Field(min_length=1, max_length=300)    # the song's id, or the artist's name
    label: str = Field(default="", max_length=300)    # what to show in Settings


@router.get("/radio-hidden")
async def radio_hidden(request: Request):
    return {"hidden": _state(request).db.radio_hidden()}


@router.put("/radio-hidden")
async def hide_from_radio(body: HideBody, request: Request):
    st = _state(request)
    st.db.hide_from_radio(body.kind, body.key, body.label or body.key)
    return {"ok": True, "undo": st.undo.add(lambda: st.db.unhide_from_radio(body.kind, body.key))}


@router.delete("/radio-hidden")
async def unhide_from_radio(body: HideBody, request: Request):
    return {"ok": _state(request).db.unhide_from_radio(body.kind, body.key)}


# ---- library -----------------------------------------------------------------
@router.get("/library")
async def library(request: Request, q: str = "", limit: int = Query(500, le=5000), offset: int = 0):
    db = _state(request).db
    return {"tracks": _with_likes(request, db.local_tracks(q, limit, offset)), "total": db.local_count()}


@router.get("/library/search")
async def library_search(request: Request, q: str = Query(min_length=1, max_length=200),
                         limit: int = Query(20, ge=1, le=100)):
    """Songs you already have (liked, your files, downloads, playlists) that match: shown
    above the YouTube Music results, and it works with no internet."""
    hits = await asyncio.to_thread(_state(request).db.search_library, q, limit)
    tracks = _with_likes(request, [h["track"] for h in hits])
    for t, h in zip(tracks, hits):
        t["where"] = h["where"]
    return {"tracks": tracks}


@router.post("/library/rescan")
async def rescan(request: Request):
    st = _state(request)
    report = await asyncio.to_thread(local.scan, st.db, local.folders(st.settings))
    return report


@router.get("/likes")
async def likes(request: Request):
    db = _state(request).db
    tracks, dates = _with_likes(request, db.likes()), db.liked_dates()
    for t in tracks:
        t["added_at"] = dates.get(t["id"])
    return {"tracks": tracks}


@router.put("/likes")
async def like(track: Track, request: Request):
    _state(request).db.like(track)
    _state(request).player._changed()
    _state(request).friends.circles.heard(track, liked=True)
    return {"ok": True}


@router.delete("/likes/{track_id}")
async def unlike(track_id: str, request: Request):
    same_song = None
    try:  # the song itself, when sent: unlike every copy of it, not just this one
        body = await request.json()
        same_song = Track.model_validate(body) if body else None
    except Exception:
        same_song = None
    st = _state(request)
    removed = st.db.unlike(track_id, same_song=same_song)
    st.player._changed()  # the hearts on every device update

    def put_back():
        st.db.restore_likes(removed)
        st.player._changed()
    return {"ok": True, "undo": st.undo.add(put_back) if removed else None}


# ---- undo ----------------------------------------------------------------------
@router.post("/undo/{token}")
async def undo(token: str, request: Request):
    """The Undo button on a "Removed from ..." message."""
    try:
        _state(request).undo.run(token)
    except KeyError as e:
        raise HTTPException(410, str(e).strip("'\""))
    except (IndexError, ValueError) as e:
        raise HTTPException(409, str(e).strip("'\""))
    return {"ok": True}


@router.get("/recent")
async def recent(request: Request, limit: int = Query(50, le=500)):
    return {"tracks": _with_likes(request, _state(request).db.recent(limit))}


def _with_likes(request: Request, tracks: list[Track]) -> list[dict]:
    db, blocked = _state(request).db, _state(request).player.blocked
    saved, marks, sounds = db.downloaded_ids(), _state(request).songs.all(), _state(request).ear.all()
    out = [{**t.model_dump(), "liked": db.is_liked(t), "downloaded": t.id in saved, **marks.get(t.id, {})} for t in tracks]
    for d in out:
        if heard := sounds.get(d["id"]):
            d["sound"] = heard
        if why := blocked(d):
            d["blocked"] = why
    return out


# ---- player ------------------------------------------------------------------
class PlayedFrom(BaseModel):
    """The page a list was played from, so Recents can say "2 songs played, Playlist"."""
    href: str = Field(pattern=r"^#/", max_length=400)
    title: str = Field(min_length=1, max_length=300)
    kind: str = Field("", max_length=40)


class NamedSong(BaseModel):
    """A song that's only a name so far (from another app's history), and its place in the list."""
    title: str = Field(min_length=1, max_length=500)
    artist: str = Field("", max_length=300)
    at: int = Field(ge=0)


class PlayBody(BaseModel):
    tracks: list[Track] = Field(min_length=1, max_length=20000)
    start: int | None = 0  # None: from the top (a random song when shuffle is on)
    shuffle: bool | None = None  # True/False also turns shuffle on/off (Shuffle play)
    source: PlayedFrom | None = None
    at: float | None = Field(None, ge=0)  # start the first one at this spot
    later: list[NamedSong] = Field([], max_length=1000)  # the rest of the list: looked up while the first songs play


class TracksBody(BaseModel):
    tracks: list[Track] = Field(min_length=1, max_length=20000)


class IndexBody(BaseModel):
    index: int


class MoveBody(BaseModel):
    src: int
    dst: int


class ValueBody(BaseModel):
    value: float


class RepeatBody(BaseModel):
    mode: str


class ShuffleBody(BaseModel):
    on: bool
    smart: bool = False  # with on: mix in similar songs


class OnBody(BaseModel):
    on: bool


class SleepBody(BaseModel):
    minutes: float | None = None  # stop after this long
    end_of_song: bool = False     # or when the song that's playing ends


class CrossfadeBody(BaseModel):
    seconds: float  # 0 = off (gapless), up to 12


class NormalizeBody(BaseModel):
    level: str  # off, quiet, normal or loud


class SaveQueueBody(BaseModel):
    name: str = Field(default="", max_length=200)
    upcoming: bool = False  # True: only the song playing and what comes after it


class ReportBody(BaseModel):
    position: float
    playing: bool
    version: int | None = None  # the newest state the speaker knew when it said this


Client = Header(default=None, alias="X-Pulsar-Client")


def _run(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except (IndexError, ValueError, KeyError) as e:
        raise HTTPException(400, str(e).strip("'\""))


@router.get("/player")
async def player_state(request: Request):
    return _state(request).player.snapshot()


async def _look_up(st, mark: object, body: PlayBody) -> None:
    """Finds the songs that were only names, and puts each in its place in the queue: first the ones after the
    song that plays, then the ones before it. Stops when something else plays."""
    p, places = st.player, {s.at: s for s in body.later}
    free = (i for i in itertools.count() if i not in places)
    ids: dict[int, str] = {next(free): t.id for t in body.tracks}
    here = next((i for i, tid in ids.items() if p.current and tid == p.current.id), 0)
    silent = 0
    for at in sorted(places, key=lambda i: (i < here, i)):
        try:
            t = await st.past.find(st.youtube, places[at].title, places[at].artist)
            silent = 0
        except Exception:
            t, silent = None, silent + 1
        if p.coming is not mark:
            return
        if silent == 5:
            break  # YouTube Music doesn't answer: the songs that are there play on
        if t:
            p.arrive([t], after=[ids[i] for i in sorted(ids) if i < at])
            ids[at] = t.id
    p.all_arrived()


@router.post("/player/play")
async def play(body: PlayBody, request: Request, client: str | None = Client):
    st = _state(request)
    before = st.player.replace_snapshot(body.tracks)  # so a Play that wiped your queue can be undone
    mark = object() if body.later else None
    _run(st.player.play, body.tracks, body.start, requester=client, shuffle=body.shuffle,
         source=body.source.model_dump() if body.source else None, at=body.at, coming=mark)
    if mark:
        in_background(_look_up(st, mark, body))
    return {**_ack(request), "undo": st.undo.add(lambda: st.player.unreplace(before)) if before else None}


@router.post("/player/next-up")
async def play_next(body: TracksBody, request: Request, client: str | None = Client):
    _run(_state(request).player.play_next, body.tracks, requester=client)
    return _ack(request)


@router.post("/player/add")
async def add(body: TracksBody, request: Request, client: str | None = Client):
    _run(_state(request).player.add, body.tracks, requester=client)
    return _ack(request)


@router.post("/player/jump")
async def jump(body: IndexBody, request: Request, client: str | None = Client):
    _run(_state(request).player.jump, body.index, requester=client)
    return _ack(request)


@router.post("/player/remove")
async def remove(body: IndexBody, request: Request):
    p = _state(request).player
    try:
        gone = p.remove(body.index)
    except IndexError as e:
        raise HTTPException(400, str(e).strip("'\""))
    return {**_ack(request), "undo": _state(request).undo.add(lambda: p.put_back(gone))}


@router.post("/player/move")
async def move(body: MoveBody, request: Request):
    _run(_state(request).player.move, body.src, body.dst)
    return _ack(request)


@router.post("/player/clear")
async def clear(request: Request):
    p = _state(request).player
    before = p.clear()
    return {**_ack(request), "undo": _state(request).undo.add(lambda: p.unclear(before))}


@router.post("/player/save-queue")
async def save_queue(request: Request, body: SaveQueueBody | None = None):
    """Save the queue, in the order it plays, as a new playlist in Your Library."""
    body = body or SaveQueueBody()
    p = _state(request).player
    tracks = list(p.queue)
    if body.upcoming and p.index > 0:
        tracks = tracks[p.index:]
    seen: set[str] = set()  # the same song twice in a queue is usually an accident
    tracks = [t for t in tracks if not (t.id in seen or seen.add(t.id))]
    if not tracks:
        raise HTTPException(400, "The queue is empty")
    name = body.name.strip() or time.strftime("Queue, %b %d").replace(" 0", " ")
    pid = _state(request).db.create_playlist(name, tracks=tracks)
    return {"id": pid, "name": name, "count": len(tracks)}


@router.post("/player/shuffle")
async def shuffle(request: Request, body: ShuffleBody | None = None):
    """With {"on": true/false}: the shuffle switch. With no body: shuffle what's next once
    (older remotes and scripts)."""
    p = _state(request).player
    if body is None:
        p.shuffle_upcoming()
    elif body.on and body.smart:
        p.set_smart_shuffle(True)
    else:
        if p.smart:
            p.set_smart_shuffle(False)
        p.set_shuffle(body.on)
    return {**_ack(request), "shuffle": p.shuffle, "smart_shuffle": p.smart and p.shuffle}


@router.post("/player/autoplay")
async def autoplay(body: OnBody, request: Request):
    """Settings > Playback > Autoplay: keep going with similar songs when the queue ends."""
    p = _state(request).player
    p.set_autoplay(body.on)
    return {**_ack(request), "autoplay": p.autoplay}


@router.post("/player/sleep")
async def sleep(body: SleepBody, request: Request):
    """Sleep timer: {"minutes": 30}, {"end_of_song": true}, or {} to turn it off."""
    p = _state(request).player
    _run(p.set_sleep, body.minutes, body.end_of_song)
    return {**_ack(request), "sleep": p.sleep_state()}


@router.post("/player/private")
async def private(body: OnBody, request: Request):
    """Private session: what plays isn't written to your history until it's off (or Pulsar restarts)."""
    p = _state(request).player
    p.set_private(body.on)
    if body.on:
        _state(request).friends.quiet()
    return {**_ack(request), "private": p.private}


class SpeedBody(BaseModel):
    speed: float
    long: bool | None = None  # the speed for long tracks, or for songs; left out: whichever plays now


@router.post("/player/speed")
async def speed(body: SpeedBody, request: Request):
    """0.5 to 2, with the pitch kept. Long tracks (podcasts, mixes) keep their own speed."""
    p = _state(request).player
    _run(p.set_speed, body.speed, body.long)
    return {**_ack(request), "speed": p.speed}


class LoopBody(BaseModel):
    start: float | None = None
    end: float | None = None


@router.post("/player/loop")
async def loop(body: LoopBody, request: Request):
    """Play one section over and over: {"start": 30, "end": 45}. {} stops looping."""
    p = _state(request).player
    _run(p.set_loop, body.start, body.end)
    return {**_ack(request), "loop": p.loop}


@router.post("/player/skip-silence")
async def skip_silence(body: OnBody, request: Request):
    """Settings > Playback > Skip silence at the start and end of songs."""
    p = _state(request).player
    p.set_skip_silence(body.on)
    if body.on and p.current:
        _state(request).loudness.request(p.current.id, wave=True)
    return {**_ack(request), "skip_silence": p.skip_silence}


@router.post("/player/normalize")
async def normalize(body: NormalizeBody, request: Request):
    """Settings > Playback > Even out volume. One setting for every device."""
    p = _state(request).player
    _run(p.set_normalize, body.level)
    return {**_ack(request), "normalize": p.normalize}


@router.get("/loudness/{track_id}")
async def loudness(track_id: str, request: Request):
    """How loud a song is, so the speaker can even it out with the others. While it's
    still being measured the answer is {"pending": true}: ask again in a few seconds."""
    if not track_id.startswith(("yt:", "sc:", "local:")):
        raise HTTPException(400, "Unknown track source")
    return _state(request).loudness.lookup(track_id)


@router.get("/waveform/{track_id}")
async def waveform(track_id: str, request: Request):
    """The song's shape, 300 numbers from 0 to 100. {"pending": true}: ask again in a few seconds."""
    if not track_id.startswith(("yt:", "sc:", "local:")):
        raise HTTPException(400, "Unknown track source")
    return _state(request).loudness.waveform(track_id)


class WaveformsBody(BaseModel):
    ids: list[str] = Field(max_length=200)


@router.post("/waveforms")
def waveforms(body: WaveformsBody, request: Request):
    """The ones already known, for a page of songs. Never fetches anything."""
    return {"peaks": _state(request).db.waveforms(body.ids)}


# ---- alarm clock -----------------------------------------------------------------------
class AlarmBody(BaseModel):
    on: bool | None = None
    time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    days: list[int] | None = Field(default=None, max_length=7)
    source: str | None = Field(default=None, max_length=200)  # "liked" or "playlist:<id>"
    volume: float | None = Field(default=None, ge=0.05, le=1)
    rise_minutes: float | None = Field(default=None, ge=0, le=30)
    by_day: dict[str, str] | None = Field(default=None, max_length=7)  # {"0": "playlist:<id>"}: Monday's own music
    snooze_minutes: int | None = Field(default=None, ge=1, le=60)
    light: bool | None = None  # the lights come up before it
    show: bool | None = None  # the weather, your day and new releases between the first songs


@router.get("/alarm")
async def alarm(request: Request):
    return _state(request).alarm.status()


@router.put("/alarm")
async def set_alarm(body: AlarmBody, request: Request):
    st = _state(request)
    changes = body.model_dump(exclude_none=True)
    for src in (changes.get("source"), *(changes.get("by_day") or {}).values()):
        if src and src != "liked" and not (src.startswith("playlist:") and st.db.playlist(src.split(":", 1)[1])):
            raise HTTPException(400, "Pick Liked Songs or one of your playlists")
    return st.alarm.save(changes)


@router.post("/alarm/snooze")
async def snooze_alarm(request: Request):
    """Quiet for a few minutes, then again."""
    a = _state(request).alarm
    if not a.snooze():
        raise HTTPException(409, "The alarm isn't going off")
    return a.status()


@router.post("/alarm/up")
async def alarm_up(request: Request):
    """I'm up: the alarm is done for today and the music keeps playing."""
    a = _state(request).alarm
    a.done()
    return a.status()


@router.post("/alarm/try")
async def try_alarm(request: Request):
    """Settings > Alarm > Try it now: what the morning will sound like."""
    if not await _state(request).alarm.fire(test=True):
        raise HTTPException(409, "Nothing to play yet. Like some songs or pick a playlist with songs in it.")
    return {"ok": True}


@router.post("/player/crossfade")
async def crossfade(body: CrossfadeBody, request: Request):
    """How many seconds songs fade into each other: {"seconds": 6}, or {"seconds": 0} for off."""
    p = _state(request).player
    _run(p.set_crossfade, body.seconds)
    return {**_ack(request), "crossfade": p.crossfade}


@router.post("/player/seek")
async def seek(body: ValueBody, request: Request):
    _state(request).player.seek(body.value)
    return _ack(request)


@router.post("/player/volume")
async def volume(body: ValueBody, request: Request):
    _state(request).player.set_volume(body.value, remember=True)
    return _ack(request)


@router.post("/player/repeat")
async def repeat(body: RepeatBody, request: Request):
    _run(_state(request).player.set_repeat, body.mode)
    return _ack(request)


class OutputBody(BaseModel):
    client: str | None = None  # which device should play; defaults to the one asking


@router.post("/player/output")
async def output(request: Request, body: OutputBody | None = None, client: str | None = Client):
    target = (body.client if body else None) or client
    if not target:
        raise HTTPException(400, "Say which device should play (client id)")
    _run(_state(request).player.set_output, target)
    return _ack(request)


@router.post("/player/report")
async def report(body: ReportBody, request: Request, client: str | None = Client):
    if client:
        _state(request).player.report(client, body.position, body.playing, body.version)
    return {"ok": True}


@router.post("/player/ended")
async def ended(request: Request, client: str | None = Client):
    if client:
        _state(request).player.ended(client)
    return {"ok": True}


# Must stay below every other /player/<name> route, since it matches any name.
@router.get("/visual/{track_id}")
async def visual(track_id: str, request: Request):
    """A music video to play (muted) behind the song in Now playing."""
    yt = _state(request).youtube
    if not _state(request).people.limits()["videos"]:
        return {"video": None}
    vid = await yt.video_for(track_id) if hasattr(yt, "video_for") else None
    return {"video": vid}


@router.post("/player/warm")
async def warm(track: Track, request: Request):
    """A hint that this song may be played next (the pointer is resting on it)."""
    _state(request).warm_hint(track)
    return {"ok": True}


@router.post("/player/{action}")
async def transport(action: str, request: Request, client: str | None = Client):
    p = _state(request).player
    actions = {
        "toggle": lambda: p.toggle(client),
        "pause": p.pause,
        "resume": lambda: p.resume(client),
        "next": lambda: p.next(client),
        "previous": p.previous,
    }
    if action not in actions:
        raise HTTPException(404, f"Unknown action: {action}")
    actions[action]()
    return _ack(request)


def _ack(request: Request) -> dict:
    p = _state(request).player
    return {"ok": True, "has_output": p.output is not None, "version": p.version}


# ---- the Stella-friendly endpoints --------------------------------------------
class QueryBody(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    mode: str = "now"  # now | next | queue
    radio: bool = False  # keep going with similar songs afterwards


@router.post("/play-query")
async def play_query(body: QueryBody, request: Request, client: str | None = Client):
    """One call from a voice assistant: 'play <anything>'."""
    st = _state(request)
    try:
        hits = await st.youtube.search(body.query, limit=5)
    except SourceError as e:
        raise HTTPException(502, str(e))
    if not hits:
        raise HTTPException(404, f"Couldn't find anything for '{body.query}'")
    top = hits[0]
    tracks = [top]
    if body.radio:
        try:
            tracks += st.db.radio_filter(await st.youtube.radio(top.id))
        except SourceError:
            pass
    p = st.player
    if body.mode == "next":
        p.play_next(tracks, requester=client)
    elif body.mode == "queue":
        p.add(tracks, requester=client)
    else:
        p.play(tracks, requester=client)
    return {
        "ok": True,
        "track": top.model_dump(),
        "queued": len(tracks),
        "has_output": p.output is not None,
        "say": _say(top, body.mode, p.output is not None),
    }


@router.get("/now-playing")
async def now_playing(request: Request):
    p = _state(request).player
    t = p.current
    if not t:
        return {"playing": False, "say": "Nothing's playing right now."}
    verb = "Playing" if p.playing else "Paused on"
    return {"playing": p.playing, "track": t.model_dump(), "say": f"{verb} {t.title} by {t.artist_line}."}


def _say(t: Track, mode: str, has_output: bool) -> str:
    if not has_output:
        return f"Queued {t.title}, but no Pulsar tab is open to play it."
    return {
        "next": f"{t.title} by {t.artist_line} is up next.",
        "queue": f"Added {t.title} by {t.artist_line} to the queue.",
    }.get(mode, f"Playing {t.title} by {t.artist_line}.")


# ---- live events (Server-Sent Events) -----------------------------------------
@router.get("/events")
async def events(request: Request, client: str = "", name: str = Query("Browser", max_length=60), watch: bool = False):
    player = _state(request).player
    client = client[:64] or uuid.uuid4().hex
    c = player.watch(client) if watch else player.connect(client, name, _is_local(request))

    async def gen():
        try:
            yield _sse({"type": "hello", "client": c.id, "state": player.snapshot()})
            while True:
                try:
                    msg = await asyncio.wait_for(c.queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        break
                    yield ": ping\n\n"
                    continue
                if msg.get("type") == "replaced":
                    break
                yield _sse(msg)
        finally:
            player.disconnect(c)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


def _sse(msg: dict) -> str:
    return f"data: {json.dumps(msg, separators=(',', ':'))}\n\n"
