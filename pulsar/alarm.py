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

log = logging.getLogger("pulsar.alarm")

FILE = "alarm.json"
TICK = 15                # seconds between looks at the clock
GRACE = 10 * 60          # an alarm missed by up to this long (PC was asleep) still goes off
START_VOLUME = 0.05
RISE_STEPS = 24
DEFAULT = {"on": False, "time": "07:30", "days": [0, 1, 2, 3, 4], "source": "liked", "volume": 0.6, "rise_minutes": 2}
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def clean(raw: dict | None) -> dict:
    """Settings that make sense, whatever came in."""
    a = {**DEFAULT, **(raw or {})}
    out = dict(DEFAULT)
    out["on"] = bool(a.get("on"))
    out["time"] = a["time"] if isinstance(a.get("time"), str) and TIME_RE.match(a["time"]) else DEFAULT["time"]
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
                "next": nxt.isoformat(timespec="minutes") if nxt else None}

    def tracks(self) -> list:
        src = self.settings["source"]
        if src.startswith("playlist:"):
            p = self.db.playlist(src.split(":", 1)[1])
            return list(p["tracks"]) if p else []
        return self.db.likes()

    async def fire(self, test: bool = False) -> bool:
        """Start the music now, quiet at first and rising. False when there's nothing to play
        or no device to play it on. test: Try it now (doesn't count as today's alarm)."""
        if not test:
            self.settings["last_fired"] = self.clock().date().isoformat()
            self.save({})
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
        self.player.play(tracks, start=0)
        log.info("Alarm: playing %d songs", len(tracks))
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

    async def background(self) -> None:
        while True:
            try:
                if due(self.settings, self.clock()):
                    await self.fire()
            except Exception as e:
                log.warning("Alarm check failed: %s", e)
            await asyncio.sleep(TICK)
