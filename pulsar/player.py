"""The player brain. It lives on the server, not in a browser tab.

That's the key difference from riff: the queue and "now playing" belong to
Pulsar itself, so any client can control it. A browser tab, your phone, or
Stella over HTTP all send the same commands, and every connected client gets
live updates over Server-Sent Events.

Exactly one connected client is the "output": the one that actually makes
sound. Everyone else is a remote. (Think Spotify Connect, but yours.)
"""
from __future__ import annotations

import asyncio
import json
import random
import math
import time
from pathlib import Path
from typing import Callable, Literal

from .models import Track
from .shuffle import spread

Repeat = Literal["off", "all", "one"]
RESTART_THRESHOLD = 3.0  # "previous" restarts the song if we're past this many seconds
SLEEP_MAX_MINUTES = 12 * 60
CROSSFADE_MAX = 12.0  # seconds, like Spotify's slider
# Even out the volume between songs: how loud each song is turned to (LUFS), like Spotify's
# Quiet / Normal / Loud. The speaker does the turning up and down (web/js/loudness.js).
NORMALIZE_LEVELS = ("off", "quiet", "normal", "loud")
# Undo after Play: only offered when the queue you replaced still had this many songs to come.
UNDO_PLAY_MIN = 3
# Long tracks (mixes, podcasts, DJ sets) start again where you left off.
LONG_TRACK = 20 * 60       # seconds
RESUME_MIN = 30            # less than this in: just start over
RESUME_TAIL = 60           # within this of the end: it's finished, start over
RESUME_SAVE_EVERY = 10     # seconds between saving where you are
SLEEP_BACK = 30            # seconds the sleep timer goes back in podcasts and audiobooks
SPEED_MIN, SPEED_MAX = 0.5, 2.0
PITCH_MAX = 12.0  # semitones: an octave either way
LOOP_MIN = 1.0             # the shortest section that can loop, in seconds
GETTING_MAX = 60  # seconds the clock waits for a song to come in


class Client:
    def __init__(self, client_id: str, name: str, local: bool = False):
        self.id = client_id
        self.local = local  # open on this PC
        self.name = name
        self.connected_at = time.time()
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=256)


class Player:
    def __init__(self):
        self.queue: list[Track] = []
        self.index: int = -1
        self.playing: bool = False
        self.position: float = 0.0
        self.position_at: float = time.time()
        self.volume: float = 0.8
        self.repeat: Repeat = "off"
        # Shuffle: the queue is played in a shuffled order, but every song keeps a number
        # for where it was in the original order (_keys, one per queue entry), so turning
        # shuffle off puts everything back. Only meaningful while shuffle is on.
        self.shuffle: bool = False
        self._keys: list[float] = []
        # Goes up each time play() starts a new list, so an old Undo of "Clear queue"
        # can tell the queue was replaced (even when the new list starts on the same song).
        self._play_gen: int = 0
        # Sleep timer: stop at a time (sleep_at, from time.time()) or when the song ends.
        self.sleep_at: float | None = None
        self.sleep_after_song: bool = False
        self._sleep_handle: asyncio.TimerHandle | None = None
        # Crossfade: how many seconds one song fades into the next (0 = off, songs follow
        # each other gaplessly). The speaker does the fading; this is just the setting.
        self.crossfade: float = 0.0
        self.normalize: str = "normal"
        # Playback speed, with the pitch kept. Long tracks (podcasts, mixes) have their own, remembered.
        self.speed_song: float = 1.0
        self.speed_long: float = 1.0
        # How much higher or lower songs play, in semitones. pitch_follows: like a record, faster is higher.
        self.pitch: float = 0.0
        self.pitch_follows: bool = False
        # Smart crossfade picks each fade from how the two songs end and start. blend(a, b) says how
        # one song goes into the next: {"fade": seconds} or {"mix": {...}} (beats lined up), or None.
        self.smart_fade: bool = False
        self.blend: Callable[[Track, Track], dict | None] | None = None
        self.other: dict | None = None  # a second queue, waiting where you left it (put_away's shape)
        self._loop: tuple[str, float, float] | None = None  # (track id, start, end): one section on repeat
        self.skip_silence: bool = False
        self.marks: Callable[[str], tuple[float | None, float | None] | None] | None = None    # your own start and end for a song
        self.silence: Callable[[str], tuple[float | None, float | None] | None] | None = None  # where the sound starts and stops
        # Songs Pulsar put in the queue by itself: autoplay (similar songs once the queue runs
        # out) and smart shuffle (one in with every few of yours). Track ids -> which of the two.
        self.autoplay: bool = True
        self.smart: bool = False
        self._suggested: dict[str, str] = {}
        self.watchers: dict[str, Client] = {}
        self._auto_asked: tuple | None = None   # the queue end autoplay was last asked about
        self.on_autoplay: Callable[[int], None] | None = None  # find songs, then extend_auto(...)
        self.on_smart: Callable[[int], None] | None = None     # find songs, then mix_in(...)
        # What the queue was played from (a playlist, an album...) and which songs came with it.
        self._source: tuple[dict, frozenset[str]] | None = None
        # A song that isn't on this PC yet takes a few seconds to start. Until the speaker says it plays, the clock waits.
        self.here: Callable[[Track], bool] = lambda t: True
        self._waiting: bool = False
        self.once: str | None = None    # this song plays one more time, then the queue goes on
        self.finish: str | None = None  # the queue ends on purpose: what for ("Kitchen timer")
        self.resting: Callable[[Track], bool] = lambda t: False  # songs that sit it out for a while (sift.py)
        self.private: bool = False  # private session: nothing is written to the history
        self.blocked: Callable[[Track], str | None] = lambda t: None  # why a song may not play (limits.py)
        self.output: str | None = None
        self.clients: dict[str, Client] = {}
        self.version: int = 0
        self._turned: int = 0      # the version in which it last played, paused or went to another song
        self._was: tuple = ()
        # The queue only goes out to devices when it changed (it can be thousands of songs).
        self.queue_rev: int = 0
        self._queue_key: int = hash(((), ()))
        # Hooks the app wires up (history, prefetching).
        self.on_track_start: Callable[[Track], None] | None = None
        self.on_upcoming: Callable[[Track], None] | None = None
        # "Play through Spotify": decides which songs play somewhere else ("spotify"),
        # and hears about every change so it can steer the Spotify app.
        self.router: Callable[[Track], str | None] | None = None
        self.on_change: Callable[[dict], None] | None = None
        self.on_finish: Callable[[str], None] | None = None  # a queue that was meant to end did
        self.external_label: str | None = None  # e.g. "Spotify on MY-PC"
        self.is_liked: Callable[[Track], bool] | None = None  # so every device's heart is right
        self.on_prefs: Callable[[dict], None] | None = None  # saves shuffle/crossfade so they survive a restart
        # Where you left off in long tracks: looked up when one starts, saved as it plays.
        self.resume_lookup: Callable[[str], float | None] | None = None
        self.on_resume_point: Callable[[str, float | None], None] | None = None
        self.on_spoken: Callable[[Track, float, bool], None] | None = None  # a podcast or audiobook got this far (or ended)
        self._resume_saved: tuple[str, float] | None = None  # (track id, when it was last saved)
        # Keeping the queue for after a restart (leftoff.py). True: the songs may have changed, False: only the spot.
        self.on_keep: Callable[[bool], None] | None = None
        # Songs of this list that weren't ready when it started (names still being looked up, more albums). Whoever
        # brings them puts a mark here and stops once it's gone: something else plays now, or the queue was cleared.
        self.coming: object | None = None
        self._arrived: set[str] = set()
        self.unwritten: bool = False  # this queue was made or changed in a private session, so it's never written down

    # ---- read side ---------------------------------------------------------
    @property
    def current(self) -> Track | None:
        return self.queue[self.index] if 0 <= self.index < len(self.queue) else None

    def live_position(self) -> float:
        if self.playing:
            gone = time.time() - self.position_at
            if self.getting():  # no sound yet: the clock stands still (but not forever, for a device that never says)
                gone = max(0.0, gone - GETTING_MAX)
            at = self.position + gone * (1 if self.external() else self.speed)
            loop = self.loop
            if loop and self.position < loop["end"] <= at:  # it went back to the start of the section
                at = loop["start"] + (at - loop["end"]) % (loop["end"] - loop["start"])
            return at
        return self.position

    def getting(self) -> bool:
        """The song was started, but it still has to come in from the internet: nothing is heard yet."""
        return self._waiting and self.playing and not self.external()

    @property
    def speed(self) -> float:
        return self.speed_long if self._is_long(self.current) else self.speed_song

    @property
    def loop(self) -> dict | None:
        if not self._loop or not self.current or self._loop[0] != self.current.id:
            return None
        return {"start": self._loop[1], "end": self._loop[2]}

    def trim(self, t: Track | None) -> dict | None:
        """Where a song should start and end, when that isn't the whole song: what you set for it,
        and otherwise (Skip silence) where the sound starts and stops."""
        if not t:
            return None
        start = end = None
        for look in (self.marks, self.silence if self.skip_silence and not self._is_long(t) else None):
            try:
                got = look(t.id) if look else None
            except Exception:
                got = None
            if got:
                start, end = start if start is not None else got[0], end if end is not None else got[1]
        if end is not None and end - (start or 0) < LOOP_MIN:
            end = None
        return {"start": start or 0, "end": end} if start or end else None

    def snapshot(self, with_queue: bool = True) -> dict:
        out = self.clients.get(self.output) if self.output else None
        snap = {
            "version": self.version,
            "queue_rev": self.queue_rev,
            "queue_id": self._play_gen,  # another queue altogether, not this one with a song more
            "index": self.index,
            "current": self.current.model_dump() if self.current else None,
            "playing": self.playing,
            "getting": self.getting(),
            "position": round(self.live_position(), 2),
            "volume": self.volume,
            "repeat": self.repeat,
            "once": bool(self.once),
            "finish": self.finish,
            "shuffle": self.shuffle,
            "sleep": self.sleep_state(),
            "crossfade": self.crossfade,
            "smart_fade": self.smart_fade,
            "normalize": self.normalize,
            "autoplay": self.autoplay,
            "private": self.private,
            "speed": self.speed,
            "speeds": [self.speed_song, self.speed_long],
            "pitch": 0.0 if self._is_long(self.current) else self.pitch,
            "pitch_follows": self.pitch_follows and not self._is_long(self.current),
            "other_queue": self._words_for(self.other),
            "loop": self.loop,
            "trim": self.trim(self.current),
            "skip_silence": self.skip_silence,
            "source": self.played_from(self.current) if self.current else None,
            "smart_shuffle": self.smart and self.shuffle,
            "auto_next": self.auto_next(),
            "output": {"id": out.id, "name": out.name} if out else None,
            "clients": [{"id": c.id, "name": c.name} for c in self.clients.values()],
            "external": self.external(),
            "current_liked": bool(self.is_liked and self.current and self.is_liked(self.current)),
            "external_label": self.external_label if self.external() else None,
        }
        if with_queue:
            snap["queue"] = [t.model_dump() for t in self.queue]
            snap["suggested"] = dict(self._suggested)
        return snap

    def auto_next(self) -> dict | None:
        """The song that follows on its own when this one ends, so the speaker can get it
        ready (gapless) or fade into it (crossfade). None when the music stops there, or
        when the same song repeats. "external" means it plays in the Spotify app instead."""
        if self.current is None or self.sleep_after_song or self.repeat == "one" or self.once:
            return None
        if self.index + 1 < len(self.queue):
            i = self.index + 1
        elif self.repeat == "all":
            i = 0
        else:
            return None
        t = self.queue[i]
        ext = None
        if self.router:
            try:
                ext = self.router(t)
            except Exception:
                ext = None
        nxt = {"index": i, "id": t.id, "external": bool(ext)}
        if self.blend and not ext:
            try:
                nxt.update(self.blend(self.current, t) or {})
            except Exception:
                pass
        trim = self.trim(t)
        return {**nxt, "trim": trim} if trim else nxt

    def external(self) -> str | None:
        """Where the current song plays when it isn't Pulsar's own player (None = Pulsar)."""
        if not self.router or not self.current:
            return None
        try:
            return self.router(self.current)
        except Exception:
            return None

    # ---- clients -----------------------------------------------------------
    def watch(self, client_id: str) -> Client:
        """A small window that shows what's playing (mini player, lyrics on the desktop). It's not a
        device: it never plays anything and isn't in the list."""
        c = self.watchers[client_id] = Client(client_id, "")
        return c

    def connect(self, client_id: str, name: str, local: bool = False) -> Client:
        old = self.clients.get(client_id)
        if old:  # same tab reconnecting: tell the old stream to close
            self._send(old, {"type": "replaced"})
        c = Client(client_id, name, local)
        self.clients[client_id] = c
        self._changed()
        return c

    def disconnect(self, client: Client) -> None:
        if self.watchers.get(client.id) is client:
            del self.watchers[client.id]
            return
        if self.clients.get(client.id) is not client:
            return  # already replaced by a reconnect
        del self.clients[client.id]
        if self.output == client.id:
            self.output = None
            self._freeze(playing=False)
        self._changed()

    def set_output(self, client_id: str) -> None:
        if client_id not in self.clients:
            raise KeyError("That device isn't connected")
        if self.output != client_id:
            self._freeze(self.playing)
            self.output = client_id
            self._changed()

    def _ensure_output(self, requester: str | None) -> None:
        if self.output in self.clients:
            return
        if requester in self.clients:
            self.output = requester
        elif self.clients:  # e.g. Stella asked: use the most recently opened tab
            self.output = max(self.clients.values(), key=lambda c: c.connected_at).id
        else:
            self.output = None

    # ---- queue commands ----------------------------------------------------
    def play(self, tracks: list[Track], start: int | None = 0, requester: str | None = None,
             shuffle: bool | None = None, source: dict | None = None, at: float | None = None, finish: str | None = None,
             coming: object | None = None) -> None:
        """Replace the queue with `tracks` and start at `start`.

        start=None means "from the top", which with shuffle on is a random song.
        shuffle=True/False also turns shuffle on or off (the Shuffle play button).
        at= starts that song at a spot. Episodes and books keep their order.
        finish= the music is meant to end with the last song, and what for ("timer", "drive").
        coming= more songs of this list follow through arrive(), as long as self.coming is still this.
        With shuffle on, the chosen song plays first and the rest follow in a shuffled order.
        """
        if not tracks:
            raise ValueError("Nothing to play")
        tracks, start = self._playable(tracks, start)
        if shuffle is not None:
            self._set_shuffle_flag(bool(shuffle))
        n, mixed = len(tracks), self.shuffle and not all(t.spoken for t in tracks)
        if start is None:
            start = random.randrange(n) if mixed else 0
        start = max(0, min(int(start), n - 1))
        order = list(range(n))
        if mixed:
            rest = order[:start] + order[start + 1 :]
            order, start = [start] + [rest[j] for j in spread([tracks[j] for j in rest], tracks[start])], 0
        self.queue = [tracks[j] for j in order]
        self._keys = [float(j) for j in order]
        self._play_gen += 1
        self.finish, self.unwritten, self.coming, self._arrived = finish, self.private, coming, set()
        self._suggested = {}
        self._source = (source, frozenset(t.id for t in tracks)) if source else None
        self._ensure_output(requester)
        self._start(start, at=at)
        self._ask_smart()

    def _playable(self, tracks: list[Track], start: int | None = None) -> tuple[list[Track], int | None]:
        """The songs this profile may play, and where `start` is among them. ValueError when the
        song that was picked (or every song) isn't allowed."""
        why = [self.blocked(t) for t in tracks]
        # A resting song only plays when you pick it yourself (or there's nothing else).
        tired = [not w and bool(self.resting(t)) and i != start for i, (t, w) in enumerate(zip(tracks, why))]
        if any(tired) and sum(1 for w, r in zip(why, tired) if not w and not r):
            why = [w or ("resting" if r else None) for w, r in zip(why, tired)]
        if not any(why):
            return tracks, start
        if start is not None:
            start = max(0, min(int(start), len(tracks) - 1))
            if why[start] and (start or len(tracks) == 1):  # 0 is also "from the top": just skip ahead then
                raise ValueError(why[start])
            start = sum(1 for w in why[:start] if not w)
        ok = [t for t, w in zip(tracks, why) if not w]
        if not ok:
            raise ValueError(next(w for w in why if w))
        return ok, start

    def drop_blocked(self) -> None:
        """The limits changed: songs that aren't allowed anymore leave the queue."""
        for i in reversed(range(len(self.queue))):
            if self.blocked(self.queue[i]):
                self.remove(i)

    # ---- another profile takes over ----
    def put_away(self) -> dict:
        """Empties the player and returns what was in it, for bring_back()."""
        self._save_resume()
        kept = {**self.as_it_is(), "private": self.private, "other": self.other}
        self.bring_back(None)
        return kept

    def as_it_is(self) -> dict:
        """The queue and the spot in it, to come back to later."""
        return {"queue": list(self.queue), "keys": list(self._keys), "index": self.index, "source": self._source,
                "suggested": dict(self._suggested), "position": self.live_position(), "finish": self.finish, "once": self.once,
                "unwritten": self.unwritten}

    def _take(self, kept: dict) -> None:
        self.queue, self._keys, self.index = list(kept["queue"]), list(kept["keys"]), kept["index"]
        self._source, self._suggested = kept["source"], dict(kept["suggested"])
        self.finish, self.once, self.unwritten = kept["finish"], kept["once"], kept["unwritten"]
        self._play_gen += 1
        self.coming, self._arrived = None, set()
        self.position, self.position_at = float(kept["position"]), time.time()

    def bring_back(self, kept: dict | None) -> None:
        kept = kept or {"queue": [], "keys": [], "index": -1, "source": None, "suggested": {}, "position": 0.0,
                        "finish": None, "once": None, "unwritten": False, "private": False, "other": None}
        self._take(kept)
        self.other, self.private, self.playing = kept["other"], kept["private"], False
        self._changed()

    # ---- two queues ----
    def swap_queues(self, requester: str | None = None) -> None:
        """Put this queue aside, at this exact spot, and carry on with the other one (or a new, empty one)."""
        if not self.queue and not self.other:
            raise ValueError("There's no queue to put aside yet. Play something first.")
        was, private, waiting = self.playing, self.private, self.other
        self.other = None
        mine = self.put_away()
        self.bring_back({**waiting, "private": private, "other": None} if waiting else None)
        self.private, self.other = private, mine if mine["queue"] else None
        if self.current and was:
            self._ensure_output(requester)
            self.playing = self.output is not None
        self.position_at = time.time()
        self._changed()
        self._announce_upcoming()

    def drop_other(self) -> None:
        self.other = None
        self._changed()

    @staticmethod
    def _words_for(kept: dict | None) -> dict | None:
        if not kept or not kept["queue"]:
            return None
        t = kept["queue"][max(0, min(kept["index"], len(kept["queue"]) - 1))]
        src = kept["source"][0] if kept["source"] else None
        return {"count": len(kept["queue"]) - max(kept["index"], 0), "song": t.title, "cover": t.cover, "from": (src or {}).get("title")}

    def replace_snapshot(self, new_tracks: list[Track]) -> dict | None:
        """Before play() replaces the queue: what's needed to put it back, when that's worth
        offering (a queue with songs still to come, being swapped for different songs)."""
        if self.current is None or len(self.queue) - self.index - 1 < UNDO_PLAY_MIN:
            return None
        if {t.id for t in new_tracks} == {t.id for t in self.queue}:
            return None  # the same list again (another song in the same album or playlist)
        return {**self.as_it_is(), "playing": self.playing, "replaced_by": frozenset(t.id for t in new_tracks)}

    def unreplace(self, undo: dict) -> None:
        """Undo a Play that replaced the queue: the old queue comes back, at the same spot.
        Only while the list that replaced it is still the one playing (picking another song
        in it is fine, and so are songs Pulsar added; playing something else, or adding to it, isn't)."""
        if frozenset(t.id for t in self.queue if t.id not in self._arrived and t.id not in self._suggested) != undo["replaced_by"]:
            raise ValueError("Something else started playing since, so the old queue can't come back")
        self._take(undo)
        self.playing = bool(undo["playing"]) and self.output is not None
        self._changed()
        self._announce_upcoming()

    def play_next(self, tracks: list[Track], requester: str | None = None) -> None:
        tracks, _ = self._playable(tracks)
        if self.current is None:
            return self.play(tracks, requester=requester)
        at = self.index + 1
        self._keys[at:at] = self._keys_after_current(len(tracks))
        self.queue[at:at] = tracks
        for t in tracks:
            self._suggested.pop(t.id, None)
        self._changed()
        self._announce_upcoming()

    def add(self, tracks: list[Track], requester: str | None = None) -> None:
        tracks, _ = self._playable(tracks)
        was_empty = self.current is None
        top, at = max(self._keys, default=-1.0), self._end()
        self._keys[at:at] = [top + 1 + j for j in range(len(tracks))]
        self.queue[at:at] = tracks
        for t in tracks:
            self._suggested.pop(t.id, None)  # you picked it yourself now
        if was_empty:
            self._ensure_output(requester)
            self._start(at)
        else:
            self._changed()
            self._announce_upcoming()

    def _end(self) -> int:
        """Where songs you add go: before the ones autoplay put at the end."""
        at = len(self.queue)
        while at - 1 > self.index and self._suggested.get(self.queue[at - 1].id) == "auto":
            at -= 1
        return at

    def arrive(self, tracks: list[Track], after: list[str] | None = None) -> None:
        """Songs of the list that's playing which weren't ready when it started. They go at the end, or to their
        place in the list: behind the nearest of `after` (the ids before them). With shuffle on that's for later:
        now they land anywhere in what's next."""
        tracks = self._not_queued(tracks)
        if not tracks:
            return
        self._arrived |= {t.id for t in tracks}
        if after is None:
            top, at = max(self._keys, default=-1.0), self._end()
            keys = [top + 1 + j for j in range(len(tracks))]
        else:
            here = {t.id: i for i, t in enumerate(self.queue)}
            before = next((here[i] for i in reversed(after) if i in here), -1)
            keys = self._keys_after(before, len(tracks))
            at = random.randint(self.index + 1, max(self.index + 1, self._end())) if self.shuffle else before + 1
        self._keys[at:at] = keys
        self.queue[at:at] = tracks
        if at <= self.index:
            self.index += len(tracks)
        self._changed()
        self._announce_upcoming()

    def all_arrived(self) -> None:
        self.coming = None
        self._ask_autoplay()

    def jump(self, i: int, requester: str | None = None) -> None:
        if not 0 <= i < len(self.queue):
            raise IndexError("No song at that spot in the queue")
        self._ensure_output(requester)
        self._start(i)

    def remove(self, i: int) -> dict:
        """Take one song out of the queue. Returns what put_back() needs to undo it."""
        if not 0 <= i < len(self.queue):
            raise IndexError("No song at that spot in the queue")
        removing_current = i == self.index
        undo = {"track": self.queue[i], "index": i, "key": self._keys[i], "current": removing_current,
                "position": self.live_position(), "playing": self.playing}
        del self.queue[i]
        del self._keys[i]
        if i < self.index:
            self.index -= 1
        if removing_current:
            if self.index < len(self.queue):
                self._start(self.index, autoplay=self.playing)
                return undo
            self.index = len(self.queue) - 1 if self.queue else -1
            self._freeze(playing=False)
        self._changed()
        return undo

    def put_back(self, undo: dict) -> None:
        """Undo remove(): the song goes back where it was (or as close as the queue now allows).
        If it was the song playing, it plays again from where it was."""
        i = max(0, min(int(undo["index"]), len(self.queue)))
        self.queue.insert(i, undo["track"])
        self._keys.insert(i, float(undo["key"]))
        if undo["current"]:
            self.index = i
            self.position, self.position_at = float(undo["position"]), time.time()
            self.playing = bool(undo["playing"]) and self.output is not None
            self._changed(extra={"seek": self.position})
        else:
            if i <= self.index:
                self.index += 1
            self._changed()
        self._announce_upcoming()

    def move(self, src: int, dst: int) -> None:
        n = len(self.queue)
        if not (0 <= src < n and 0 <= dst < n):
            raise IndexError("Queue position out of range")
        track = self.queue.pop(src)
        self.queue.insert(dst, track)
        self._keys.insert(dst, self._keys.pop(src))
        if self.index == src:
            self.index = dst
        elif src < self.index <= dst:
            self.index -= 1
        elif dst <= self.index < src:
            self.index += 1
        self._changed()
        self._announce_upcoming()

    def lead(self, first: list[str], last: list[str] = ()) -> None:
        """What's coming: these songs next, in this order, those at the end, and the rest as it was (the party, guests.py)."""
        coming = self.queue[self.index + 1:]
        rank = {tid: i for i, tid in enumerate(first)} | {tid: len(first) + 1 + i for i, tid in enumerate(last)}
        order = sorted(range(len(coming)), key=lambda i: rank.get(coming[i].id, len(first)))
        if order == list(range(len(coming))):
            return
        self.queue[self.index + 1:] = [coming[i] for i in order]
        self._keys[self.index + 1:] = sorted(self._keys[self.index + 1:])
        self._changed()
        self._announce_upcoming()

    def clear(self, keep_current: bool = True) -> dict:
        """Empty the queue (keeping the song that's playing). Returns what unclear() needs."""
        undo = {"queue": list(self.queue), "keys": list(self._keys), "index": self.index,
                "current_id": self.current.id if self.current else None, "gen": self._play_gen, "suggested": dict(self._suggested),
                "finish": self.finish}
        self._suggested, self.finish, self.coming = {}, None, None
        if keep_current and self.current:
            self.queue = [self.current]
            self._keys = [self._keys[self.index]]
            self.index = 0
        else:
            self.queue, self._keys, self.index = [], [], -1
            self._freeze(playing=False)
        self._changed()
        return undo

    def unclear(self, undo: dict) -> None:
        """Undo clear(): the songs come back around the one playing. Songs added since stay."""
        now_id = self.current.id if self.current else None
        if now_id != undo["current_id"] or self.index > 0 or undo.get("gen", self._play_gen) != self._play_gen:
            raise ValueError("The queue changed since then, so it can't be put back")
        kept = 1 if self.current else 0  # the song that stayed (it's in the saved queue already)
        self.queue = list(undo["queue"]) + self.queue[kept:]  # plus anything added since
        self._keys = list(undo["keys"]) + self._keys[kept:]
        self.index = undo["index"]
        self._suggested = {**undo.get("suggested", {}), **self._suggested}
        self.finish = undo["finish"]
        self._changed()
        self._announce_upcoming()

    def shuffle_upcoming(self) -> None:
        """Shuffle what's next once (the order stays shuffled; see set_shuffle for the toggle)."""
        self._shuffle_after(self.index)
        if not self.shuffle:
            self._keys = [float(j) for j in range(len(self.queue))]  # this is the order now
        self._changed()
        self._announce_upcoming()

    def set_shuffle(self, on: bool) -> None:
        """Shuffle on: what's next plays in a random order. Off: the queue goes back to its
        original order and carries on from the song that's playing."""
        on = bool(on)
        if on == self.shuffle:
            return
        if not on:
            self._set_smart_flag(False)
            self._drop_suggested("smart")
        if on:
            self._keys = [float(j) for j in range(len(self.queue))]  # remember today's order
            self._shuffle_after(self.index)
        else:
            order = sorted(range(len(self.queue)), key=lambda j: self._keys[j])
            playing_slot = self.index
            self.queue = [self.queue[j] for j in order]
            self._keys = [self._keys[j] for j in order]
            if playing_slot >= 0:
                self.index = order.index(playing_slot)
        self._set_shuffle_flag(on)
        self._changed()
        self._announce_upcoming()

    # ---- songs Pulsar adds by itself: autoplay and smart shuffle ----------------------
    def set_private(self, on: bool) -> None:
        if on != self.private:
            self.private = on
            self._changed()

    def played_from(self, track: Track) -> dict | None:
        """The playlist or album this song came from. None for songs added to the queue some other way."""
        return self._source[0] if self._source and track.id in self._source[1] else None

    def set_autoplay(self, on: bool) -> None:
        """Keep going with similar songs when the queue runs out."""
        on = bool(on)
        if on == self.autoplay:
            return
        self.autoplay = on
        self._pref({"autoplay": on})
        self._auto_asked = None
        if not on:
            self._drop_suggested("auto")
        self._changed()
        self._announce_upcoming()

    def set_smart_shuffle(self, on: bool) -> None:
        """Smart shuffle: shuffle, with a similar song mixed in every few of yours."""
        if on:
            self.set_shuffle(True)
            self._set_smart_flag(True)
            self._ask_smart()
        else:
            self._set_smart_flag(False)
            self._drop_suggested("smart")
        self._changed()
        self._announce_upcoming()

    def extend_auto(self, tracks: list[Track], gen: int) -> bool:
        """Autoplay's songs, found: put them at the end, unless something changed meanwhile."""
        if gen != self._play_gen or not self.autoplay or self.repeat != "off" or not self.queue:
            return False
        tracks = self._not_queued(tracks)
        if not tracks:
            return False
        top = max(self._keys, default=-1.0)
        self._keys.extend(top + 1 + j for j in range(len(tracks)))
        self.queue.extend(tracks)
        self._suggested.update({t.id: "auto" for t in tracks})
        self._changed()
        self._announce_upcoming()
        return True

    def mix_in(self, tracks: list[Track], gen: int, every: int = 4) -> int:
        """Smart shuffle's songs, found: one after every few songs still to come."""
        if gen != self._play_gen or not (self.smart and self.shuffle):
            return 0
        tracks, at, n = self._not_queued(tracks), self.index + every, 0
        while n < len(tracks) and at <= len(self.queue):
            self.queue.insert(at, tracks[n])
            self._keys.insert(at, max(self._keys, default=-1.0) + 1)
            self._suggested[tracks[n].id] = "smart"
            at, n = at + every, n + 1
        if n:
            self._changed()
            self._announce_upcoming()
        return n

    def _not_queued(self, tracks: list[Track]) -> list[Track]:
        have = {t.id for t in self.queue}
        tracks = [t for t in tracks if not self.blocked(t)]
        return [t for t in tracks if not (t.id in have or have.add(t.id))]

    def _drop_suggested(self, kind: str) -> None:
        """Take out the ones that haven't played yet. (Callers send the change out.)"""
        keep = [i for i, t in enumerate(self.queue) if i <= self.index or self._suggested.get(t.id) != kind]
        self.queue = [self.queue[i] for i in keep]
        self._keys = [self._keys[i] for i in keep]
        self._suggested = {k: v for k, v in self._suggested.items() if v != kind}

    def _set_smart_flag(self, on: bool) -> None:
        if on != self.smart:
            self.smart = on
            self._pref({"smart": on})

    def _ask_smart(self) -> None:
        if self.smart and self.shuffle and self.on_smart and len(self.queue) - self.index > 4:
            self.on_smart(self._play_gen)

    def _ask_autoplay(self) -> None:
        """On the last song: look for more now, so there's no gap when it ends."""
        if not self.autoplay or self.finish or self.coming or not self.on_autoplay or self.repeat != "off" or self.sleep_after_song \
                or self.current is None or not self.playing or self.index + 1 < len(self.queue) or self._is_long(self.current):
            return
        asked = (self._play_gen, self.current.id, len(self.queue))
        if asked != self._auto_asked:
            self._auto_asked = asked
            self.on_autoplay(self._play_gen)

    def _pref(self, change: dict) -> None:
        if self.on_prefs:
            try:
                self.on_prefs(change)
            except Exception:
                pass

    def _set_shuffle_flag(self, on: bool) -> None:
        if on == self.shuffle:
            return
        self.shuffle = on
        if self.on_prefs:
            try:
                self.on_prefs({"shuffle": on})
            except Exception:
                pass

    def _shuffle_after(self, i: int) -> None:
        pairs = list(zip(self.queue[i + 1 :], self._keys[i + 1 :]))
        pairs = [pairs[j] for j in spread([t for t, _ in pairs], self.queue[i] if 0 <= i < len(self.queue) else None)]
        self.queue[i + 1 :] = [t for t, _ in pairs]
        self._keys[i + 1 :] = [k for _, k in pairs]

    def _keys_after_current(self, count: int) -> list[float]:
        """Order numbers for songs put right after the current one, so they stay right after
        it in the original order too (when shuffle is turned off later)."""
        if self.index < 0 or not self._keys:
            top = max(self._keys, default=-1.0)
            return [top + 1 + j for j in range(count)]
        return self._keys_after(self.index, count)

    def _keys_after(self, slot: int, count: int) -> list[float]:
        """Order numbers that come right after the song in this slot (-1: before every song)."""
        if not count:
            return []
        here = self._keys[slot] if slot >= 0 else min(self._keys, default=1.0) - 1
        after = [k for k in self._keys if k > here]
        nxt = min(after) if after else here + 1
        if nxt - here < 1e-6:  # squeezed too many in one spot: renumber and try again
            ranks = sorted(range(len(self._keys)), key=lambda j: self._keys[j])
            for rank, j in enumerate(ranks):
                self._keys[j] = float(rank)
            return self._keys_after(slot, count)
        step = (nxt - here) / (count + 1)
        return [here + step * (j + 1) for j in range(count)]

    # ---- transport -----------------------------------------------------------
    def next(self, requester: str | None = None) -> None:
        if not self.queue:
            return
        if self.index + 1 < len(self.queue):
            self._start(self.index + 1)
        elif self.repeat == "all":
            self._start(0)
        else:  # end of the queue: stop on the last song
            self._freeze(playing=False)
            self.position = 0.0
            done, self.finish = self.finish, None
            self._changed()
            if done:
                self._broadcast({"type": "finished", "what": done})
                if self.on_finish:
                    self.on_finish(done)

    def previous(self) -> None:
        if self.current is None:
            return
        start = (self.trim(self.current) or {}).get("start", 0)
        if self.live_position() > start + RESTART_THRESHOLD or self.index == 0:
            return self.seek(start)
        self._start(self.index - 1)

    def ended(self, client_id: str) -> None:
        """The output device finished the song."""
        if client_id != self.output:
            return
        self._save_resume(finished=True)
        if self.sleep_after_song:
            return self._stop_after_song()
        if self.repeat == "one" or self._again():
            self.seek((self.trim(self.current) or {}).get("start", 0))
            self.resume(client_id)
        else:
            self.next()

    def pause(self) -> None:
        if self.playing:
            self._freeze(playing=False)
            self._changed()

    def resume(self, requester: str | None = None) -> None:
        if self.current and not self.playing:
            self._ensure_output(requester)
            self._freeze(playing=True)
            self._changed()
            self._ask_autoplay()

    def toggle(self, requester: str | None = None) -> None:
        self.pause() if self.playing else self.resume(requester)

    def seek(self, seconds: float) -> None:
        if self.current is None:
            return
        dur = self.current.duration
        seconds = max(0.0, float(seconds))
        if dur:
            seconds = min(seconds, max(0.0, dur - 0.5))
        self.position, self.position_at = seconds, time.time()
        self._changed(extra={"seek": seconds})

    def set_volume(self, v: float, remember: bool = False) -> None:
        """remember: you set it, so it's still there after a restart (the alarm's slow rise isn't)."""
        self.volume = max(0.0, min(1.0, float(v)))
        if remember:
            self._pref({"volume": round(self.volume, 3)})
        self._changed()

    # ---- sleep timer ------------------------------------------------------------
    def set_sleep(self, minutes: float | None = None, end_of_song: bool = False) -> None:
        """Stop the music after `minutes`, or when the current song ends. No arguments: timer off."""
        self._cancel_sleep_handle()
        self.sleep_at, self.sleep_after_song = None, False
        if end_of_song:
            self.sleep_after_song = True
        elif minutes is not None:
            minutes = float(minutes)
            if not 0 < minutes <= SLEEP_MAX_MINUTES:
                raise ValueError("The sleep timer can be from 1 minute to 12 hours")
            self.sleep_at = time.time() + minutes * 60
            self._schedule_sleep()
        self._changed()

    def sleep_state(self) -> dict | None:
        """What every device shows: seconds left (so clocks that disagree don't matter)."""
        if self.sleep_after_song:
            left = None
            if self.current and self.current.duration:
                left = round(max(0.0, self.current.duration - self.live_position()) / self.speed, 1)
            return {"end_of_song": True, "remaining": left}
        if self.sleep_at is not None:
            return {"end_of_song": False, "remaining": round(max(0.0, self.sleep_at - time.time()), 1)}
        return None

    def check_sleep(self) -> bool:
        """Stop the music if the timer is due. Runs from a timer, and also whenever the
        speaker reports in, so a missed timer still fires."""
        if self.sleep_at is None:
            return False
        if time.time() < self.sleep_at:
            self._schedule_sleep()  # woke a little early (clocks drift): try again
            return False
        self._cancel_sleep_handle()
        self.sleep_at = None
        extra = {"slept": True}
        if self.playing:
            self._freeze(playing=False)
            if self.current and self.current.spoken:  # you were falling asleep: it goes back a little
                self.position = extra["seek"] = round(max(0.0, self.position - SLEEP_BACK), 1)
                self._save_resume()
        self._changed(extra=extra)
        return True

    def _stop_after_song(self) -> None:
        """The song ended with "stop after this song" set: move to the next song, paused,
        so pressing play later carries on where you left off."""
        self.sleep_after_song = False
        if self.repeat != "one":
            if self.index + 1 < len(self.queue):
                self.index += 1
            elif self.repeat == "all" and self.queue:
                self.index = 0
        self.position, self.position_at, self.playing = 0.0, time.time(), False
        self._changed(extra={"slept": True})
        self._announce_upcoming()

    def _schedule_sleep(self) -> None:
        self._cancel_sleep_handle()
        if self.sleep_at is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no event loop (tests, scripts): check_sleep() still runs on reports
        delay = max(0.05, self.sleep_at - time.time() + 0.05)
        self._sleep_handle = loop.call_later(delay, self.check_sleep)

    def _cancel_sleep_handle(self) -> None:
        if self._sleep_handle is not None:
            self._sleep_handle.cancel()
            self._sleep_handle = None

    # ---- speed, looping a section, skipping silence -------------------------------------
    def set_speed(self, speed: float, long: bool | None = None) -> None:
        """For songs until Pulsar restarts; for long tracks it's remembered. long: which of the two, when that
        isn't up to what's playing now."""
        speed = float(speed)
        if not SPEED_MIN <= speed <= SPEED_MAX:
            raise ValueError(f"The speed can be from {SPEED_MIN:g}x to {SPEED_MAX:g}x")
        self._freeze(self.playing)
        if self._is_long(self.current) if long is None else long:
            self.speed_long = round(speed, 2)
            self._pref({"speed_long": self.speed_long})
        else:
            self.speed_song = round(speed, 2)
        self._changed()

    def set_pitch(self, semitones: float = 0.0, follows: bool = False) -> None:
        semitones = float(semitones)
        if not -PITCH_MAX <= semitones <= PITCH_MAX:
            raise ValueError(f"The pitch can move up to {PITCH_MAX:g} notes either way")
        self.pitch, self.pitch_follows = 0.0 if follows else round(semitones, 1), bool(follows)
        self._changed()

    def set_loop(self, start: float | None = None, end: float | None = None) -> None:
        """Play one section of this song over and over. No arguments: the whole song again."""
        if start is None or end is None:
            self._freeze(self.playing)
            self._loop = None
            return self._changed()
        if not self.current:
            raise ValueError("Play a song first")
        start, end = max(0.0, float(start)), float(end)
        if self.current.duration:
            end = min(end, self.current.duration)
        if end - start < LOOP_MIN:
            raise ValueError("Pick a section of at least a second")
        self._freeze(self.playing)
        self._loop = (self.current.id, round(start, 2), round(end, 2))
        if not start <= self.position < end:
            return self.seek(start)
        self._changed()

    def set_skip_silence(self, on: bool) -> None:
        if bool(on) != self.skip_silence:
            self.skip_silence = bool(on)
            self._pref({"skip_silence": self.skip_silence})
            self._changed()

    def near(self) -> set[str]:
        """The song playing and the ones right after it."""
        return {t.id for t in self.queue[max(self.index, 0):self.index + 3]}

    def trims_changed(self) -> None:
        """A song's start, end or silence is known now: the speaker should hear about it."""
        self._changed()

    # ---- crossfade -------------------------------------------------------------------
    def set_crossfade(self, seconds: float) -> None:
        """0 turns crossfade off (songs then follow each other with no gap)."""
        seconds = float(seconds)
        if not 0 <= seconds <= CROSSFADE_MAX:
            raise ValueError(f"Crossfade can be from 0 to {CROSSFADE_MAX:g} seconds")
        seconds = round(seconds, 1)
        if seconds == self.crossfade:
            return
        self.crossfade = seconds
        if self.on_prefs:
            try:
                self.on_prefs({"crossfade": seconds})
            except Exception:
                pass
        self._changed()

    def set_smart_fade(self, on: bool) -> None:
        self.smart_fade = bool(on)
        self._pref({"smart_fade": self.smart_fade})
        self._changed()

    def set_normalize(self, level: str) -> None:
        """How the volume is evened out between songs: off, quiet, normal or loud."""
        if level not in NORMALIZE_LEVELS:
            raise ValueError("normalize must be off, quiet, normal or loud")
        if level == self.normalize:
            return
        self.normalize = level
        if self.on_prefs:
            try:
                self.on_prefs({"normalize": level})
            except Exception:
                pass
        self._changed()

    def set_once(self, on: bool = True) -> None:
        """This song one more time, and then the queue goes on."""
        self.once = self.current.id if on and self.current else None
        self._changed()

    def _again(self) -> bool:
        again = bool(self.once and self.current and self.once == self.current.id)
        self.once = None
        return again

    def set_repeat(self, mode: Repeat) -> None:
        if mode not in ("off", "all", "one"):
            raise ValueError("repeat must be off, all or one")
        self.repeat = mode
        if mode != "off":
            self._drop_suggested("auto")  # repeating means your songs again, not new ones
        self._changed()
        self._announce_upcoming()

    def external_progress(self, position: float, playing: bool) -> None:
        """Where the Spotify app really is (like report(), from the Spotify side)."""
        if self.check_sleep():
            return
        self.position, self.position_at = max(0.0, float(position)), time.time()
        if playing != self.playing:
            self.playing = playing
            self._changed()
        else:
            self._moved()

    def _moved(self) -> None:
        self._broadcast({"type": "position", "position": self.position, "playing": self.playing})
        if self.on_keep:
            self.on_keep(False)

    def external_ended(self) -> None:
        if self.sleep_after_song:
            return self._stop_after_song()
        if self.repeat == "one" or self._again():
            self.seek(0)
            self._freeze(playing=True)
            self._changed()
        else:
            self.next()

    def report(self, client_id: str, position: float, playing: bool, version: int | None = None) -> None:
        """The output device tells us where it really is (keeps remotes in sync).
        version: the newest state it knew. From before the last play, pause or song change, it says nothing new."""
        if client_id != self.output:
            return
        if self.check_sleep() or version is not None and version < self._turned:
            return
        self.position, self.position_at = max(0.0, float(position)), time.time()
        self._save_resume(every=RESUME_SAVE_EVERY)
        began = playing and self._waiting
        if playing:
            self._waiting = False
        if playing != self.playing or began:
            self.playing = playing
            self._changed()
        else:
            self._moved()

    # ---- internals -----------------------------------------------------------
    def _start(self, i: int, autoplay: bool = True, at: float | None = None) -> None:
        self._save_resume()  # leaving a long track: remember where
        self.index = i
        self._loop = None
        self.once = None
        self.position, self.position_at = (self.trim(self.current) or {}).get("start", 0.0), time.time()
        self.playing = autoplay and self.output is not None
        resumed = self._resume_position() if at is None else None
        if at is not None:
            self.position = max(0.0, at)
        if resumed:
            self.position = resumed
        self._waiting = bool(self.playing and self.current and not self.here(self.current))
        self._changed({"resumed": resumed} if resumed else None)
        if self.current and self.on_track_start:
            self.on_track_start(self.current)
        self._announce_upcoming()

    # ---- picking up long tracks where you left off --------------------------------
    def _is_long(self, t: Track | None) -> bool:
        return bool(t and (t.spoken or t.duration and t.duration >= LONG_TRACK))

    @staticmethod
    def _nearly(t: Track) -> float:
        """From here on it counts as finished. A book's files follow each other, so only the very end does."""
        return (t.duration or math.inf) - (5 if t.spoken and t.source == "local" else RESUME_TAIL)

    def _resume_position(self) -> float | None:
        t = self.current
        if not self._is_long(t) or not self.resume_lookup:
            return None
        try:
            pos = self.resume_lookup(t.id)
        except Exception:
            return None
        if pos is None or pos < RESUME_MIN or pos > self._nearly(t):
            return None
        return round(float(pos), 1)

    def _save_resume(self, finished: bool = False, every: float = 0) -> None:
        """Remember where we are in a long track (or forget it once it's finished)."""
        t = self.current
        if not self._is_long(t) or not self.on_resume_point:
            return
        now = time.time()
        if every and self._resume_saved and self._resume_saved[0] == t.id and now - self._resume_saved[1] < every:
            return
        pos = self.live_position()
        done = finished or pos > self._nearly(t)
        try:
            if t.spoken and self.on_spoken and (done or pos >= 1):
                self.on_spoken(t, round(pos, 1), done)
            self.on_resume_point(t.id, None if done else (round(pos, 1) if pos >= RESUME_MIN else None))
        except Exception:
            pass
        self._resume_saved = (t.id, now)

    def _announce_upcoming(self) -> None:
        """Get the next two songs ready, so skipping (even twice) starts right away."""
        self._ask_autoplay()
        if not self.on_upcoming:
            return
        for i in (self.index + 1, self.index + 2):
            if 0 <= i < len(self.queue) and self.queue[i].id != (self.current.id if self.current else None):
                self.on_upcoming(self.queue[i])

    def _freeze(self, playing: bool) -> None:
        """Pin the live position before changing play state."""
        self.position, self.position_at = self.live_position(), time.time()
        self.playing = playing

    def _changed(self, extra: dict | None = None) -> None:
        self.version += 1
        now = (self._play_gen, self.current.id if self.current else None, self.playing)
        if now != self._was:
            self._was, self._turned = now, self.version
        key = hash((tuple(t.id for t in self.queue), tuple(self._suggested.items())))  # quick even for thousands of songs
        queue_changed = key != self._queue_key
        if queue_changed:
            self._queue_key = key
            self.queue_rev += 1
            self.unwritten = bool(self.queue) and (self.unwritten or self.private)
        msg = {"type": "state", "state": self.snapshot(with_queue=queue_changed)}
        if extra:
            msg.update(extra)
        self._broadcast(msg)
        if self.on_keep:
            self.on_keep(True)
        if self.on_change:
            try:
                self.on_change(extra or {})
            except Exception:
                pass

    def _broadcast(self, msg: dict) -> None:
        for c in [*self.clients.values(), *self.watchers.values()]:
            self._send(c, msg)

    @staticmethod
    def _send(c: Client, msg: dict) -> None:
        try:
            c.queue.put_nowait(msg)
        except asyncio.QueueFull:
            pass  # a stuck client misses updates; the next full state catches it up


# ---- remembered between runs ----------------------------------------------------
PREFS_FILE = "player.json"


def load_prefs(data_dir: Path) -> dict:
    """Player settings that outlive a restart (shuffle and crossfade)."""
    try:
        d = json.loads((Path(data_dir) / PREFS_FILE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def crossfade_pref(prefs: dict) -> float:
    """The saved crossfade, or 0 (off) when it's missing or makes no sense."""
    try:
        v = float(prefs.get("crossfade", 0) or 0)
    except (TypeError, ValueError):
        return 0.0
    return round(v, 1) if 0 <= v <= CROSSFADE_MAX else 0.0


def rescale_volumes(data_dir: Path) -> None:
    """Once: the slider got a curve (web/js/loudness.js). What you had saved moves along, so it's as loud as before."""
    if load_prefs(data_dir).get("volume_scale") == 2:
        return
    def moved(v):
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1
        return round(v ** 0.5, 3) if ok else v
    prefs = load_prefs(data_dir)
    alarm = Path(data_dir) / "alarm.json"
    try:
        a = json.loads(alarm.read_text(encoding="utf-8"))
        if "volume" in a:
            alarm.write_text(json.dumps({**a, "volume": moved(a["volume"])}), encoding="utf-8")
    except (OSError, ValueError, TypeError):
        pass
    save_prefs(data_dir, {"volume_scale": 2, **({"volume": moved(prefs["volume"])} if "volume" in prefs else {})})


def volume_pref(prefs: dict) -> float:
    """The volume you left it at, or 80% the first time."""
    v = prefs.get("volume")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 else 0.8


def speed_pref(prefs: dict) -> float:
    v = prefs.get("speed_long")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and SPEED_MIN <= v <= SPEED_MAX else 1.0


def normalize_pref(prefs: dict) -> str:
    """The saved "even out volume" level. On (normal) unless it was turned off or changed."""
    v = prefs.get("normalize")
    return v if v in NORMALIZE_LEVELS else "normal"


def save_prefs(data_dir: Path, changes: dict) -> None:
    path = Path(data_dir) / PREFS_FILE
    prefs = {**load_prefs(data_dir), **changes}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(prefs), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass  # not worth breaking playback over
