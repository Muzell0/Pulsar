"""Syncing with your other PC (see sync.py)."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..sync import BIGGEST, SyncError, merge, snapshot
from .settings import _is_local

router = APIRouter(prefix="/api/sync")


def _syncer(request: Request):
    return request.app.state.syncer


def _here_only(request: Request) -> None:
    if not _is_local(request):
        raise HTTPException(403, "Pairing can only be changed on the PC itself.")


# ---- the main PC's side: another PC fetches and sends libraries ----
@router.get("/snapshot")
async def get_snapshot(request: Request):
    st = request.app.state
    return await asyncio.to_thread(snapshot, st.people.owner_db, st.settings.data_dir)


@router.post("/merge")
async def post_merge(request: Request):
    st = request.app.state
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "That isn't a Pulsar library.")
    raw = bytearray()
    async for part in request.stream():
        raw += part
        if len(raw) > BIGGEST:
            raise HTTPException(413, "That library is too big to sync.")
    try:
        body = await asyncio.to_thread(json.loads, raw)
        changes = await asyncio.to_thread(merge, st.people.owner_db, st.settings.data_dir, body)
    except SyncError as e:
        raise HTTPException(400, str(e))
    except ValueError:
        raise HTTPException(400, "That isn't a Pulsar library.")
    if changes.any():
        st.player._broadcast({"type": "synced"})
    return {"changes": changes.__dict__}


# ---- this PC's side: pairing with the main PC ----
def _status(request: Request) -> dict:
    s = _syncer(request)
    p = s.peer
    here = _is_local(request)
    back = f"http://127.0.0.1:{request.app.state.settings.port}"
    return {
        "paired": p.paired, "url": p.url if here else None, "remote": p.remote, "running": s.running,
        "last_sync": p.last_sync, "last_error": p.last_error, "last_changes": p.last_changes,
        "open_url": p.open_url(back) if p.paired and here else None, "editable": here,
    }


@router.get("/peer")
def peer(request: Request):
    return _status(request)


class PairIn(BaseModel):
    link: str = Field(min_length=3, max_length=2000)
    code: str | None = Field(default=None, max_length=12)


@router.post("/peer")
async def pair(body: PairIn, request: Request):
    _here_only(request)
    try:
        await _syncer(request).pair(body.link, body.code)
        await _syncer(request).sync_now()
    except SyncError as e:
        if not _syncer(request).peer.paired:
            raise HTTPException(400, str(e))
    return _status(request)


@router.delete("/peer")
def unpair(request: Request):
    _here_only(request)
    _syncer(request).unpair()
    return _status(request)


@router.post("/now")
async def sync_now(request: Request):
    try:
        await _syncer(request).sync_now()
    except SyncError as e:
        raise HTTPException(400, str(e))
    return _status(request)


class RemoteIn(BaseModel):
    on: bool


@router.put("/remote")
def remote(body: RemoteIn, request: Request):
    _here_only(request)
    try:
        _syncer(request).set_remote(body.on)
    except SyncError as e:
        raise HTTPException(400, str(e))
    return _status(request)
