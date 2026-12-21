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
from .player import Player, crossfade_pref, load_prefs, normalize_pref, save_prefs
from .loudness import Loudness
from .releases import Releases
from .alarm import Alarm
from .undo import UndoBook
from .cache import Downloads
from .importers import Importer
from .sync import Syncer
from .lyrics import Lyrics
from .updater import Updater
from .spotify import Spotify
from .spotify_playback import SpotifyPlayback
from .whisper import WhisperMaker
from .routes import api, diagnostics as diagnostics_routes, library, lyrics as lyrics_routes, settings as settings_routes, spotify as spotify_routes, stream, sync as sync_routes, themes as themes_routes, update
from . import signin
from .sources import local, tools
from .sources.soundcloud import SoundCloudSource
from .sources.youtube import YouTubeSource

log = logging.getLogger("pulsar")
WEB_DIR = Path(__file__).parent / "web"


def create_app(settings: Settings | None = None, youtube=None, soundcloud=None, scan_on_start: bool = True) -> FastAPI:
    settings = settings or load_settings()
    db = Database(settings.db_path)
    if settings.youtube_cookies == "pulsar":
        tools.set_cookie_text(signin.load(settings.data_dir))
    else:
        tools.set_cookie_text(None)
        tools.set_cookies_browser(settings.youtube_cookies)
    yt = youtube or YouTubeSource(settings.audio_quality)
    sc = soundcloud or SoundCloudSource()
    downloads = Downloads(db, settings.data_dir / "downloads", settings.audio_quality)
    player = Player()
    loudness_box: list = []  # filled in below, once the app (and its web client) exists

    def track_started(t):
        db.add_history(t)
        if loudness_box:
            loudness_box[0].request(t.id)

    player.on_track_start = track_started
    prefs = load_prefs(settings.data_dir)
    player.shuffle = bool(prefs.get("shuffle", False))  # stays on between runs
    player.crossfade = crossfade_pref(prefs)
    player.normalize = normalize_pref(prefs)
    player.resume_lookup = db.resume_point          # long tracks pick up where you left off
    player.on_resume_point = db.save_resume_point
    player.on_prefs = lambda changes: save_prefs(settings.data_dir, changes)

    def warm_up(t):
        """Get the next song ready so skipping feels instant."""
        if loudness_box:
            loudness_box[0].request(t.id, first=False)
        if t.source == "youtube" and not downloads.path_for(t.id) and not getattr(yt, "download_mode", False):
            yt.prefetch(t.id)
        elif t.source == "soundcloud" or (t.source == "youtube" and getattr(yt, "download_mode", False)):
            async def fetch():
                try:
                    await downloads.ensure(t)
                except Exception:
                    pass
            asyncio.get_running_loop().create_task(fetch())

    player.on_upcoming = warm_up
    player.is_liked = db.is_liked

    def warm_hint(t):
        """The pointer is resting on a song: get it ready in case it gets clicked.
        Kept small so sweeping across a list doesn't start a pile of downloads."""
        if t.source not in ("youtube", "soundcloud") or downloads.path_for(t.id):
            return
        if t.source == "youtube" and not getattr(yt, "download_mode", False):
            yt.prefetch(t.id)  # just the stream link: cheap
        elif len(downloads._inflight) < 3:
            warm_up(t)
    from .routes.stream import recall_download_mode
    if recall_download_mode(settings.data_dir) and hasattr(yt, "download_mode"):
        yt.download_mode = True

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.http = httpx.AsyncClient(
            follow_redirects=True, timeout=httpx.Timeout(20.0, read=60.0)
        )
        background = []
        if scan_on_start:
            asyncio.get_running_loop().run_in_executor(None, local.scan, db, settings.music_dirs)
            background.append(asyncio.create_task(app.state.updater.background()))
            background.append(asyncio.create_task(app.state.spotify.background()))
            background.append(asyncio.create_task(app.state.releases.background()))
            background.append(asyncio.create_task(app.state.alarm.background()))
            background.append(asyncio.create_task(app.state.syncer.background()))
        yield
        for task in background:
            task.cancel()
        await app.state.http.aclose()

    app = FastAPI(title="Pulsar", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.warm_hint = warm_hint
    app.state.listening_on = "shared" if settings.shared else "local"
    app.state.db = db
    app.state.youtube = yt
    app.state.soundcloud = sc
    app.state.downloads = downloads
    app.state.importer = Importer(db, yt)
    app.state.updater = Updater()
    app.state.lyrics = Lyrics(db, lambda: app.state.http)
    app.state.whisper = WhisperMaker(db, downloads, settings)
    app.state.lyrics.whisper = app.state.whisper
    app.state.spotify = Spotify(db, settings, yt, lambda: app.state.http)
    app.state.spotify_playback = SpotifyPlayback(app.state.spotify, player, db, settings)
    app.state.player = player
    app.state.loudness = Loudness(db, downloads, yt, lambda: app.state.http, settings.data_dir)
    loudness_box.append(app.state.loudness)

    def new_releases(found):
        """Tell every open device (a message, and the dot on the bell)."""
        player._broadcast({"type": "releases", "unseen": db.unseen_releases(),
                           "found": [{"title": r["title"], "artist": r["artist"], "kind": r["kind"], "id": r["browse_id"]} for r in found]})
    app.state.releases = Releases(db, yt, on_new=new_releases)
    app.state.alarm = Alarm(settings.data_dir, player, db)
    app.state.undo = UndoBook()
    app.state.syncer = Syncer(db, settings.data_dir, on_change=lambda: player._broadcast({"type": "synced"}))

    @app.middleware("http")
    async def require_token(request: Request, call_next):
        from_this_pc = (request.client.host if request.client else "") in ("127.0.0.1", "::1")
        # /api/pair checks its own 6-digit code instead of the token.
        if settings.token and request.url.path.startswith("/api") and not from_this_pc and request.url.path != "/api/pair":
            given = request.headers.get("x-pulsar-token") or request.query_params.get("token") or ""
            if not hmac.compare_digest(given, settings.token):
                return JSONResponse({"detail": "Missing or wrong token"}, status_code=401)
        return await call_next(request)

    @app.get("/api/info")
    def info(request: Request):
        up = app.state.updater.status
        here = (request.client.host if request.client else "") in ("127.0.0.1", "::1")
        return {"name": "Pulsar", "version": __version__, "commit": up.commit, "auth": bool(settings.token),
                "tools": tools.status(), "update_available": up.behind > 0,
                "can_update": here and up.mode in ("git", "exe")}  # updates install only on this computer

    app.include_router(api.router)
    app.include_router(library.router)
    app.include_router(settings_routes.router)
    app.include_router(settings_routes.pair_router)
    app.include_router(update.router)
    app.include_router(themes_routes.router)
    app.include_router(sync_routes.router)
    app.include_router(lyrics_routes.router)
    app.include_router(spotify_routes.router)
    app.include_router(diagnostics_routes.router)
    app.include_router(stream.router)
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app
