"""Follow artists and hear about their new releases (like Spotify's Follow and What's New).

Following an artist remembers every album and single YouTube Music already lists for them.
Every few hours Pulsar looks again; anything that wasn't there before is a new release:
it shows up in What's new (the bell), on Home, and as a message on every open device.

YouTube Music only says which year a release came out, not the day, so "new" means "showed up
since you followed". Something from years ago that YouTube only now lists isn't counted.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable

log = logging.getLogger("pulsar.releases")

CHECK_EVERY = 6 * 3600      # seconds between looks at every followed artist
FIRST_CHECK_AFTER = 90      # after Pulsar starts, so it doesn't slow down opening
BETWEEN_ARTISTS = 2.0       # be gentle with YouTube Music
RECENT_YEARS = 1            # a "new" find older than last year is an old release YouTube just listed


class Releases:
    def __init__(self, db, youtube, on_new: Callable[[list[dict]], None] | None = None,
                 clock: Callable[[], float] = time.time):
        self.db = db
        self.youtube = youtube
        self.on_new = on_new
        self.clock = clock
        self.checking = False
        self.last_check: float | None = None

    def follow(self, artist_id: str, name: str, cover: str | None) -> None:
        self.db.follow_artist(artist_id, name, cover)

    def unfollow(self, artist_id: str) -> bool:
        return self.db.unfollow_artist(artist_id)

    async def check_artist(self, artist: dict) -> list[dict]:
        """Look at one artist's albums and singles. Returns what's new since the last look."""
        a = await self.youtube.artist(artist["artist_id"])
        first_look = artist.get("checked_at") is None
        known = self.db.known_releases(artist["artist_id"])
        this_year = int(time.strftime("%Y", time.localtime(self.clock())))
        rows = []
        for kind, cards in (("Album", a.get("albums") or []), ("Single", a.get("singles") or [])):
            for c in cards:
                bid = c.get("id")
                if not bid or bid in known or c.get("type") != "album":
                    continue
                year = str(c.get("year") or "").strip()
                recent = not year.isdigit() or int(year) >= this_year - RECENT_YEARS
                is_new = not first_look and recent
                rows.append({"browse_id": bid, "artist_id": artist["artist_id"], "artist": a.get("name") or artist["name"],
                             "title": c.get("title") or "", "kind": kind, "year": year or None, "cover": c.get("cover"),
                             "is_new": int(is_new), "seen": int(not is_new), "found_at": self.clock()})
                known.add(bid)
        if rows:
            self.db.add_releases(rows)
        if a.get("name") or a.get("cover"):  # keep the name and picture fresh
            self.db.follow_artist(artist["artist_id"], a.get("name") or artist["name"], a.get("cover") or artist.get("cover"))
        self.db.mark_artist_checked(artist["artist_id"])
        return [r for r in rows if r["is_new"]]

    async def check_all(self) -> list[dict]:
        if self.checking:
            return []
        self.checking = True
        found: list[dict] = []
        try:
            for i, artist in enumerate(self.db.followed_artists()):
                if i:
                    await asyncio.sleep(BETWEEN_ARTISTS)
                try:
                    found += await self.check_artist(artist)
                except Exception as e:  # one artist failing doesn't stop the rest
                    log.info("Couldn't check %s for new releases: %s", artist.get("name"), e)
        finally:
            self.checking = False
            self.last_check = self.clock()
        if found:
            log.info("New releases: %s", ", ".join(f"{r['artist']} - {r['title']}" for r in found))
            if self.on_new:
                try:
                    self.on_new(found)
                except Exception:
                    pass
        return found

    async def background(self) -> None:
        await asyncio.sleep(FIRST_CHECK_AFTER)
        while True:
            try:
                await self.check_all()
            except Exception as e:
                log.warning("Release check failed: %s", e)
            await asyncio.sleep(CHECK_EVERY)
