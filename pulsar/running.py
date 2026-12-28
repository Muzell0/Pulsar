"""Running mode: songs with as many beats as your steps, each sped up or slowed down a hair so every beat lands on a
step. And the songs for workout intervals: the hardest-hitting ones you have."""
from __future__ import annotations

import random

from .models import Track

HREF = "#/run"
NUDGE, FAR = 0.07, 0.13   # how much a song's speed may change: hard to hear, and still fine


def match(bpm: float | None, steps: float, most: float = NUDGE) -> float | None:
    """The speed that puts a song's beat on your steps, or None. Half and double time count: a 85 beat song has two
    steps to a beat at 170."""
    if not bpm or bpm < 40:
        return None
    best = min((steps / (bpm * k) for k in (0.5, 1, 2)), key=lambda s: abs(s - 1))
    return round(best, 3) if abs(best - 1) <= most else None


def pick(tracks: list[Track], sounds: dict[str, dict], steps: float, seconds: float, lasts, warm: bool = True) -> tuple[list[Track], dict[str, float]]:
    """Songs for the run and the speed for each. It starts easier and ends on the ones with the most energy."""
    for most in (NUDGE, FAR):
        fits = {t.id: (t, s) for t in tracks if 60 <= lasts(t) <= 600 and (s := match((sounds.get(t.id) or {}).get("bpm"), steps, most))}
        if len(fits) >= 12:
            break
    songs = [t for t, _ in fits.values()]
    random.shuffle(songs)
    out, total = [], 0.0
    for t in sorted(songs, key=lambda t: -(sounds[t.id].get("energy") or 0) + random.uniform(0, 0.35)):
        if total >= seconds:
            break
        out.append(t)
        total += lasts(t) / fits[t.id][1]
    if warm:
        out.sort(key=lambda t: (sounds[t.id].get("energy") or 0) + random.uniform(0, 0.15))
    return out, {t.id: fits[t.id][1] for t in out}


class Run:
    """Keeps each song at its own speed while the run's list plays, and gives your own speed back after."""

    def __init__(self, player):
        self.player = player
        self.speeds: dict[str, float] = {}
        self._was: float | None = None
        self.steps = 0

    def start(self, speeds: dict[str, float], steps: int) -> None:
        self.speeds, self.steps = speeds, steps

    def heard(self, t: Track) -> None:
        p = self.player
        mine = self.speeds and p._source and (p._source[0] or {}).get("href") == HREF
        if mine:
            if self._was is None:
                self._was = p.speed_song
            want = self.speeds.get(t.id, 1.0)
        elif self._was is not None:
            want, self._was, self.speeds, self.steps = self._was, None, {}, 0
        else:
            return
        if p.speed_song != round(want, 2) and not p._is_long(t):
            p.set_speed(want)
