"""Play through Spotify: songs that came from Spotify play in the Spotify app.

Spotify doesn't let other apps play its audio, but it does let them steer the
Spotify app (Spotify Connect). With the switch on, Pulsar keeps its own queue
and controls, and for each song that came from your Spotify library it tells
the Spotify app to play that exact song. Songs from YouTube, SoundCloud or your
own files still play in Pulsar. If the Spotify app isn't open, the song plays
from YouTube as before.

Pulsar watches the Spotify app about once a second to keep the progress bar
right, notice when a song ends, and follow pauses you make in Spotify itself.
"""
from __future__ import annotations

import asyncio
import logging
import time

from .importers import Wanted, _norm, acceptable, score
from .models import Track
from .spotify import SpotifyError

log = logging.getLogger("pulsar.spotify.playback")

DEVICE_TTL = 60          # seconds to trust the chosen Spotify device
END_WINDOW = 3.0         # this close to the end counts as "finished"


class SpotifyPlayback:
    def __init__(self, spotify, player, db, settings):
        self.sp = spotify
        self.player = player
        self.db = db
        self.settings = settings
        self._ids: dict[str, str] | None = None   # Pulsar song id -> Spotify track id
        self._ids_at = 0.0
        self.failed: set[str] = set()             # songs Spotify couldn't play this session
        self.lent: dict[str, str] = {}            # songs nothing else could play this session -> the Spotify track
        self.note = ""                            # last problem, shown in Settings
        self._device: tuple[str, str] | None = None
        self._device_at = 0.0
        self._started: str | None = None          # Spotify track id we last told the app to play
        self._remote_playing = False
        self._last_progress = 0.0
        self._duration = 0.0
        self._volume_sent: int | None = None
        self._dirty = asyncio.Event()
        self._seek: float | None = None
        self._task: asyncio.Task | None = None
        player.router = self.route
        player.on_change = self.on_change
        spotify.on_synced = self.forget_ids

    def use(self, spotify, db) -> None:
        """Another profile is on: their Spotify account, their songs."""
        self.sp.on_synced = None
        self.sp, self.db = spotify, db
        self._ids, self._device, self._started = None, None, None
        self.failed.clear()
        self.lent.clear()
        spotify.on_synced = self.forget_ids

    # ---- which songs go to Spotify -------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self.settings.spotify_playback and self.sp.status.connected and self.sp.can_control)

    def spotify_id(self, track: Track) -> str | None:
        if self._ids is None or time.time() - self._ids_at > 300:  # refreshed after syncs
            self._ids, self._ids_at = self.db.spotify_track_ids(), time.time()
        return self._ids.get(track.id) or self.lent.get(track.id)

    async def take_over(self, track: Track) -> bool:
        """Nothing else can play this song. When Spotify has it, the Spotify app plays it instead."""
        if not self.enabled or track.id in self.failed or track.title == track.id:
            return False
        if not self.spotify_id(track):
            try:
                found = await self.sp.get("/search", {"q": f"{track.title} {' '.join(track.artists[:1])}", "type": "track", "limit": 5})
                await self._pick_device()  # no Spotify app open: then it can't help
            except Exception as e:
                log.info("Spotify can't help with %s: %s", track.title, e)
                return False
            want, same = Wanted(track.title, list(track.artists), track.album, track.duration), []
            for x in (found.get("tracks") or {}).get("items") or []:
                t = Track.model_construct(title=x["name"], artists=[a["name"] for a in x["artists"]], duration=x["duration_ms"] / 1000)
                if _norm(t.title) == _norm(track.title) and acceptable(want, t):
                    same.append((score(want, t), x["id"]))
            if not same:
                return False
            self.lent[track.id] = max(same)[1]
        self.player._changed()  # devices hear that it plays in the Spotify app now
        return True

    def forget_ids(self) -> None:
        self._ids = None

    def route(self, track: Track) -> str | None:
        if not self.enabled or track.id in self.failed:
            return None
        return "spotify" if self.spotify_id(track) else None

    def status(self) -> dict:
        return {"enabled": bool(self.settings.spotify_playback), "can_control": self.sp.can_control,
                "active": self.enabled, "device": self._device[1] if self._device else None, "note": self.note}

    # ---- following the player ---------------------------------------------------------
    def on_change(self, extra: dict) -> None:
        if "seek" in extra:
            self._seek = float(extra["seek"])
        self._dirty.set()
        if self._task is None or self._task.done():
            try:
                self._task = asyncio.get_running_loop().create_task(self._run())
            except RuntimeError:
                pass  # no event loop (tests that drive the player directly)

    async def _run(self) -> None:
        """Steer the Spotify app while the current song belongs to it; stop when it doesn't."""
        while True:
            cur = self.player.current
            external = cur is not None and self.route(cur) == "spotify"
            if not external:
                if self._started and self._remote_playing:
                    await self._quiet(self._pause)
                self._started, self._remote_playing = None, False
                self.player.external_label = None
                return
            try:
                await self._apply(cur)
                await self._poll()
            except SpotifyError as e:
                self._give_up(cur, str(e))
                continue
            except Exception as e:  # never let this kill playback
                log.exception("Spotify playback hiccup")
                self._give_up(cur, f"{e.__class__.__name__}: {e}")
                continue
            self._dirty.clear()
            try:
                await asyncio.wait_for(self._dirty.wait(), timeout=1.0 if self.player.playing else 3.0)
            except asyncio.TimeoutError:
                pass

    def _give_up(self, track: Track, why: str) -> None:
        """Spotify couldn't play it: let Pulsar's own player take this song."""
        log.warning("Spotify couldn't play %s (%s); playing it in Pulsar instead", track.title, why)
        self.note = why
        self.failed.add(track.id)
        self._started, self._remote_playing = None, False
        self.player.external_label = None
        self.player._changed()  # devices see it's Pulsar's song again and play it

    async def _apply(self, cur: Track) -> None:
        sid = self.spotify_id(cur)
        want_playing = self.player.playing
        if sid != self._started:
            if not want_playing:
                return  # start it when you press play
            device = await self._pick_device()
            pos = int(max(0.0, self.player.live_position()) * 1000)
            await self.sp.call("PUT", "/me/player/play", params={"device_id": device[0]},
                               body={"uris": [f"spotify:track:{sid}"], "position_ms": pos})
            self._started, self._remote_playing, self._seek = sid, True, None
            self._last_progress, self._duration = pos / 1000, cur.duration or 0.0
            self.note = ""
            self.player.external_label = f"Spotify on {device[1]}"
            self._volume_sent = None
            return
        if want_playing and not self._remote_playing:
            device = await self._pick_device()
            await self.sp.call("PUT", "/me/player/play", params={"device_id": device[0]})
            self._remote_playing = True
        elif not want_playing and self._remote_playing:
            await self._pause()
        if self._seek is not None:
            await self.sp.call("PUT", "/me/player/seek", params={"position_ms": int(self._seek * 1000)})
            self._last_progress, self._seek = self._seek, None
        vol = int(round(self.player.volume * 100))
        if self._volume_sent is not None and vol != self._volume_sent:
            await self._quiet(lambda: self.sp.call("PUT", "/me/player/volume", params={"volume_percent": vol}))
        self._volume_sent = vol

    async def _pause(self) -> None:
        await self.sp.call("PUT", "/me/player/pause")
        self._remote_playing = False

    async def _quiet(self, fn) -> None:
        try:
            await fn()
        except Exception:
            pass

    async def _pick_device(self) -> tuple[str, str]:
        if self._device and time.time() - self._device_at < DEVICE_TTL:
            return self._device
        data = await self.sp.call("GET", "/me/player/devices") or {}
        devices = [d for d in data.get("devices", []) if d.get("id") and not d.get("is_restricted")]
        if not devices:
            raise SpotifyError("The Spotify app isn't open on any device. Open it and press play again.")
        pick = (next((d for d in devices if d.get("is_active")), None)
                or next((d for d in devices if d.get("type") == "Computer"), None) or devices[0])
        self._device, self._device_at = (pick["id"], pick.get("name") or "Spotify"), time.time()
        return self._device

    async def _poll(self) -> None:
        """Read where the Spotify app is: progress, pauses made in Spotify, and the song ending."""
        if not self._started:
            return
        now = await self.sp.call("GET", "/me/player")
        if not now:
            return
        item = now.get("item") or {}
        playing = bool(now.get("is_playing"))
        progress = (now.get("progress_ms") or 0) / 1000
        duration = (item.get("duration_ms") or 0) / 1000 or self._duration
        near_end = duration and self._last_progress >= duration - END_WINDOW
        if item.get("id") == self._started:
            if near_end and not playing and progress < self._last_progress:
                return self._finished()
            self._duration, self._last_progress, self._remote_playing = duration, progress, playing
            if self.player.current and abs(self.player.live_position() - progress) > 1.5 or playing != self.player.playing:
                self.player.external_progress(progress, playing)
            return
        if near_end:  # Spotify moved on by itself (autoplay): the song finished
            return self._finished()
        # You started something else in the Spotify app: Pulsar steps aside.
        self._started, self._remote_playing = None, playing
        if self.player.playing:
            self.player.external_progress(self.player.live_position(), False)

    def _finished(self) -> None:
        self._started, self._remote_playing, self._last_progress = None, False, 0.0
        self.player.external_ended()
