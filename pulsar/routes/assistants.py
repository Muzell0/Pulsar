"""Claude (claude.py) and the DJ (dj.py)."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ..securelink import LinkError
from .settings import _is_local

router = APIRouter()


# ---- Claude ----
class ClaudeIn(BaseModel):
    on: bool | None = None
    outside: bool | None = None  # any Claude chat, over the internet
    new_address: bool = False


def _here(request: Request):
    if not _is_local(request):
        raise HTTPException(403, "Change this on the computer running Pulsar.")
    return request.app.state.claude


@router.get("/api/claude")
async def claude(request: Request):
    if not _is_local(request):
        return {"here": False, "on": request.app.state.claude.on}  # never the address: it's the key
    return {"here": True, **await asyncio.to_thread(request.app.state.claude.status)}


@router.put("/api/claude")
async def set_claude(body: ClaudeIn, request: Request):
    c, more = _here(request), {}
    if body.on is not None:
        await asyncio.to_thread(c.turn, body.on)
    if body.new_address:
        await asyncio.to_thread(c.new_key)
    if body.outside is not None and c.on:
        try:
            await asyncio.to_thread(c.open_outside if body.outside else c.close_outside)
        except LinkError as e:
            more = {"error": str(e), "fix": e.url}
    return {"here": True, **await asyncio.to_thread(c.status), **more}


@router.api_route("/claude/{key}", methods=["GET", "POST", "DELETE"], include_in_schema=False)
@router.api_route("/claude/{key}/", methods=["GET", "POST", "DELETE"], include_in_schema=False)
async def talk(key: str, request: Request):
    """Where Claude talks to Pulsar. No token: the address is the secret."""
    c = request.app.state.claude
    if not c.right(key):
        raise HTTPException(404, "Not Found")
    if request.method != "POST":
        return Response(status_code=405, headers={"Allow": "POST"})  # nothing is ever sent without being asked
    if int(request.headers.get("content-length") or 0) > 300_000 or len(raw := await request.body()) > 300_000:
        return Response(status_code=413)
    try:
        said = json.loads(raw)
    except ValueError:
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Not JSON"}}, status_code=400)
    if isinstance(said, list):
        answers = [a for m in said[:20] if (a := await c.answer(m))]
    else:
        answers = await c.answer(said)
    return JSONResponse(answers) if answers else Response(status_code=202)


# ---- the DJ ----
@router.get("/api/dj")
def dj(request: Request, id: str = ""):
    d = request.app.state.dj
    return {"on": d.on, "line": d.lines.get(id) if d.on else None}


@router.post("/api/dj/start")
async def dj_start(request: Request):
    try:
        await request.app.state.dj.start(request.headers.get("x-pulsar-client"))
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@router.post("/api/dj/another")
async def dj_another(request: Request):
    d = request.app.state.dj
    if not d.on:
        raise HTTPException(409, "The DJ isn't on")
    if not await d.another():
        raise HTTPException(409, "That's all the DJ has for now")
    return {"ok": True}
