"""Builds the FastAPI app and wires the pieces together."""
from __future__ import annotations

import asyncio
import hmac
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import Settings, load_settings
from .db import Database
from .player import Player
from .routes import api, stream
from .sources import local
from .sources.youtube import YouTubeSource

log = logging.getLogger("pulsar")
WEB_DIR = Path(__file__).parent / "web"


def create_app(settings: Settings | None = None, youtube=None, scan_on_start: bool = True) -> FastAPI:
    settings = settings or load_settings()
    db = Database(settings.db_path)
    yt = youtube or YouTubeSource(settings.audio_quality)
    player = Player()
    player.on_track_start = db.add_history
    player.on_upcoming = lambda t: yt.prefetch(t.id)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.http = httpx.AsyncClient(
            follow_redirects=True, timeout=httpx.Timeout(20.0, read=60.0)
        )
        if scan_on_start:
            asyncio.get_running_loop().run_in_executor(None, local.scan, db, settings.music_dirs)
        yield
        await app.state.http.aclose()

    app = FastAPI(title="Pulsar", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.db = db
    app.state.youtube = yt
    app.state.player = player

    @app.middleware("http")
    async def require_token(request: Request, call_next):
        if settings.token and request.url.path.startswith("/api"):
            given = request.headers.get("x-pulsar-token") or request.query_params.get("token") or ""
            if not hmac.compare_digest(given, settings.token):
                return JSONResponse({"detail": "Missing or wrong token"}, status_code=401)
        return await call_next(request)

    @app.get("/api/info")
    def info():
        return {"name": "Pulsar", "version": __version__, "auth": bool(settings.token)}

    app.include_router(api.router)
    app.include_router(stream.router)
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app
