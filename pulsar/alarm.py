"""Alarm clock: wake up to your music (Settings > Alarm).

At the set time, on the days you pick, Pulsar starts playing Liked Songs or a playlist
(shuffled) on the device that's the speaker, starting quiet and rising to your volume over a
couple of minutes. The PC has to be on with Pulsar open (closing the window keeps it running
in the tray). It's the opposite of the sleep timer.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import random
import re
from pathlib import Path
from typing import Callable

from . import shape

log = logging.getLogger("pulsar.alarm")

FILE = "alarm.json"
TICK = 15                # seconds between looks at the clock
GRACE = 10 * 60          # an alarm missed by up to this long (PC was asleep) still goes off
START_VOLUME = 0.18
RISE_STEPS = 24
DEFAULT = {"on": False, "time": "07:30", "days": [0, 1, 2, 3, 4], "source": "liked", "volume": 0.75, "rise_minutes": 2, "by_day": {}, "snooze_minutes": 9, "light": False, "show": False}
DAWN = 20               # minutes before the alarm that the wake-up light starts
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def clean(raw: dict | None) -> dict:
    """Settings that make sense, whatever came in."""
    a = {**DEFAULT, **(raw or {})}
    out = dict(DEFAULT)
    out["on"] = bool(a.get("on"))
    out["time"] = a["time"] if isinstance(a.get("time"), str) and TIME_RE.match(a["time"]) else DEFAULT["time"]
    out["light"] = bool(a.get("light"))
    out["show"] = bool(a.get("show"))
    days = a.get("days")
    out["days"] = sorted({int(d) for d in days if str(d).isdigit() and 0 <= int(d) <= 6}) if isinstance(days, list) else DEFAULT["days"]
    src = a.get("source")
    out["source"] = src if isinstance(src, str) and (src == "liked" or src.startswith("playlist:")) else "liked"
    try:
        out["volume"] = min(1.0, max(0.05, float(a.get("volume"))))
    except (TypeError, ValueError):
        pass
    try:
        out["rise_minutes"] = min(30.0, max(0.0, float(a.get("rise_minutes"))))
    except (TypeError, ValueError):
        pass
    try:
        out["snooze_minutes"] = min(60, max(1, int(a.get("snooze_minutes"))))
    except (TypeError, ValueError):
        pass
    by = a.get("by_day") if isinstance(a.get("by_day"), dict) else {}
    out["by_day"] = {d: s for d, s in by.items() if d in "0123456" and len(d) == 1 and isinstance(s, str) and (s == "liked" or s.startswith("playlist:"))}
    if "last_fired" in a and isinstance(a["last_fired"], str):
        out["last_fired"] = a["last_fired"]
    return out


def due(alarm: dict, now: dt.datetime) -> bool:
    """Should the alarm go off now? Once per day, on its days (Monday = 0), from its time
    until GRACE later."""
    if not alarm.get("on") or now.weekday() not in alarm.get("days", []):
        return False
    h, m = (int(x) for x in alarm["time"].split(":"))
    at = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if not (at <= now < at + dt.timedelta(seconds=GRACE)):
        return False
    return alarm.get("last_fired") != now.date().isoformat()


def next_time(alarm: dict, now: dt.datetime) -> dt.datetime | None:
    """When it goes off next (for Settings), or None when it's off or has no days."""
    if not alarm.get("on") or not alarm.get("days"):
        return None
    h, m = (int(x) for x in alarm["time"].split(":"))
    for ahead in range(8):
        day = now + dt.timedelta(days=ahead)
        at = day.replace(hour=h, minute=m, second=0, microsecond=0)
        if day.weekday() in alarm["days"] and at > now and not (ahead == 0 and alarm.get("last_fired") == now.date().isoformat()):
            return at
    return None


class Alarm:
    def __init__(self, data_dir: Path, player, db, clock: Callable[[], dt.datetime] = dt.datetime.now):
        self.path = Path(data_dir) / FILE
        self.player = player
        self.db = db
        self.clock = clock
        self.settings = self.load()
        self._rise: asyncio.Task | None = None
        self.ringing: dt.datetime | None = None        # since when
        self.again_at: dt.datetime | None = None       # snoozed until
        self.morning = None                            # day.py: async (songs) -> (songs with something said between them, source)
        self.lights = lambda: None                     # people.py: the lights in this home

    def load(self) -> dict:
        try:
            return clean(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return clean(None)

    def save(self, changes: dict) -> dict:
        keep = {"last_fired": self.settings["last_fired"]} if "last_fired" in self.settings else {}
        self.settings = clean({**self.settings, **changes, **keep})
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.settings), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass
        return self.status()

    def status(self) -> dict:
        nxt = next_time(self.settings, self.clock())
        return {**{k: v for k, v in self.settings.items() if k != "last_fired"},
                "next": nxt.isoformat(timespec="minutes") if nxt else None, "ringing": bool(self.ringing),
                "again_at": self.again_at.isoformat(timespec="minutes") if self.again_at else None}

    def _tell(self) -> None:
        self.player._broadcast({"type": "alarm", "ringing": bool(self.ringing), "snooze": self.settings["snooze_minutes"],
                                "again_at": self.again_at.isoformat(timespec="minutes") if self.again_at else None})

    def snooze(self) -> bool:
        if not self.ringing:
            return False
        self._hush()
        self.player.pause()
        self.ringing, self.again_at = None, self.clock() + dt.timedelta(minutes=self.settings["snooze_minutes"])
        self._tell()
        return True

    def done(self) -> None:
        """You're up: the volume goes to where it was heading and nothing goes off again today."""
        rising = self._rise and not self._rise.done()
        self._hush()
        if self.ringing and rising:
            self.player.set_volume(self.settings["volume"])
        self.ringing = self.again_at = None
        if lights := self.lights():
            lights.dawn_over()
        self._tell()

    def _hush(self) -> None:
        if self._rise and not self._rise.done():
            self._rise.cancel()

    def tracks(self) -> list:
        src = self.settings["by_day"].get(str(self.clock().weekday())) or self.settings["source"]
        if src.startswith("playlist:"):
            p = shape.whole(self.db, src.split(":", 1)[1])
            return list(p["tracks"]) if p else []
        return self.db.likes()

    async def fire(self, test: bool = False) -> bool:
        """Start the music now, quiet at first and rising. False when there's nothing to play
        or no device to play it on. test: Try it now (doesn't count as today's alarm)."""
        if not test:
            self.settings["last_fired"] = self.clock().date().isoformat()
            self.save({})
        self.again_at = None
        tracks = self.tracks()
        if not tracks:
            log.info("Alarm: nothing to play")
            return False
        if not self.player.clients:
            log.info("Alarm: no device is open to play on")
            return False
        target = self.settings["volume"]
        rise = self.settings["rise_minutes"] * 60
        self.player.set_volume(START_VOLUME if rise > 0 else target)
        tracks = list(tracks)
        random.shuffle(tracks)
        more = {}
        if self.settings["show"] and self.morning and not self.ringing:
            try:
                tracks, more["source"] = await self.morning(tracks, rise > 0)
                more["shuffle"] = False  # the words belong to an order
            except Exception as e:  # waking you up matters more
                log.warning("The morning show: %s", e)
        self.player.play(tracks, start=0, **more)
        log.info("Alarm: playing %d songs", len(tracks))
        self.ringing = self.clock()
        self._tell()
        if rise > 0:
            if self._rise and not self._rise.done():
                self._rise.cancel()
            self._rise = asyncio.get_running_loop().create_task(self._raise(target, rise))
        return True

    async def _raise(self, target: float, seconds: float) -> None:
        for step in range(1, RISE_STEPS + 1):
            await asyncio.sleep(seconds / RISE_STEPS)
            if not self.player.playing:
                return  # you paused it: you're up
            self.player.set_volume(START_VOLUME + (target - START_VOLUME) * step / RISE_STEPS)

    async def dawn(self) -> None:
        """The lights come up over the last twenty minutes before the alarm."""
        lights, now = self.lights(), self.clock()
        if not lights or not self.settings["light"]:
            return
        nxt = next_time(self.settings, now)
        left = (nxt - now).total_seconds() / 60 if nxt else None
        if left is not None and left <= DAWN:
            await lights.sunrise(1 - left / DAWN)
        elif self.ringing:
            await lights.sunrise(1)

    async def background(self) -> None:
        while True:
            try:
                try:
                    await self.dawn()
                except Exception as e:
                    log.info("The wake-up light: %s", e)
                if due(self.settings, self.clock()):
                    await self.fire()
                elif self.again_at and self.clock() >= self.again_at:
                    await self.fire(test=True)
                elif self.ringing and self.clock() - self.ringing > dt.timedelta(minutes=30):
                    self.done()  # nobody's asking anymore
            except Exception as e:
                log.warning("Alarm check failed: %s", e)
            await asyncio.sleep(TICK)
