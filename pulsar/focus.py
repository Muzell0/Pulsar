"""The focus timer: a stretch of music without words, then one break song you love, then back to it."""
from __future__ import annotations

import asyncio
import logging
import random
import time

log = logging.getLogger("pulsar.focus")

QUERIES = ("lofi beats instrumental", "ambient focus instrumental", "calm piano instrumental", "study beats no lyrics")
TICK = 1.0
BREAK_MAX = 7 * 60  # a break song longer than this isn't a break


class Focus:
    def __init__(self, player, db_getter, youtube, clock=time.monotonic):
        self.player, self.db, self.youtube, self.clock = player, db_getter, youtube, clock
        self.on: dict | None = None
        self._task: asyncio.Task | None = None

    def status(self) -> dict | None:
        if not self.on:
            return None
        return {"part": self.on["part"], "round": self.on["round"], "minutes": self.on["minutes"],
                "left": max(0, round(self.on["ends"] - self.clock())) if self.on["part"] == "focus" else None}

    def _tell(self) -> None:
        self.player._broadcast({"type": "focus", "focus": self.status()})

    async def music(self, source: str) -> list:
        """What plays while you focus: "instrumental" from YouTube Music, or one of your playlists."""
        if source.startswith("playlist:"):
            p = self.db().playlist(source.split(":", 1)[1])
            return list(p["tracks"]) if p else []
        found = await asyncio.gather(*(self.youtube.search(q, limit=20) for q in QUERIES), return_exceptions=True)
        good = [x for x in found if not isinstance(x, BaseException)]
        if not good:
            raise found[0]
        return list({t.id: t for x in good for t in x if (t.duration or 0) < 1200}.values())

    def _break_song(self):
        likes = [t for t in self.db().likes() if not t.duration or t.duration <= BREAK_MAX]
        return random.choice(likes) if likes else None

    async def start(self, minutes: float, source: str, requester: str | None = None) -> dict:
        tracks = await self.music(source)
        if not tracks:
            raise ValueError("Nothing to play. Pick a playlist with songs in it.")
        self.stop(tell=False)
        random.shuffle(tracks)
        self.player.play(tracks, start=0, requester=requester)
        self.on = {"part": "focus", "round": 1, "minutes": minutes, "ends": self.clock() + minutes * 60,
                   "gen": self.player._play_gen, "tracks": tracks, "break": None}
        self._task = asyncio.get_running_loop().create_task(self._run())
        self._tell()
        return self.status()

    def stop(self, tell: bool = True) -> None:
        if self._task and self._task is not asyncio.current_task():
            self._task.cancel()
        self._task = None
        if self.on:
            self.on = None
            if tell:
                self._tell()

    def step(self) -> None:
        """Called every second."""
        s, p = self.on, self.player
        if p._play_gen != s["gen"]:  # you put on something else: that's the end of it
            return self.stop()
        if s["part"] == "focus":
            if not p.playing:
                s["ends"] += TICK  # paused time doesn't count
                return
            if len(p.queue) - p.index < 3:
                p.add(random.sample(s["tracks"], len(s["tracks"])))
            if self.clock() >= s["ends"]:
                song = self._break_song()
                if not song:
                    s.update(ends=self.clock() + s["minutes"] * 60, round=s["round"] + 1)
                    return self._tell()
                p.play_next([song])
                p.next()
                s.update({"part": "break", "break": song.id})
                self._tell()
        elif not p.current or p.current.id != s["break"]:
            s.update({"part": "focus", "break": None, "round": s["round"] + 1, "ends": self.clock() + s["minutes"] * 60})
            self._tell()

    async def _run(self) -> None:
        while self.on:
            before = self.clock()
            await asyncio.sleep(TICK)
            if self.on and (gap := self.clock() - before) > 60:  # the PC slept: that wasn't focus time
                self.on["ends"] += gap
                self._tell()
            if self.on:
                try:
                    self.step()
                except Exception as e:
                    log.warning("Focus timer: %s", e)
                    self.stop()
