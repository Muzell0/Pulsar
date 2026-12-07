"""Update check and install. Installing is only allowed from this computer."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from .. import __version__
from ..updater import UpdateError
from .settings import _is_local

router = APIRouter(prefix="/api/update")


@router.get("")
def status(request: Request):
    return {**request.app.state.updater.status.public(), "version": __version__}


@router.get("/history")
async def history(request: Request):
    """What each update changed, newest first (read from the app's own git history)."""
    return {"version": __version__, "entries": await asyncio.to_thread(request.app.state.updater.history)}


@router.post("/check")
async def check(request: Request):
    if not _is_local(request):
        raise HTTPException(403, "Check for updates on the computer running Pulsar.")
    return {**(await request.app.state.updater.check()).public(), "version": __version__}


@router.post("/apply")
async def apply(request: Request):
    if not _is_local(request):
        raise HTTPException(403, "Install updates on the computer running Pulsar.")
    up = request.app.state.updater
    try:
        result = await up.apply()
    except UpdateError as e:
        raise HTTPException(409, str(e))
    if result["will_restart"]:
        asyncio.get_running_loop().call_later(1.0, up.restart)
    return result
