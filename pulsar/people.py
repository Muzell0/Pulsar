"""Everything that belongs to one profile, and handing Pulsar over from one to another.

app.state.db, .spotify, .mixes and so on always point at the profile that's on. The others keep
running quietly (their Spotify still syncs, messages still arrive), each with its own objects, so work
that's halfway through when you switch still ends up in the right library.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable

from . import limits, signin
from .alarm import Alarm
from .concerts import Concerts
from .db import Database
from .friends import Friends
from .labels import Labels
from .podcasts import Podcasts
from .importers import Importer
from .platforms import Platforms
from .mixes import Mixes
from .offline import Offline
from .profiles import OWNER, Profiles
from .past import Past
from .releases import Releases
from .spotify import Spotify
from .undo import UndoBook

log = logging.getLogger("pulsar.people")

# What app.state.<name> points at the active profile's
PARTS = ("db", "spotify", "mixes", "releases", "importer", "offline", "alarm", "undo", "concerts", "friends", "platforms", "podcasts", "labels")


class Person:
    def __init__(self, pid: str):
        self.id = pid
        self.queue: dict | None = None     # what was in the player when this profile was last on
        self.tasks: list[asyncio.Task] = []


class People:
    def __init__(self, state, profiles: Profiles, owner_db: Database, prefs: dict, save_prefs: Callable[[dict], None]):
        self.state = state
        self.profiles = profiles
        self.owner_db = owner_db
        self._prefs, self._save_prefs = prefs, save_prefs
        self.all: dict[str, Person] = {}
        self._running = False
        for p in profiles.all:
            self._make(p["id"])
        self._point_at(self.now)

    @property
    def now(self) -> Person:
        return self.all[self.profiles.active_id]

    def _tell(self, person: Person, make: Callable[[], dict]) -> None:
        """A message for the open pages, when it's for the profile that's on them, and for phones that want it."""
        if push := getattr(self.state, "push", None):
            push.event(person.id, make)
        if self.all.get(self.profiles.active_id) is person:
            self.state.player._broadcast(make())

    def _make(self, pid: str) -> Person:
        st, folder = self.state, self.profiles.folder(pid)
        me = self.all[pid] = Person(pid)
        db = me.db = self.owner_db if pid == OWNER else Database(folder / "pulsar.db", shared=self.owner_db.path)

        db.on_moved = self._moved

        def new_releases(found):
            """Tell every open device (a message, and the dot on the bell)."""
            self._tell(me, lambda: {"type": "releases", "unseen": db.unseen_releases(), "found": [
                {"title": r["title"], "artist": r["artist"], "kind": r["kind"], "id": r["browse_id"]} for r in found]})

        def http():
            return st.http
        me.undo = UndoBook()
        me.spotify = Spotify(db, st.settings, st.youtube, http, folder)
        me.mixes = Mixes(db, st.youtube, folder)
        me.mixes.ear, me.mixes.past = st.ear, st.past
        me.labels = Labels(Past(lambda: db), st.musicbrainz)
        me.releases = Releases(db, st.youtube, on_new=new_releases, labels=me.labels)
        me.importer = Importer(db, st.youtube)
        me.platforms = Platforms(db, folder, me.importer, me.spotify, st.soundcloud, http, lambda: signin.load(st.settings.data_dir), settings=st.settings)
        me.alarm = Alarm(folder, st.player, db)
        me.alarm.morning = lambda tracks, quiet: st.day.morning(tracks, quiet)
        me.alarm.notify = lambda title, text: st.desktop.offer(title, text, "show") if getattr(st, "desktop", None) else None
        me.alarm.lights = lambda: getattr(st, "lights", None) if pid == self.profiles.active_id else None
        me.offline = Offline(db, st.downloads, lambda: st.settings.audio_quality, self._prefs.get("offline"), self._save_prefs,
                             lambda: st.player.current.id if st.player.current else None)
        if pid != OWNER:
            me.offline.prefs = self.all[OWNER].offline.prefs  # how much room to use is up to the PC
        me.offline.others = lambda: [p.db for p in self.all.values() if p is not me]
        me.concerts = Concerts(db, folder, http, on_new=lambda found: self._tell(me, lambda: {
            "type": "concerts", "unseen": db.unseen_concerts(), "found": found[:5], "count": len(found)}))
        me.friends = Friends(db, folder, st.settings.friends_relay, tell=lambda msg: self._tell(me, lambda: {**msg, "unread": me.friends.unread()}),
                             week=lambda: self._week(db), allowed=lambda: self.limits(pid)["friends"])
        me.podcasts = Podcasts(db, http, on_new=lambda found: self._tell(me, lambda: {
            "type": "podcasts", "count": len(found), "title": found[0]["title"], "show": found[0]["show"], "id": found[0]["podcast_id"]}))
        me.friends.together.changed = me.offline.wake
        return me

    @staticmethod
    def _week(db: Database) -> dict:
        from .routes.library import week_start
        start = week_start(0)
        return {**db.listening_stats(start, 5), "start": start}

    def limits(self, pid: str | None = None) -> dict:
        try:
            return self.profiles.get(pid or self.profiles.active_id)["limits"]
        except Exception:
            return limits.DEFAULT

    def blocked(self, track) -> str | None:
        return limits.why_blocked(track, self.limits())

    def _point_at(self, person: Person) -> None:
        for name in PARTS:
            setattr(self.state, name, getattr(person, name))

    # ---- running ----
    def start(self) -> None:
        self._running = True
        for p in self.all.values():
            self._start(p)

    def _start(self, p: Person) -> None:
        if self._running and not p.tasks:
            loop = asyncio.get_running_loop()
            p.tasks = [loop.create_task(part.background()) for part in
                       (p.spotify, p.releases, p.alarm, p.offline, p.concerts, p.friends, p.platforms, p.podcasts)]

    def stop(self) -> None:
        self._running = False
        for p in self.all.values():
            self._stop(p)

    @staticmethod
    def _stop(p: Person) -> None:
        for t in p.tasks:
            t.cancel()
        p.tasks = []

    # ---- changing ----
    def switch(self, pid: str, pin: str | None = None) -> None:
        old = self.now
        self.profiles.switch(pid, pin)
        new = self.now
        if new is old:
            return
        st = self.state
        st.left_off.flush()
        old.queue = st.player.put_away()
        self._point_at(new)
        st.spotify_playback.use(new.spotify, new.db)
        st.left_off.move(self.profiles.folder(new.id))
        st.player.bring_back(new.queue or st.left_off.read())
        st.player.drop_blocked()
        new.offline.wake()
        st.player._broadcast({"type": "profile"})  # every open page starts over as this person
        log.info("Switched profile")

    def create(self, **kwargs) -> dict:
        p = self.profiles.create(**kwargs)
        self._start(self._make(p["id"]))
        return p

    def adopt(self, saved: dict, ids: list[str]) -> list[str]:
        """Profiles that come back with a backup. Called from a worker thread. Returns their names."""
        new = self.profiles.adopt(saved, ids)
        for p in new:
            me = self._make(p["id"])
            if self._running:
                self.state.loop.call_soon_threadsafe(self._start, me)
        return [p["name"] for p in new]

    def change(self, pid: str, changes: dict) -> dict:
        p = self.profiles.change(pid, changes)
        self.all[pid].friends._changed.set()
        if pid == self.profiles.active_id:
            self.state.player.drop_blocked()
        self.state.player._broadcast({"type": "profiles"})
        return p

    async def delete(self, pid: str) -> None:
        self.profiles.get(pid)
        if pid in (OWNER, self.profiles.active_id):
            self.profiles.delete(pid)  # says why not
        gone = self.all[pid]
        tasks = gone.tasks
        self._stop(gone)
        await asyncio.gather(*tasks, return_exceptions=True)  # nothing of theirs may still be writing
        del self.all[pid]
        self.profiles.delete(pid)
        self.owner_offline_wake()

    def _moved(self) -> None:
        """Files of yours turned up in another place (relink.py), from the scan's own thread."""
        for p in self.all.values():
            p.db.forget_kept()
        self.state.past.forget_kept()
        if self._running:
            self.state.loop.call_soon_threadsafe(self.state.player._broadcast, {"type": "synced"})

    def owner_offline_wake(self) -> None:
        self.all[OWNER].offline.wake()


# What a kid profile can't do. Everything else that changes something is their own library or the player.
_KEPT_FROM_KIDS = ("/api/settings", "/api/update", "/api/profiles", "/api/sync/peer", "/api/sync/remote", "/api/spotify/",
                   "/api/diagnostics", "/api/concerts/setup", "/api/friends", "/api/platforms", "/api/tidal", "/api/incoming",
                   "/api/backups", "/api/shop", "/api/copies", "/api/move", "/api/space", "/api/helpers", "/api/scrobble", "/api/restart", "/api/debug/report", "/api/debug/break", "/api/secure", "/api/claude", "/api/brain", "/api/plugins", "/api/pc/hotkeys", "/api/pc/discord")
_FINE_FOR_KIDS = ("/api/profiles/switch", "/api/spotify/load/", "/api/spotify/sync")


def kept_from_kids(method: str, path: str) -> bool:
    if path == "/api/settings/pair.svg":
        return True
    if method in ("GET", "HEAD") or path.startswith(_FINE_FOR_KIDS):
        return False
    if path.startswith("/api/friends/") and path.endswith(("/messages", "/read", "/taste")):
        return False  # friends themselves are a switch in the limits; who they are is up to a parent
    return path.startswith(_KEPT_FROM_KIDS)
