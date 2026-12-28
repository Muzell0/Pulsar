"""Shuffle that feels shuffled.

Pure luck puts the same artist three times in a row all the time, and people hear that as broken. Here
each artist's songs are laid out evenly over the whole queue with some luck in where they start and how
far each one strays, and inside an artist the albums are spread the same way.
"""
from __future__ import annotations

import random

from .models import Track

LOOK = 60  # how far ahead to look for a song to swap in


def _artist(t: Track) -> str:
    return (t.artists[0] if t.artists else t.id).casefold()


def _album(t: Track) -> str:
    return (t.album or t.id).casefold()


def _lay(places: list[int], tracks: list[Track], keys: tuple) -> list[int]:
    if not keys or len(places) < 3:
        random.shuffle(places)
        return places
    groups: dict[str, list[int]] = {}
    for p in places:
        groups.setdefault(keys[0](tracks[p]), []).append(p)
    if len(groups) == 1:
        return _lay(places, tracks, keys[1:])
    at: list[tuple[float, int]] = []
    for g in groups.values():
        step = 1 / len(g)
        start = random.random() * step
        at += [(start + step * (i + random.uniform(-0.2, 0.2)), p) for i, p in enumerate(_lay(g, tracks, keys[1:]))]
    random.shuffle(at)
    at.sort(key=lambda x: x[0])
    return [p for _, p in at]


def spread(tracks: list[Track], after: Track | None = None) -> list[int]:
    """The order to play these in (places in `tracks`). after: the song right before them."""
    out = _lay(list(range(len(tracks))), tracks, (_artist, _album))
    last = _artist(after) if after else None
    for i, p in enumerate(out):
        if _artist(tracks[p]) == last:  # two in a row after all: the next one by someone else goes first
            j = next((j for j in range(i + 1, min(len(out), i + LOOK)) if _artist(tracks[out[j]]) != last), None)
            if j is not None:
                out[i], out[j] = out[j], out[i]
        last = _artist(tracks[out[i]])
    return out
