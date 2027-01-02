"""Builds the FastAPI app and wires the pieces together."""
from __future__ import annotations

import asyncio
import hmac
import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, checkpc, outgoing
from .config import Settings, load_settings
from .db import Database
from .player import Player, crossfade_pref, load_prefs, normalize_pref, rescale_volumes, save_prefs, speed_pref, volume_pref
from .loudness import Loudness
from .people import People, kept_from_kids
from .profiles import Profiles
from .pulse import Pulse
from .cache import Downloads
from .covers import Covers
from .calls import Calls
from .countdown import Countdown
from .day import Day
from .musicbrainz import MusicBrainz
from .backup import Backups
from .safe import Copies
from .sift import Capsules, Rest
from .facts import Facts
from .discord import Discord
from .focus import Focus
from .health import Health
from .books import Books
from .guests import Party
from .incoming import Incoming
from .lights import Lights
from .gaming import GameMusic
from .hey import Hey
from .cards import Cards
from .running import Run
from .keys import Keys
from .leftoff import LeftOff
from .onair import OnAir
from .helpers import Helpers
from .gigs import Gigs
from .guard import Guard
from .brain import Brain
from .claude import Claude
from .dj import DJ
from .plugins import Plugins
from .push import Push
from .securelink import FrontDoor, SecureLink
from .speakers import Speakers
from .spelling import Spelling
from .watch import Watch
from .words import Words
from .past import Past
from . import lore, pc, webfetch
from .places import Places
from .scrobble import Scrobbler
from .disc import Rip
from .scout import Coming
from .shape import Fixes, Sections
from .shell import Shell, policy
from .shop import Shop
from .setlists import Ready, Setlists
from .smart import Smart
from .ear import Ear
from .headphones import Headphones
from .songs import Songs
from .tidy import Tidy
from .sync import Syncer
from .lyrics import Lyrics
from .updater import Updater
from .spotify_playback import SpotifyPlayback
from .whisper import WhisperMaker
from .routes import api, day as day_routes, meaning as meaning_routes, around as around_routes, credits as credits_routes, debug as debug_routes, diagnostics as diagnostics_routes, discover, extras as extras_routes, guests as guests_routes, spoken as spoken_routes, keep as keep_routes, find, library, past as past_routes, lyrics as lyrics_routes, people as people_routes, phone as phone_routes, assistants as helper_routes, plugins as plugin_routes, platforms as platforms_routes, settings as settings_routes, pc as pc_routes, safe as safe_routes, sift as sift_routes, lore as lore_routes, shape as shape_routes, scout as scout_routes, quiz as quiz_routes, charts as charts_routes, gifts as gifts_routes, desk as desk_routes, out as out_routes, flow as flow_routes, songs as songs_routes, spotify as spotify_routes, stream, sync as sync_routes, themes as themes_routes, sound as sound_routes, tidy as tidy_routes, update
from . import signin, trace as tracing
from .sources import local, tools
from .sources.soundcloud import SoundCloudSource
from .sources.youtube import YouTubeSource

log = logging.getLogger("pulsar")
WEB_DIR = Path(__file__).parent / "web"


class WebFiles(StaticFiles):
    """The app's own pages. Browsers may keep them, but have to ask if they're still current
    (a quick "yes, unchanged" when they are). Without this, a window went on showing the old
    version's pages after an update."""

    def file_response(self, *args, **kwargs):
        res = super().file_response(*args, **kwargs)
        res.headers["Cache-Control"] = "no-cache"
        if str(args[0] if args else kwargs["full_path"]).endswith(".html"):
            res.headers["Content-Security-Policy"] = policy(Path(args[0] if args else kwargs["full_path"]).read_text("utf-8"))
        return res


async def _keep(name: str, work, trace, wait: float = 60) -> None:
    """One of the jobs that run as long as Pulsar does. When it breaks, that's written down and it starts again: after a
    minute, and after an hour if it breaks again."""
    while True:
        try:
            return await work()
        except Exception as e:
            trace.caught(f"{name} stopped", e)
            log.warning("%s stopped: %r", name, e)
        await asyncio.sleep(wait)
        wait = 60 * 60


async def _close(steps: dict, trace, most: float = 4) -> None:
    """Everything that has to be put back when Pulsar closes, side by side: a light that doesn't answer can't keep the
    wallpaper from coming back, or keep Pulsar open."""
    async def one(name, step):
        try:
            await asyncio.wait_for(step(), most)
        except Exception as e:
            trace.caught(f"Closing: {name}", e)
    await asyncio.gather(*(one(*s) for s in steps.items()))


def create_app(settings: Settings | None = None, youtube=None, soundcloud=None, scan_on_start: bool = True) -> FastAPI:
    settings = settings or load_settings()
    trace = tracing.Trace(settings.data_dir / "debug", __version__)
    trace.detail = bool(load_prefs(settings.data_dir).get("trace_detail"))
    tracing.tap(trace)
    outgoing.watch()
    pulse = Pulse(trace, tracing.memory_mb)
    trace.step("Pulsar's own code")
    db = Database(settings.db_path)
    trace.step("Your library")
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
        trace.note("player", "A song started", song=t.id, source=t.source, speaker=(player.snapshot(False)["output"] or {}).get("name"), private=player.private or None)
        if t.spoken:  # podcasts and audiobooks aren't music: not in your history, stats or what friends see
            return
        app.state.party.heard(t)
        app.state.run.heard(t)
        if not player.private:
            app.state.db.add_history(t, player.played_from(t))
            app.state.places.started()
            app.state.scrobble.started(t)
            app.state.plugins.song_started(t)
            app.state.friends.playing(t)
        if loudness_box:
            loudness_box[0].request(t.id)

    def counted(t):
        """It played long enough to be a play and not a skip: now it can reach a milestone."""
        if n := app.state.past.reached(t):
            player._broadcast({"type": "milestone", "plays": n, "title": t.title})

    player.on_track_start = track_started
    rescale_volumes(settings.data_dir)
    prefs = load_prefs(settings.data_dir)
    player.shuffle = bool(prefs.get("shuffle", False))  # stays on between runs
    player.crossfade = crossfade_pref(prefs)
    player.volume = volume_pref(prefs)
    player.normalize = normalize_pref(prefs)
    player.speed_long = speed_pref(prefs)
    player.smart_fade = bool(prefs.get("smart_fade", False))
    player.blend = lambda a, b: app.state.ear.blend(a, b)
    player.here = lambda t: t.source == "local" or bool(downloads.path_for(t.id))
    player.skip_silence = bool(prefs.get("skip_silence", False))
    player.marks = lambda tid: app.state.songs.marks(tid)
    player.silence = lambda tid: app.state.songs.silence(tid)
    player.autoplay = bool(prefs.get("autoplay", True))
    player.smart = bool(prefs.get("smart", False)) and player.shuffle
    player.resume_lookup = lambda tid: app.state.db.resume_point(tid)          # long tracks pick up where you left off
    player.on_resume_point = lambda tid, at: app.state.db.save_resume_point(tid, at)

    def spoken(t, at, done):
        if t.source == "podcast":
            if done:
                app.state.podcasts.set_heard(t.id)
        else:
            app.state.books.reached(t, at, done)
    player.on_spoken = spoken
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
    finding: set[asyncio.Task] = set()  # keeps the look-ups below alive until they finish

    def find_similar(use, tracks, count, seeds):
        async def go():
            try:
                use(await app.state.mixes.similar_to(tracks, count, seeds))
            except Exception as e:  # offline or YouTube said no: the queue just ends as it is
                log.info("No similar songs: %s", e)
        try:
            task = asyncio.get_running_loop().create_task(go())
        except RuntimeError:
            return  # no event loop (scripts)
        finding.add(task)
        task.add_done_callback(finding.discard)

    def autoplay(gen):
        # Similar to the last few songs, not repeating anything already in the queue.
        if app.state.dj.on:
            async def more():
                player.extend_auto(await app.state.dj.make(2), gen)
            task = asyncio.get_running_loop().create_task(more())
            finding.add(task)
            task.add_done_callback(finding.discard)
            return
        recent = player.queue[-3:]
        find_similar(lambda found: player.extend_auto(found[:20], gen), recent, 40, 2)

    def smart_shuffle(gen):
        coming = player.queue[player.index:]
        find_similar(lambda found: player.mix_in(found, gen), coming, min(25, max(1, len(coming) // 4)), 4)

    player.on_autoplay = autoplay
    player.on_smart = smart_shuffle
    player.is_liked = lambda t: app.state.db.is_liked(t)

    def health_changed():
        now = app.state.health.light()
        trace.note("health", now["title"], {"red": "error", "amber": "warn"}.get(now["light"], "info"), fix=now["text"])
        player._broadcast({"type": "health", "health": now})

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
        app.state.loop = asyncio.get_running_loop()
        app.state.http = webfetch.careful(httpx.AsyncClient(
            follow_redirects=True, timeout=httpx.Timeout(20.0, read=60.0), mounts={"all://127.0.0.1": None}  # never through a proxy
        ))
        trace.ask = lambda: app.state.loop.call_soon_threadsafe(player._broadcast, {"type": "steps"})
        app.state.plugins.start()
        trace.step("Plugins")
        background = [asyncio.create_task(app.state.left_off.start())]
        if scan_on_start:
            trace.step("Ready")
            trace.opened()
            outgoing.CALLS.keep(trace.folder)
            background.append(asyncio.create_task(trace.heartbeat()))
            asyncio.get_running_loop().run_in_executor(None, local.scan, db, local.folders(settings))
            app.state.people.start()
            jobs = [("Updates", lambda: app.state.updater.background(ahead=lambda: settings.auto_update))]
            jobs += [("Speed over time", pulse.background), ("What leaves this PC", outgoing.CALLS.background), ("The daily check-up", lambda: checkpc.background(app.state))]
            jobs += [(type(x).__name__, x.background) for x in (app.state.syncer, app.state.backups, app.state.helpers, app.state.scrobble, app.state.calls, app.state.watch, app.state.incoming, app.state.lights, app.state.keys, app.state.games, app.state.coming, app.state.day, app.state.ready, app.state.facts, app.state.completionist)]
            background += [asyncio.create_task(_keep(name, work, trace)) for name, work in jobs]
            if settings.shared:
                asyncio.get_running_loop().run_in_executor(None, app.state.secure.status)
            d = pc.load(settings.data_dir).get("discord") or {}
            app.state.discord.set(bool(d.get("on")), d.get("app_id", ""))
        yield
        for task in background:
            task.cancel()

        async def now():
            app.state.left_off.flush()
            app.state.people.stop()
            app.state.focus.stop(tell=False)
            app.state.countdown.cancel(tell=False)
            app.state.discord.set(False, "")
        await _close({"where you were": now}, trace)
        await _close({"speakers": app.state.speakers.close, "wallpaper": lambda: asyncio.to_thread(app.state.watch.put_back), "lights": app.state.lights.put_back, "keyboard": app.state.keys.stop}, trace)
        await app.state.http.aclose()
        trace.ask = None
        if scan_on_start:
            await asyncio.to_thread(outgoing.CALLS.save)
            await asyncio.to_thread(pulse.save)
            await asyncio.to_thread(trace.closed)

    app = FastAPI(title="Pulsar", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.trace, app.state.pulse = trace, pulse
    app.state.warm_hint = warm_hint
    app.state.listening_on = "shared" if settings.shared else "local"
    app.state.db = db
    app.state.songs = Songs(lambda: app.state.db)
    app.state.past = Past(lambda: app.state.db)
    app.state.musicbrainz = MusicBrainz(lambda: app.state.http)
    app.state.rest, app.state.capsules = Rest(app.state.past), Capsules(app.state.past)
    app.state.facts = Facts(app.state.past, app.state.musicbrainz)
    app.state.completionist = lore.Completionist(app.state)
    player.resting = lambda t: app.state.rest.has(t)
    app.state.calls = Calls(player._broadcast)
    app.state.watch = Watch(app.state)
    app.state.countdown = Countdown(player)
    app.state.party = Party(player, player._broadcast)
    app.state.calls.set(pc.load(settings.data_dir).get("calls"))
    app.state.scrobble = Scrobbler(player, app.state.past, lambda: app.state.http, on_play=counted)
    app.state.setlists = Setlists(app.state.past, lambda: app.state.http)
    app.state.places = Places(lambda: app.state.db, app.state.past)
    app.state.covers = Covers(settings.data_dir / "covers-small")
    app.state.gigs = Gigs(lambda: app.state.db, settings.data_dir / "gigs")
    app.state.spelling = Spelling(settings.data_dir)
    app.state.smart = Smart(lambda: app.state.db, app.state.past, app.state.songs)
    app.state.tidy = Tidy(lambda: app.state.db, yt, sc, lambda: app.state.http, app.state.past, changed=lambda what: player._broadcast(what))
    app.state.incoming = Incoming(settings.data_dir, lambda: app.state.db, on_new=lambda tracks, name: app.state.loop.call_soon_threadsafe(
        player._broadcast, {"type": "incoming", "count": len(tracks), "title": tracks[0].title, "artist": tracks[0].artist_line, "album": tracks[0].album}))
    app.state.speakers = Speakers(app.state)
    app.state.secure = SecureLink(lambda: settings.port)
    app.state.app = app
    app.state.brain = Brain(settings.data_dir, lambda: app.state.db)
    app.state.claude = Claude(app.state, app.state.secure)
    app.state.dj = DJ(app.state)
    app.state.plugins = Plugins(app.state, settings.data_dir)
    app.state.shop = Shop(app.state)
    downloads.plugins = lambda: app.state.plugins
    app.state.push = Push(settings.data_dir, lambda: app.state.http, lambda: getattr(app.state, "loop", None))
    app.state.lights = Lights(app.state)
    app.state.keys, app.state.games = Keys(app.state), GameMusic(app.state)
    app.state.hey = Hey(app.state)
    app.state.cards, app.state.run = Cards(app.state), Run(player)
    app.state.books = Books(lambda: app.state.db)
    downloads.podcasts = lambda: app.state.podcasts
    app.state.ear = Ear(player, lambda: app.state.db, app.state.past, app.state.tidy, lambda: getattr(yt, "views", {}))
    app.state.headphones = Headphones(settings.data_dir, lambda: app.state.http)
    app.state.youtube = yt
    app.state.soundcloud = sc
    app.state.downloads = downloads
    app.state.updater = Updater(keep=settings.data_dir / "versions")
    app.state.day, app.state.ready = Day(app.state), Ready(app.state)
    app.state.focus = Focus(player, lambda: app.state.db, yt)
    app.state.backups = Backups(settings.data_dir, lambda: {pid: p.db for pid, p in app.state.people.all.items()},
                                lambda: app.state.people.profiles.saved(), lambda saved, ids: app.state.people.adopt(saved, ids))
    app.state.copies = Copies(settings.data_dir)
    app.state.backups.on_made = app.state.copies.send
    app.state.backups.catch_up = lambda: app.state.copies.catch_up(app.state.backups.all(), app.state.backups.folder)
    app.state.health = Health(on_change=health_changed)
    app.state.health.backup = lambda: app.state.backups.error
    app.state.backups.on_trouble = lambda: app.state.loop.call_soon_threadsafe(app.state.health.on_change)
    app.state.helpers = Helpers(settings.data_dir, on_ready=lambda: player._broadcast({"type": "health", "health": app.state.health.light()}))
    app.state.health.waiting = lambda: app.state.helpers.waiting
    app.state.health.fallback = lambda: bool(getattr(yt, "download_mode", False))
    yt.health = app.state.health
    app.state.quit = None  # and this: closes Pulsar
    app.state.mode = "browser"  # desktop.py says "window", or "engine" when Mission Control started it
    app.state.desktop = None  # desktop.py fills this in: what the app's own window can do
    app.state.discord = Discord(lambda: {**player.snapshot(with_queue=False)})
    app.state.lyrics = Lyrics(db, lambda: app.state.http)
    app.state.words = Words(lambda: app.state.db, app.state.lyrics)
    app.state.whisper = WhisperMaker(db, downloads, settings)
    app.state.lyrics.whisper = app.state.whisper
    app.state.player = player
    app.state.rip = Rip()
    app.state.coming = Coming(app.state)
    app.state.fixes, app.state.sections = Fixes(app.state.past, player), Sections(app.state.past)
    app.state.people = People(app.state, Profiles(settings.data_dir), db, prefs, lambda changes: save_prefs(settings.data_dir, changes))
    app.state.left_off = LeftOff(player, app.state.people.profiles.folder(app.state.people.now.id), lambda: app.state.games._kept)
    app.state.onair = OnAir(app.state)
    player.blocked = lambda t: app.state.people.blocked(t) or app.state.onair.why(t)
    app.state.spotify_playback = SpotifyPlayback(app.state.spotify, player, app.state.db, settings)
    app.state.loudness = Loudness(db, downloads, yt, lambda: app.state.http, settings.data_dir)
    loudness_box.append(app.state.loudness)
    app.state.loudness.want_edges = lambda: player.skip_silence

    def heard(tid):
        app.state.ear.heard(tid)
        if tid in player.near() and (player.smart_fade or app.state.ear.party()):
            player._changed()  # how the next song comes in may be known now
    app.state.loudness.on_sound = heard
    app.state.loudness.on_edges = lambda tid: player.trims_changed() if player.skip_silence and tid in player.near() else None

    app.state.syncer = Syncer(db, settings.data_dir, on_change=lambda: player._broadcast({"type": "synced"}))

    @app.middleware("http")
    async def require_token(request: Request, call_next):
        from_this_pc = (request.client.host if request.client else "") in ("127.0.0.1", "::1")
        # /api/pair checks its own 6-digit code instead of the token.
        if settings.token and request.url.path.startswith("/api") and not from_this_pc and request.url.path != "/api/pair" and not request.url.path.startswith(("/api/guest/", "/api/speaker/")):  # guests.py checks its own code
            given = request.headers.get("x-pulsar-token") or request.query_params.get("token") or ""
            if not hmac.compare_digest(given, settings.token):
                return JSONResponse({"detail": "Missing or wrong token"}, status_code=401)
        if not settings.token and (request.client.host if request.client else "") == "0.0.0.0" and request.url.path.startswith("/api"):
            return JSONResponse({"detail": "Pulsar isn't open to other devices"}, status_code=403)  # the secure link is still on, sharing isn't
        if app.state.people.profiles.active["kid"] and kept_from_kids(request.method, request.url.path):
            return JSONResponse({"detail": "A kid profile can't change this. Switch to a parent's profile first."}, status_code=403)
        res = await call_next(request)
        # Your likes or playlists may have changed: the downloaded ones follow along.
        if request.method not in ("GET", "HEAD") and request.url.path.startswith(("/api/likes", "/api/playlists", "/api/undo")):
            app.state.offline.wake()
            app.state.friends._work.set()  # a shared playlist may have changed
        return res

    app.add_middleware(tracing.Watch, trace=trace)
    app.add_middleware(Guard, token=lambda: settings.token, allowed=settings.allowed_hosts, links=lambda: (app.state.secure.url,),
                       tell=lambda who: trace.note("guard", f"A website tried to talk to Pulsar: {who}, refused", "warn"))
    app.add_middleware(FrontDoor)  # last added, so it's the first one a visit meets

    @app.get("/tv")
    def tv():
        return RedirectResponse("tv.html")  # short enough to type with a remote

    @app.get("/api/ping")
    def ping():
        """For Mission Control: is Pulsar up, who started it, and would stopping it cut a song off."""
        return {"app": "pulsar", "version": __version__, "mode": app.state.mode, "busy": bool(player.playing), "notices": False}

    @app.post("/api/quit")
    def quit_for_hub(request: Request):
        """Mission Control can close the Pulsar it started, with the secret it gave it. Never one you opened yourself."""
        secret = os.environ.get("PULSAR_ENGINE_TOKEN", "")
        given = request.headers.get("x-pulsar-engine", "")
        if not settings_routes._is_local(request) or not secret or not hmac.compare_digest(given.encode(), secret.encode()):
            return JSONResponse({"detail": "Only Mission Control can do this"}, status_code=403)
        if app.state.mode != "engine" or not app.state.quit:
            return JSONResponse({"detail": "You opened this Pulsar yourself, so close it there"}, status_code=409)
        threading.Timer(.3, app.state.quit).start()
        return {"ok": True}

    @app.get("/api/info")
    def info(request: Request):
        up = app.state.updater.status
        here = (request.client.host if request.client else "") in ("127.0.0.1", "::1")
        return {"name": "Pulsar", "version": __version__, "commit": up.commit, "auth": bool(settings.token),
                "tools": tools.status(), "update_available": up.behind > 0,
                "used": not here or bool(app.state.db.recent(limit=1) or app.state.db.local_count()),  # the first-run tour
                "can_update": here and up.mode in ("git", "exe")}  # updates install only on this computer

    app.include_router(sift_routes.router)
    app.include_router(lore_routes.router)
    app.include_router(flow_routes.router)
    app.include_router(shape_routes.router)
    app.include_router(scout_routes.router)
    app.include_router(quiz_routes.router)
    app.include_router(charts_routes.router)
    app.include_router(gifts_routes.router)
    app.include_router(out_routes.router)
    app.include_router(day_routes.router)
    app.include_router(meaning_routes.router)
    app.include_router(sound_routes.router)  # first: api.py ends with a catch-all for /player/…
    app.include_router(api.router)
    app.include_router(library.router)
    app.include_router(songs_routes.router)
    app.include_router(past_routes.router)
    app.include_router(find.router)
    app.include_router(tidy_routes.router)
    app.include_router(credits_routes.router)
    app.include_router(pc_routes.router)
    app.include_router(keep_routes.router)
    app.include_router(extras_routes.router)
    app.include_router(guests_routes.router)
    app.include_router(spoken_routes.router)
    app.include_router(around_routes.router)
    app.include_router(phone_routes.router)
    app.include_router(helper_routes.router)
    app.include_router(plugin_routes.router)
    app.include_router(platforms_routes.router)
    app.include_router(discover.router)
    app.include_router(settings_routes.router)
    app.include_router(settings_routes.pair_router)
    app.include_router(update.router)
    app.include_router(safe_routes.router)
    app.include_router(themes_routes.router)
    app.include_router(desk_routes.router)
    app.include_router(themes_routes.looks_router)
    app.include_router(people_routes.router)
    app.include_router(sync_routes.router)
    app.include_router(lyrics_routes.router)
    app.include_router(spotify_routes.router)
    app.include_router(diagnostics_routes.router)
    app.include_router(debug_routes.router)
    app.include_router(stream.router)
    shell, web = Shell(WEB_DIR), WebFiles(directory=WEB_DIR)

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/index.html", methods=["GET", "HEAD"], include_in_schema=False)
    def front(request: Request):
        stamp, html = shell.page()
        headers = {"Cache-Control": "no-cache", "ETag": f'"{stamp}"', "Content-Security-Policy": policy(html)}
        if request.headers.get("if-none-match", "").removeprefix("W/") == headers["ETag"]:
            return Response(status_code=304, headers=headers)
        return HTMLResponse(html, headers=headers)

    @app.api_route("/v/{stamp}/{name:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def stamped(stamp: str, name: str, request: Request):
        res = await web.get_response(name, request.scope)
        if res.status_code == 200 and stamp == shell.page()[0]:
            res.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return res

    app.mount("/", WebFiles(directory=WEB_DIR, html=True), name="web")
    return app
