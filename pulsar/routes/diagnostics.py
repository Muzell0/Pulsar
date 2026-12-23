"""Troubleshooting endpoints (Settings > Troubleshooting)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from .. import diagnostics
from .settings import _is_local

router = APIRouter(prefix="/api/diagnostics")


@router.post("/youtube")
async def youtube(request: Request):
    return await diagnostics.youtube_check(request.app.state)


@router.post("/update-helpers")
async def update_helpers(request: Request):
    if not _is_local(request):
        raise HTTPException(403, "Do this on the computer running Pulsar.")
    try:
        result = await asyncio.to_thread(diagnostics.update_helpers, request.app.state.settings.data_dir)
    except Exception as e:
        raise HTTPException(500, str(e))
    restart = request.app.state.updater.restart
    result["will_restart"] = bool(result["restart_needed"] and restart)
    if result["will_restart"]:
        asyncio.get_running_loop().call_later(1.0, restart)
    return result
