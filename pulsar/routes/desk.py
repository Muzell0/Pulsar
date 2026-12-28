"""Things around this PC: keyboard lights, music per game, "Hey Pulsar", safe for streaming, the browser button and
the Stream Deck."""
from __future__ import annotations

import base64
import hmac
import io
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from .. import deck, send
from ..keys import NoKeys
from ..models import Track
from ..sources.youtube import SourceError
from .library import _source_errors, _st
from .pc import _only_here
from .settings import _is_local

router = APIRouter(prefix="/api")


# ---- keyboard lights (keys.py) ----
class KeysIn(BaseModel):
    on: bool | None = None
    beat: bool | None = None
    bright: float | None = Field(default=None, ge=0.1, le=1)
    skip: list[str] | None = Field(default=None, max_length=64)


@router.get("/pc/keys")
def keys(request: Request):
    return {**_st(request).keys.status(), "editable": _is_local(request)}


@router.put("/pc/keys")
async def set_keys(body: KeysIn, request: Request):
    _only_here(request)
    try:
        return {**await _st(request).keys.set(body.model_dump(exclude_none=True)), "editable": True}
    except NoKeys as e:
        raise HTTPException(400, str(e))


# ---- music per game (gaming.py) ----
class GamesIn(BaseModel):
    games: list[dict] = Field(max_length=60)


@router.get("/pc/games")
def games(request: Request):
    return {**_st(request).games.status(), "editable": _is_local(request)}


@router.put("/pc/games")
async def set_games(body: GamesIn, request: Request):
    _only_here(request)
    return {**_st(request).games.set(body.games), "editable": True}


@router.get("/pc/programs")
def programs(request: Request):
    """What has a window open, to pick a game from."""
    _only_here(request)
    ask = _st(request).games.ask
    return {"programs": ask.windows() if ask.works else []}


# ---- "Hey Pulsar" (hey.py) ----
@router.get("/hey")
def hey(request: Request):
    return _st(request).hey.status()


@router.post("/hey/ready")
def hey_ready(request: Request):
    """Loads the listener, downloading it the first time (about 145 MB)."""
    _only_here(request)
    st = _st(request)
    if not st.hey.status()["installed"]:
        raise HTTPException(400, "Whisper isn't installed. Update Pulsar (or run install.bat again) to add it.")
    try:
        st.hey.get_ready()
    except Exception as e:
        raise HTTPException(502, f"The listener couldn't be downloaded: {str(e)[:120] or type(e).__name__}")
    return st.hey.status()


@router.post("/hey/heard")
async def hey_heard(request: Request):
    _only_here(request)
    if int(request.headers.get("content-length") or 0) > 500_000:
        raise HTTPException(413, "That's too long")
    try:
        return await _st(request).hey.heard(await request.body(), request.headers.get("x-pulsar-client"))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---- safe for streaming (onair.py) ----
class AirIn(BaseModel):
    on: bool


class MarkIn(BaseModel):
    tracks: list[Track] = Field(min_length=1, max_length=10000)
    safe: bool = True
    once: bool = False  # only this one time


@router.get("/onair")
def onair(request: Request):
    return _st(request).onair.status()


@router.put("/onair")
async def set_onair(body: AirIn, request: Request):
    return _st(request).onair.set(body.on)


@router.post("/onair/mark")
async def mark(body: MarkIn, request: Request):
    from ..db import song_key
    o = _st(request).onair
    if body.once:
        o.once |= {song_key(t) for t in body.tracks}
    else:
        o.mark(body.tracks, body.safe)
    return o.status()


@router.post("/onair/check")
def check(body: MarkIn, request: Request):
    o = _st(request).onair
    return {"safe": sum(o.is_safe(t) for t in body.tracks), "of": len(body.tracks)}


# ---- send to Pulsar (send.py) ----
class SendIn(BaseModel):
    url: str = Field(default="", max_length=2000)
    title: str = Field(default="", max_length=500)
    artist: str = Field(default="", max_length=200)
    do: str = Field(default="queue", pattern="^(play|next|queue|like)$")


@router.post("/send")
@_source_errors
async def send_it(body: SendIn, request: Request):
    """{"url" and or "title", "do": "queue"} -> {"ok", "text"}. Always answers 200 with something to show or read out."""
    try:
        return {"ok": True, "text": await send.send(_st(request), body.do, request.headers.get("x-pulsar-client"), url=body.url, title=body.title, artist=body.artist)}
    except (send.CantSend, ValueError, SourceError) as e:
        return {"ok": False, "text": str(e) or "That didn't work"}


@router.get("/addon.zip")
def addon(request: Request):
    _only_here(request)
    return Response(deck.browser_button(request.url.port or _st(request).settings.port), media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="send-to-pulsar.zip"'})


# ---- the Stream Deck (deck.py) ----
@router.get("/pulsar.streamDeckPlugin")
def plugin(request: Request):
    _only_here(request)
    st = _st(request)
    return Response(deck.stream_deck(st.settings.data_dir, request.url.port or st.settings.port), media_type="application/octet-stream", headers={"Content-Disposition": 'attachment; filename="Pulsar.streamDeckPlugin"'})


OPEN = {"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"}  # the plugin's page has no address of its own; the key is what lets it in
_small: tuple[str, str] = ("", "")


def _let_in(request: Request, key: str) -> None:
    if not _is_local(request) or not hmac.compare_digest(key.encode(), deck.key(_st(request).settings.data_dir).encode()):
        raise HTTPException(403, "Not for you")


@router.get("/deck/state")
def deck_state(request: Request, key: str = ""):
    _let_in(request, key)
    p = _st(request).player
    t = p.current
    return JSONResponse({"playing": p.playing, "volume": round(p.volume, 2), "song": {"id": t.id, "title": t.title, "artist": t.artist_line, "liked": t.id in _st(request).db.liked_ids()} if t else None}, headers=OPEN)


@router.get("/deck/lists")
def deck_lists(request: Request, key: str = ""):
    _let_in(request, key)
    return JSONResponse({"lists": [{"id": "liked", "name": "Liked Songs"}, *({"id": p["id"], "name": p["name"]} for p in _st(request).db.playlists())]}, headers=OPEN)


@router.get("/deck/cover")
async def deck_cover(request: Request, key: str = "", id: str = ""):
    """The cover for a key: small, as text a Stream Deck takes. id: a playlist, or empty for the song that's on."""
    global _small
    _let_in(request, key)
    st = _st(request)
    if id:
        lists = st.db.playlist(id) if id != "liked" else {"tracks": st.db.likes()[:1]}
        url = next((t.cover for t in (lists or {}).get("tracks", []) if t.cover), None)
    else:
        url = st.player.current.cover if st.player.current else None
    if not url:
        return JSONResponse({"image": None}, headers=OPEN)
    if _small[0] != url:
        raw, image = await st.watch._cover(url), ""
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            side = min(im.size)
            im = im.crop(((im.width - side) // 2, (im.height - side) // 2, (im.width + side) // 2, (im.height + side) // 2)).resize((144, 144))
            out = io.BytesIO()
            im.save(out, "JPEG", quality=85)
            image = "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()
        except Exception:
            pass
        _small = (url, image)
    return JSONResponse({"image": _small[1] or None}, headers=OPEN)


@router.post("/deck/do")
async def deck_do(request: Request, key: str = "", act: str = "", id: str = ""):
    _let_in(request, key)
    st = _st(request)
    p = st.player
    try:
        if act == "toggle":
            p.pause() if p.playing else p.resume(None)
        elif act == "next":
            p.next(None)
        elif act == "previous":
            p.previous()
        elif act in ("louder", "quieter"):
            p.set_volume(max(0.0, min(1.0, p.volume + (0.05 if act == "louder" else -0.05))))
        elif act == "like" and p.current:
            if p.current.id in st.db.liked_ids():
                st.db.unlike(p.current.id)
            else:
                st.db.like(p.current)
            p._changed()
            p._broadcast({"type": "synced"})
        elif act == "list":
            name, tracks = st.games._songs(id)
            if not tracks:
                raise ValueError("There's nothing in that playlist")
            p.play(tracks, None, None, True, {"href": "#/liked" if id == "liked" else f"#/playlist/{id}", "title": name, "kind": "Playlist"})
        elif act == "air":
            st.onair.set(not st.onair.status()["on"])
        else:
            raise ValueError("Nothing is playing")
    except ValueError as e:
        return JSONResponse({"ok": False, "text": str(e)}, headers=OPEN)
    return JSONResponse({"ok": True, "at": time.time()}, headers=OPEN)
