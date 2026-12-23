"""Things around the house: TVs and speakers to play on, and lights that follow the music."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from ..lights import LightError
from ..speakers import SpeakerError
from .stream import stream

router = APIRouter()


class AddressIn(BaseModel):
    ip: str = Field(max_length=40)


class SpeakerIn(BaseModel):
    id: str = Field(max_length=200)


@router.get("/api/speakers")
def speakers(request: Request):
    return request.app.state.speakers.status()


@router.post("/api/speakers/look")
async def look(request: Request):
    return await request.app.state.speakers.look()


@router.post("/api/speakers/add")
async def add(body: AddressIn, request: Request):
    try:
        return await request.app.state.speakers.add(body.ip)
    except SpeakerError as e:
        raise HTTPException(400, str(e))


@router.post("/api/speakers/play")
async def play(body: SpeakerIn, request: Request):
    try:
        return await request.app.state.speakers.play_on(body.id)
    except SpeakerError as e:
        raise HTTPException(409, str(e))


@router.api_route("/api/speaker/{key}/{name}", methods=["GET", "HEAD"])
async def fetch(key: str, name: str, request: Request):
    """What a speaker plays. No token: the address itself is the secret, made for one song (speakers.py)."""
    st = request.app.state
    song = st.speakers.fetched(key)
    if not song:
        raise HTTPException(404, "Not playing anymore")
    if name == "cover.jpg":
        cover = song["cover"] or ""
        if not cover.startswith("/api/cover/"):
            raise HTTPException(404, "No cover")
        r = await st.http.get(f"http://127.0.0.1:{st.settings.port}{cover}", timeout=10)
        return Response(r.content, status_code=r.status_code, media_type=r.headers.get("content-type", "image/jpeg"))
    if song["path"]:
        return FileResponse(song["path"], media_type=song["mime"])
    return await stream(song["id"], request)


# ---- lights ----
class LightsIn(BaseModel):
    on: bool | None = None
    style: str | None = Field(default=None, pattern="^(calm|beat)$")
    bright: float | None = Field(default=None, ge=0.05, le=1)
    rooms: list[str] | None = Field(default=None, max_length=100)


@router.get("/api/lights")
async def lights(request: Request):
    li = request.app.state.lights
    if not li.rooms:
        await li.read_rooms()
    return li.status()


@router.put("/api/lights")
def set_lights(body: LightsIn, request: Request):
    return request.app.state.lights.set(body.model_dump(exclude_none=True))


@router.post("/api/lights/look")
async def look_lights(request: Request):
    return await request.app.state.lights.look()


@router.post("/api/lights/add")
async def add_light(body: AddressIn, request: Request):
    try:
        return await request.app.state.lights.add(body.ip)
    except LightError as e:
        raise HTTPException(409, str(e))


@router.post("/api/lights/forget")
async def forget_light(body: AddressIn, request: Request):
    return await request.app.state.lights.forget(body.ip)
