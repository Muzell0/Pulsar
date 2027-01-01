"""How Pulsar is doing over time: one small sample a minute, kept for a day, for the lines on Settings > Debugging > Speed.

A sample is [when, memory of the program (MB), memory of its window (MB), processor (%), longest wait (ms)]. The window's
memory takes looking at every process on the PC, so that's asked every five minutes and is None in between.
"""
from __future__ import annotations

import asyncio
import collections
import json
import os
import time

from . import memory

EVERY, WINDOW_EVERY, SAVE_EVERY = 60, 5, 15
KEEP = 24 * 60


class Pulse:
    def __init__(self, trace, size, clock=time.time, work=time.process_time):
        """size(): the program's memory in MB, or None where it can't be read."""
        self.trace, self.size, self.clock, self.work = trace, size, clock, work
        self.samples: collections.deque = collections.deque(maxlen=KEEP)
        self._worked, self._at, self._n = work(), time.monotonic(), 0

    @property
    def file(self):
        return self.trace.folder / "pulse.json"

    def load(self) -> None:
        """The day goes on after a restart, with a gap where Pulsar was closed."""
        try:
            old = json.loads(self.file.read_text(encoding="utf-8"))
            rows = [[float(r[0]), *(None if v is None else float(v) for v in r[1:5])] for r in old if r[0] > self.clock() - 86400 and len(r) == 5]
        except (OSError, ValueError, TypeError, IndexError):
            return
        self.samples.extendleft(reversed(rows[-KEEP + len(self.samples):]))

    def save(self) -> None:
        try:
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(list(self.samples)), encoding="utf-8")
            tmp.replace(self.file)
        except OSError:
            pass

    def sample(self, window: float | None = None) -> list:
        now, worked = time.monotonic(), self.work()
        share = (worked - self._worked) / max(now - self._at, .001) / (os.cpu_count() or 1) * 100
        self._worked, self._at = worked, now
        late, self.trace.late = self.trace.late, 0.0
        s = [round(self.clock()), self.size(), window, round(min(share, 100), 1), round(late * 1000)]
        self.samples.append(s)
        return s

    async def background(self) -> None:
        self.load()
        while True:
            await asyncio.sleep(EVERY)
            window = None
            if self._n % WINDOW_EVERY == 0:
                window = (await asyncio.to_thread(memory.used) or {}).get("window") or None
            self._n += 1
            self.sample(window)
            if self._n % SAVE_EVERY == 0:
                await asyncio.to_thread(self.save)

    def rows(self, most: int = 288) -> list[list]:
        """Few enough to draw: each is the highest of its few minutes, so a spike doesn't disappear."""
        rows = [s for s in self.samples if s[0] > self.clock() - 86400]
        step = -(-len(rows) // most) or 1
        high = lambda part, i: max((s[i] for s in part if s[i] is not None), default=None)  # noqa: E731
        return [[part[-1][0], *(high(part, i) for i in range(1, 5))] for k in range(0, len(rows), step) if (part := rows[k:k + step])]

    def summary(self) -> str:
        rows = self.rows()
        if len(rows) < 2:
            return ""
        col = lambda i: [s[i] for s in rows if s[i] is not None]  # noqa: E731
        says = lambda v, unit: f"{v[0]:.0f} to {v[-1]:.0f} {unit}, highest {max(v):.0f}" if v else "not known"  # noqa: E731
        cpu, late = sorted(col(3)), col(4)
        hours = (rows[-1][0] - rows[0][0]) / 3600
        return (f"over {hours:.1f} h: memory of the program {says(col(1), 'MB')}; of its window {says(col(2), 'MB')}; "
                f"processor usually {cpu[len(cpu) // 2]:.0f}%, highest {cpu[-1]:.0f}%; longest wait {max(late):.0f} ms")
