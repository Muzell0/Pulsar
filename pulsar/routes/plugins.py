"""Plugins (plugins.py): the list in Settings, their pages, and what their pages ask."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..plugins import FILES, PluginError
from .settings import _is_local

router = APIRouter()


def _here(request: Request):
    if not _is_local(request):
        raise HTTPException(403, "Change plugins on the computer running Pulsar.")
    return request.app.state.plugins


@router.get("/api/plugins")
def plugins(request: Request):
    p = request.app.state.plugins
    return {"plugins": p.list(), "here": _is_local(request), "folder": str(p.folder) if _is_local(request) else None}


@router.get("/api/shop")
async def shop(request: Request):
    return {"shop": await request.app.state.shop.shelf(), "here": _is_local(request)}


@router.post("/api/shop/{pid}")
async def shop_add(pid: str, request: Request):
    p = _here(request)
    try:
        return {"added": await request.app.state.shop.add(pid), "plugins": p.list()}
    except PluginError as e:
        raise HTTPException(502, str(e))


class OnIn(BaseModel):
    on: bool


@router.put("/api/plugins/{pid}")
def turn(pid: str, body: OnIn, request: Request):
    p = _here(request)
    try:
        p.turn(pid, body.on)
    except PluginError as e:
        raise HTTPException(404, str(e))
    return {"plugins": p.list()}


@router.delete("/api/plugins/{pid}")
def remove(pid: str, request: Request):
    p = _here(request)
    try:
        p.remove(pid)
    except PluginError as e:
        raise HTTPException(404, str(e))
    return {"plugins": p.list()}


@router.post("/api/plugins")
async def add(request: Request, name: str = "plugin.zip"):
    """The zip itself is the body."""
    p = _here(request)
    if int(request.headers.get("content-length") or 0) > 30_000_000 or len(raw := await request.body()) > 30_000_000:
        raise HTTPException(413, "That zip is too big for a plugin")
    try:
        return {"added": p.add(raw, name[:100]), "plugins": p.list()}
    except PluginError as e:
        raise HTTPException(400, str(e))


@router.post("/api/plugins/{pid}/ask/{name}")
async def ask(pid: str, name: str, body: dict, request: Request):
    try:
        return {"answer": await request.app.state.plugins.ask(pid, name, body)}
    except PluginError as e:
        raise HTTPException(502, str(e))


@router.get("/plugin/{pid}/{name:path}", include_in_schema=False)
def file(pid: str, name: str, request: Request):
    f = request.app.state.plugins.page_file(pid, name)
    if not f:
        raise HTTPException(404, "Not Found")
    return FileResponse(f, media_type=FILES[f.suffix], headers={"Cache-Control": "no-cache"})
