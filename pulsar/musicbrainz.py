"""MusicBrainz, the open music encyclopedia: which label put an album out, and who made a song.

It's free, needs no account, and asks for one question a second and a program name with each one.
Answers are remembered, because they hardly ever change.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time

from . import __version__

log = logging.getLogger("pulsar.musicbrainz")

API = "https://musicbrainz.org/ws/2/"
AGENT = f"Pulsar/{__version__} (https://github.com/Muzell0/Pulsar)"
KEEP = 24 * 3600


class MusicBrainzError(Exception):
    pass


def quoted(s: str) -> str:
    """Text as one exact phrase in a search."""
    return '"' + re.sub(r'(["\\])', r"\\\1", s) + '"'


def plain(title: str) -> str:
    """A title without (feat. ...), [Remastered] and the like, which MusicBrainz files under the bare name."""
    return re.sub(r"\s*[\(\[](?:feat|ft|with|remaster|deluxe|expanded|official|bonus|explicit).*?[\)\]]|\s+-\s+.*remaster.*$|\s+(?:feat|ft)\. .*$",
                  "", title, flags=re.I).strip() or title


class MusicBrainz:
    def __init__(self, http_getter):
        self.http = http_getter
        self._gate = asyncio.Lock()
        self._last = 0.0
        self._kept: dict[tuple, tuple[float, dict]] = {}

    async def get(self, path: str, **params) -> dict:
        key = (path, *sorted(params.items()))
        if (hit := self._kept.get(key)) and time.time() - hit[0] < KEEP:
            return hit[1]
        async with self._gate:
            for again in (1.5, 3, None):
                await asyncio.sleep(max(0.0, 1.05 - (time.monotonic() - self._last)))
                self._last = time.monotonic()
                try:
                    r = await self.http().get(API + path, params={**params, "fmt": "json"}, headers={"User-Agent": AGENT}, timeout=15)
                except Exception as e:
                    log.info("MusicBrainz: %s", e)
                    raise MusicBrainzError("MusicBrainz didn't answer. Try again in a moment.")
                if r.status_code == 503 and again:  # asked too quickly
                    await asyncio.sleep(again)
                    continue
                break
        if r.status_code != 200:
            raise MusicBrainzError("MusicBrainz couldn't answer that right now.")
        if len(self._kept) > 500:
            self._kept.pop(next(iter(self._kept)))
        d = r.json()
        self._kept[key] = (time.time(), d)
        return d
