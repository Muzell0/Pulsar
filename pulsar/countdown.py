"""The midnight countdown: one moment of one song, landing at exactly the time you picked."""
from __future__ import annotations

import asyncio
import logging
import time

from .models import Track

log = logging.getLogger("pulsar.countdown")

OFF_BY = 0.07    # closer than this is on time
TRIES = 4
GONE = 5         # seconds after the moment that it still counts


class Countdown:
    def __init__(self, player, clock=time.time, sleep=asyncio.sleep):
        self.player, self.clock, self.sleep = player, clock, sleep
        self.on: dict | None = None
        self._task: asyncio.Task | None = None

    def status(self) -> dict | None:
        if not self.on:
            return None
        return {"track": self.on["track"].model_dump(), "moment": self.on["moment"], "at": self.on["at"], "starts": self.on["at"] - self.on["moment"], "now": self.clock()}

    def _tell(self) -> None:
        self.player._broadcast({"type": "countdown", "countdown": self.status()})

    def set(self, track: Track, moment: float, at: float) -> dict:
        self.cancel(tell=False)
        self.on = {"track": track, "moment": max(0.0, moment), "at": at}
        self._task = asyncio.get_running_loop().create_task(self._run())
        self._tell()
        return self.status()

    def cancel(self, tell: bool = True) -> None:
        if self._task:
            self._task.cancel()
        self._task = None
        if self.on:
            self.on = None
            if tell:
                self._tell()

    def _missed(self) -> None:
        """The PC slept right through it. Nothing starts hours late."""
        log.info("The countdown's moment passed while this PC was asleep")
        self.on, self._task = None, None
        self.player._broadcast({"type": "countdown", "countdown": None, "missed": True})

    async def _run(self) -> None:
        s, p = self.on, self.player
        try:
            while (left := s["at"] - s["moment"] - self.clock()) > 0:
                await self.sleep(min(left, 5))
            if self.clock() > s["at"]:
                return self._missed()
            p.play([s["track"]], start=0, at=max(0.0, s["moment"] - (s["at"] - self.clock())))
            if p.speed_song != 1:
                p.set_speed(1)
            early, tries = 0.0, 0
            while (left := s["at"] - self.clock()) > 2.5 and tries < TRIES:  # songs take a moment to start: line it up for real
                await self.sleep(min(2.0, left - 2))
                if not p.current or p.current.id != s["track"].id or not p.playing:
                    break
                off = p.live_position() - (s["moment"] - (s["at"] - self.clock()))
                if abs(off) > OFF_BY:
                    tries += 1
                    early -= off  # what jumping costs too, once it's been measured
                    p.seek(max(0.0, s["moment"] - (s["at"] - self.clock()) + early))
            while (left := s["at"] - self.clock()) > 0:
                await self.sleep(min(left, 1))
            if left < -GONE:
                return self._missed()
            self.player._broadcast({"type": "countdown", "countdown": None, "now": True})
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("The countdown stopped: %s", e)
        self.on, self._task = None, None
        self._tell()
