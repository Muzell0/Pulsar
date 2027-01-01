"""Backups somewhere else, moving to a new PC, what takes up space, and going back a version."""
from __future__ import annotations

import asyncio
import json
import time

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import safe
from ..updater import UpdateError
from .pc import _only_here
from .settings import _is_local

router = APIRouter(prefix="/api")
MAX_FILE = 2_000_000_000


def _st(request: Request):
    return request.app.state


def _no(e: Exception):
    return HTTPException(400, str(e))


class CopyIn(BaseModel):
    folder: str = Field(min_length=1, max_length=400)
    password: str = Field(max_length=200)


@router.get("/copies")
def copies(request: Request):
    _only_here(request)
    return _st(request).copies.status()


@router.put("/copies")
async def copies_on(body: CopyIn, request: Request):
    _only_here(request)
    st = _st(request)
    try:
        await asyncio.to_thread(st.copies.turn_on, body.folder, body.password)
    except safe.SafeError as e:
        raise _no(e)
    await asyncio.to_thread(st.backups.try_make, "by hand")  # the first copy goes there now
    return st.copies.status()


@router.delete("/copies")
def copies_off(request: Request):
    _only_here(request)
    _st(request).copies.turn_off()
    return _st(request).copies.status()


@router.post("/copies/restore")
async def copies_restore(request: Request, password: str = Form(max_length=200), file: UploadFile = File()):
    """A locked copy back into this Pulsar, like any other backup."""
    _only_here(request)
    st, blob = _st(request), await file.read(MAX_FILE)
    try:
        plain = await asyncio.to_thread(safe.unlock, blob, password)
        before = await asyncio.to_thread(st.backups.restore_bytes, plain)
    except (safe.SafeError, ValueError) as e:
        raise _no(e)
    return {"ok": True, "profiles": before["profiles"]}


class PackIn(BaseModel):
    password: str = Field(max_length=200)
    looks: dict[str, str] = {}
    added: bool = False


@router.post("/move/pack")
async def move_pack(body: PackIn, request: Request):
    _only_here(request)
    st = _st(request)
    if sum(len(v) for v in body.looks.values()) > 3_000_000:
        body.looks = {}
    try:
        blob = await asyncio.to_thread(safe.pack, st.settings.data_dir, {pid: p.db for pid, p in st.people.all.items()}, st.settings.path, body.looks, body.password, body.added)
    except safe.SafeError as e:
        raise _no(e)
    return Response(blob, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="My Pulsar {time.strftime("%Y-%m-%d")}.pulsar"'})


@router.post("/move/unpack")
async def move_unpack(request: Request, password: str = Form(max_length=200), file: UploadFile = File()):
    _only_here(request)
    st, blob = _st(request), await file.read(MAX_FILE)
    try:
        got = await asyncio.to_thread(safe.unpack, blob, password, st.settings.data_dir)
    except safe.SafeError as e:
        raise _no(e)
    return {**got, "can_restart": bool(st.updater.restart)}


@router.get("/move/looks")
def move_looks(request: Request):
    """This window's look from the old PC, handed over once."""
    f = _st(request).settings.data_dir / "looks.json"
    if not f.is_file() or not _is_local(request):
        return {"looks": {}}
    looks = json.loads(f.read_text(encoding="utf-8"))
    f.unlink()
    return {"looks": looks}


@router.get("/space")
async def space(request: Request):
    st = _st(request)
    return {"parts": await asyncio.to_thread(safe.space, st.settings.data_dir, st.db, [p.db for p in st.people.all.values()], st.backups.all()),
            "most_added": safe.MOST_ADDED, "free": st.offline.status().get("free")}


@router.delete("/space/{key}")
async def space_clean(key: str, request: Request):
    _only_here(request)
    st = _st(request)
    try:
        await asyncio.to_thread(safe.clean, st.settings.data_dir, key, st)
    except safe.SafeError as e:
        raise _no(e)
    return await space(request)


# ---- versions ----
@router.post("/update/back")
async def go_back(request: Request):
    _only_here(request)
    up = _st(request).updater
    try:
        r = await asyncio.to_thread(up.go_back)
    except UpdateError as e:
        raise HTTPException(409, str(e))
    if r["will_restart"]:
        asyncio.get_running_loop().call_later(1.0, up.restart)
    return r


class EarlyIn(BaseModel):
    on: bool


@router.put("/update/early")
async def early(body: EarlyIn, request: Request):
    _only_here(request)
    up = _st(request).updater
    up.set_early(body.on)
    await up.check()
    return up.status.public()
