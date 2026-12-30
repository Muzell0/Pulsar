"""How songs sound: pitch, saving a slowed or sped up version, Smart crossfade and beat-matched playlists, two
queues, sorting by sound, the mood picker, Tune the radio, and headphone presets."""
from __future__ import annotations

import asyncio
import os
import re
import subprocess
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..headphones import HeadphoneError
from ..models import Track
from ..sources import local
from ..sources.tools import ffmpeg_path
from .library import _decorate, _st

router = APIRouter(prefix="/api")


def _say(fn, *args):
    try:
        return fn(*args)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---- the player ----
class PitchBody(BaseModel):
    semitones: float = 0
    follows: bool = False


@router.post("/player/pitch")
async def pitch(body: PitchBody, request: Request):
    """Higher or lower, in semitones. follows: like a record, so slower is lower."""
    p = _st(request).player
    _say(p.set_pitch, body.semitones, body.follows)
    return {"pitch": p.pitch, "follows": p.pitch_follows}


class OnBody(BaseModel):
    on: bool


@router.post("/player/smart-fade")
async def smart_fade(body: OnBody, request: Request):
    p = _st(request).player
    p.set_smart_fade(body.on)
    return {"on": p.smart_fade}


@router.post("/player/queues/swap")
async def swap_queues(request: Request, x_pulsar_client: str | None = Header(default=None)):
    p = _st(request).player
    _say(p.swap_queues, x_pulsar_client)
    return {"other": p.snapshot(with_queue=False)["other_queue"], "count": len(p.queue)}


@router.delete("/player/queues/other")
async def drop_other(request: Request):
    p, st = _st(request).player, _st(request)
    was = p.other
    p.drop_other()

    def back():
        if p.other:
            raise ValueError("Another queue was put aside since")
        p.other = was
        p._changed()
    return {"undo": st.undo.add(back)}


class PartyBody(BaseModel):
    href: str = Field(pattern=r"^#/(liked|playlist/[\w-]+|smart/[\w-]+)$")
    on: bool


@router.get("/party")
def party(request: Request):
    return {"lists": _st(request).ear.party()}


@router.put("/party")
async def set_party(body: PartyBody, request: Request):
    """Songs from this playlist get their beats lined up while they fade into each other."""
    st = _st(request)
    st.ear.set_party(body.href, body.on)
    st.player._changed()
    return {"lists": st.ear.party()}


# ---- listening through your songs ----
class ListenBody(BaseModel):
    ids: list[str] | None = Field(default=None, max_length=20000)  # nothing: everything you have


def _progress(st) -> dict:
    have = list(st.tidy.library())
    known = st.ear.all()
    return {"job": st.loudness.job, "songs": len(have), "heard": sum(1 for i in have if i in known), "can": bool(ffmpeg_path())}


@router.get("/sound/listen")
def listening(request: Request):
    return _progress(_st(request))


@router.post("/sound/listen")
async def listen(body: ListenBody, request: Request):
    st = _st(request)
    if not ffmpeg_path():
        raise HTTPException(409, "This needs ffmpeg, which isn't on this PC. Settings > Troubleshooting says how to get it.")
    ids = body.ids if body.ids is not None else list(st.tidy.library())
    return st.loudness.listen(ids)


@router.delete("/sound/listen")
async def stop_listening(request: Request):
    _st(request).loudness.stop_listening()
    return {"ok": True}


# ---- the mood picker ----
@router.get("/sound/map")
def places(request: Request):
    st = _st(request)
    dots = st.ear.places()
    return {**_progress(st), "dots": [{"id": p["track"]["id"], "x": p["x"], "y": p["y"], "cover": p["track"].get("cover"),
                                      "title": p["track"].get("title")} for p in dots[:4000]]}


@router.get("/sound/mood")
def mood(request: Request, x: float, y: float, count: int = 50):
    return {"tracks": _decorate(request, _st(request).ear.mood(x, y, max(1, min(200, count))))}


# ---- Tune the radio ----
class RadioBody(BaseModel):
    new: float = Field(default=0, ge=-1, le=1)
    deep: float = Field(default=0, ge=-1, le=1)
    loud: float = Field(default=0, ge=-1, le=1)


@router.get("/sound/radio")
def radio_knobs(request: Request):
    return _st(request).ear.radio()


@router.put("/sound/radio")
def set_radio_knobs(body: RadioBody, request: Request):
    return _st(request).ear.set_radio(body.model_dump())


# ---- headphones ----
@router.get("/headphones")
async def headphones(request: Request, q: str = ""):
    try:
        return {"found": await _st(request).headphones.search(q)}
    except HeadphoneError as e:
        raise HTTPException(502, str(e))


@router.get("/headphones/preset")
async def headphone_preset(request: Request, path: str):
    try:
        return await _st(request).headphones.profile(path)
    except HeadphoneError as e:
        raise HTTPException(502, str(e))


# ---- keeping a changed version ----
class VersionBody(BaseModel):
    track: Track
    speed: float = Field(default=1, ge=0.5, le=2)
    semitones: float = Field(default=0, ge=-12, le=12)
    follows: bool = False
    echo: bool = False  # a bit of a big room around it, for slowed + reverb
    name: str = Field(default="", max_length=60)


def version_filter(speed: float, semitones: float, follows: bool, echo: bool) -> str:
    """ffmpeg's words for it: play it back at another rate (which moves both), then put the speed right."""
    pitch = speed if follows else 2 ** (semitones / 12)
    steps = [f"aresample=44100,asetrate={round(44100 * pitch)},aresample=44100"]
    tempo = speed / pitch
    while tempo < 0.5:  # atempo does half to double at a time
        steps.append("atempo=0.5")
        tempo /= 0.5
    if abs(tempo - 1) > 0.001:
        steps.append(f"atempo={tempo:.5f}")
    if echo:
        steps.append("aecho=0.85:0.8:47|83|131|211:0.32|0.26|0.2|0.14")
    return ",".join(steps + ["alimiter=limit=0.95"])


@router.post("/sound/version")
async def save_version(body: VersionBody, request: Request):
    """Makes a new song in Pulsar's own folder: this one, slowed, sped up, or at another pitch."""
    st, t = _st(request), body.track
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        raise HTTPException(409, "This needs ffmpeg, which isn't on this PC. Settings > Troubleshooting says how to get it.")
    if body.speed == 1 and not body.semitones and not body.echo:
        raise HTTPException(400, "Change the speed or the pitch first")
    path, temp = await st.loudness.audio(t)
    if not path:
        raise HTTPException(409, "Pulsar can't get at that song's audio. Download it first, then try again.")
    what = body.name.strip() or ("slowed" if body.speed < 1 else "sped up" if body.speed > 1 else "another pitch")
    title = f"{t.title} ({what})"
    folder = Path(st.settings.data_dir) / "dropped"
    folder.mkdir(parents=True, exist_ok=True)
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', " ", f"{t.artist_line} - {title}").strip(" .")[:150] or "song"
    out = next(p for i in range(1, 1000) if not (p := folder / f"{clean}{f' {i}' if i > 1 else ''}.m4a").exists())
    part = out.with_suffix(".part")
    cmd = [ffmpeg, "-v", "error", "-y", "-i", path, "-vn", "-af", version_filter(body.speed, body.semitones, body.follows, body.echo),
           "-c:a", "aac", "-b:a", "192k", "-map_metadata", "-1", "-metadata", f"title={title}", "-metadata", f"artist={'; '.join(t.artists)}",
           "-metadata", f"album={t.album or ''}", "-f", "ipod", str(part)]
    try:
        r = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True, errors="replace", timeout=300,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode or not part.exists():
            raise HTTPException(500, f"ffmpeg couldn't make it: {(r.stderr or '').strip()[-200:]}")
        part.replace(out)
    except subprocess.TimeoutExpired:
        raise HTTPException(500, "That took more than five minutes, so Pulsar stopped")
    finally:
        part.unlink(missing_ok=True)
        if temp:
            os.remove(path)
    row = await asyncio.to_thread(local.read_tags, out, out.stat().st_mtime)
    st.db.upsert_local([row])
    return {"track": _decorate(request, [st.db.local_track(row["id"])])[0]}


# ---- a bit of a song to listen to closely (js/ears.js, js/blind.js) ----
class ClipBody(BaseModel):
    track: Track
    at: float = Field(default=30, ge=0, le=36000)
    long: float = Field(default=12, ge=3, le=40)
    kbps: list[int] = Field(default=[0], min_length=1, max_length=2)  # 0: as it is. Otherwise squeezed to that first


@router.post("/sound/clip")
async def clip(body: ClipBody, request: Request):
    """The same seconds of a song, as it is or squeezed to a smaller size and back, one after the other in one WAV:
    whatever you hear then comes from the squeezing and nothing else."""
    import tempfile
    st, ffmpeg = _st(request), ffmpeg_path()
    if not ffmpeg:
        raise HTTPException(409, "This needs ffmpeg, which isn't on this PC. Settings > Troubleshooting says how to get it.")
    if any(k and k not in (32, 48, 64, 96, 128) for k in body.kbps):
        raise HTTPException(400, "Pick one of the sizes")
    path, temp = await st.loudness.audio(body.track)
    if not path:
        raise HTTPException(409, "Pulsar can't get at that song's audio. Download it first, then try again.")
    at = max(0.0, min(body.at, (body.track.duration or 36000) - body.long))
    n = round(44100 * body.long)

    def run(*cmd) -> bytes:
        r = subprocess.run([ffmpeg, "-v", "error", *cmd], capture_output=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode:
            raise RuntimeError(r.stderr.decode(errors="replace").strip()[-200:])
        return r.stdout

    def make() -> bytes:
        cut, raw = ["-ss", f"{at:.2f}", "-t", f"{body.long:.2f}", "-i", path, "-vn", "-ac", "2", "-ar", "44100"], ["-f", "s16le", "-c:a", "pcm_s16le", "-"]
        out = b""
        with tempfile.TemporaryDirectory() as d:
            for k in body.kbps:
                if k:
                    small = os.path.join(d, f"{k}.webm")
                    run("-y", *cut, "-ar", "48000", "-c:a", "libopus", "-b:a", f"{k}k", small)
                    pcm = run("-i", small, "-ac", "2", "-ar", "44100", *raw)
                else:
                    pcm = run(*cut, *raw)
                out += pcm[:n * 4].ljust(n * 4, b"\0")
        import io
        import wave
        w = io.BytesIO()
        with wave.open(w, "wb") as f:
            f.setnchannels(2)
            f.setsampwidth(2)
            f.setframerate(44100)
            f.writeframes(out)
        return w.getvalue()
    try:
        return Response(await asyncio.to_thread(make), media_type="audio/wav", headers={"Cache-Control": "no-store"})
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as e:
        raise HTTPException(500, f"ffmpeg couldn't read that song: {str(e)[:200]}")
    finally:
        if temp:
            os.remove(path)
