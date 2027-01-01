"""Sends what you play to Last.fm and ListenBrainz, for the profile that's playing.

A song counts the way Last.fm counts it: it's 30 seconds or longer, and you heard half of it or 4 minutes.
Plays wait in the profile's database until each site has taken them, so nothing is lost offline.
Last.fm needs a free key and secret of your own (Pulsar's code is public, so it can't come with them).
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from collections import deque

from . import __version__
from .db import COUNTS

log = logging.getLogger("pulsar.scrobble")

LASTFM = "https://ws.audioscrobbler.com/2.0/"
BRAINZ = "https://api.listenbrainz.org/1/"
LONG, HALF, ENOUGH = 30, 0.5, 240
TICK = 5
KEEP = 5000          # plays that wait for a site that's down
NAMES = {"lastfm": "Last.fm", "listenbrainz": "ListenBrainz"}


class ScrobbleError(Exception):
    pass


class NotNow(Exception):
    """The site is down or busy: the plays wait."""


def signature(params: dict, secret: str) -> str:
    """Last.fm's proof that a question is really from you."""
    return hashlib.md5(("".join(f"{k}{params[k]}" for k in sorted(params) if k != "format") + secret).encode()).hexdigest()


def play_of(track, at: float) -> dict:
    return {"at": int(at), "title": track.title, "artist": (track.artists or [""])[0], "artists": track.artists[:5], "album": track.album or "",
            "seconds": int(track.duration or 0), "url": track.url or "", "source": track.source}


class Scrobbler:
    def __init__(self, player, past, http, on_play=None):
        self.player, self.past, self.http = player, past, http   # past: per profile, http: () -> client
        self.on_play = on_play                                  # a song was on long enough to count as a play here
        self._now: dict | None = None                            # {play, heard, done, id}
        self._told: deque = deque(maxlen=4)
        self._wait = 0.0
        self.error: dict[str, str] = {}
        self._going = asyncio.Lock()

    # ---- settings ----
    def _set(self) -> dict:
        return self.past.get("scrobble", {}) or {}

    def status(self) -> dict:
        s, waiting = self._set(), self.past.get("scrobble_waiting", []) or []
        return {"sites": [{"id": k, "name": n, "user": (s.get(k) or {}).get("user"), "on": bool((s.get(k) or {}).get("user")), "error": self.error.get(k),
                           "waiting": sum(k in w["to"] for w in waiting), "has_key": bool((s.get(k) or {}).get("key"))} for k, n in NAMES.items()]}

    def _keep(self, site: str, values: dict | None) -> None:
        s = {k: v for k, v in self._set().items() if k != site}
        if values:
            s[site] = values
        self.past.put("scrobble", s)
        self.error.pop(site, None)

    async def _lastfm(self, s: dict, method: str, post: bool = False, **more) -> dict:
        p = {"method": method, "api_key": s["key"], **more}
        p = {**p, "api_sig": signature(p, s["secret"]), "format": "json"}
        try:
            r = await (self.http().post(LASTFM, data=p, timeout=20) if post else self.http().get(LASTFM, params=p, timeout=20))
            d = r.json()
        except Exception:
            raise NotNow("Last.fm didn't answer")
        if d.get("error") in (8, 11, 16, 29) or r.status_code >= 500:
            raise NotNow(d.get("message") or "Last.fm is busy")
        if d.get("error"):
            raise ScrobbleError({4: "Last.fm didn't accept that key", 9: "Last.fm wants you to connect again", 10: "Last.fm doesn't know that key",
                                 13: "The key and the secret don't belong together", 14: "Press Allow on Last.fm first, then come back",
                                 26: "Last.fm turned that key off"}.get(d["error"], d.get("message") or "Last.fm said no"))
        return d

    async def lastfm_start(self, key: str, secret: str) -> str:
        """The page where you allow it. After that: lastfm_finish."""
        if not re.fullmatch(r"[0-9a-f]{32}", key) or not re.fullmatch(r"[0-9a-f]{32}", secret):
            raise ScrobbleError("The API key and the shared secret are 32 letters and numbers each")
        s = {"key": key, "secret": secret}
        token = (await self._lastfm(s, "auth.getToken")).get("token")
        self._keep("lastfm", {**s, "token": token})
        return f"https://www.last.fm/api/auth/?api_key={key}&token={token}"

    async def lastfm_finish(self) -> str:
        s = self._set().get("lastfm") or {}
        if not s.get("token"):
            raise ScrobbleError("Start with your key first")
        d = (await self._lastfm(s, "auth.getSession", token=s["token"])).get("session") or {}
        self._keep("lastfm", {"key": s["key"], "secret": s["secret"], "session": d.get("key"), "user": d.get("name")})
        return d.get("name")

    async def listenbrainz(self, token: str) -> str:
        try:
            r = await self.http().get(BRAINZ + "validate-token", headers={"Authorization": f"Token {token}"}, timeout=20)
            d = r.json()
        except Exception:
            raise NotNow("ListenBrainz didn't answer. Try again in a moment.")
        if not d.get("valid"):
            raise ScrobbleError("ListenBrainz doesn't know that token")
        self._keep("listenbrainz", {"token": token, "user": d.get("user_name")})
        return d.get("user_name")

    def leave(self, site: str) -> None:
        self._keep(site, None)
        left = [{**w, "to": [x for x in w["to"] if x != site]} for w in self.past.get("scrobble_waiting", []) or []]
        self.past.put("scrobble_waiting", [w for w in left if w["to"]])

    # ---- listening ----
    def _sites(self) -> list[str]:
        s = self._set()
        return [k for k in NAMES if (s.get(k) or {}).get("user")]

    def started(self, track) -> None:
        """A song began (never called in a private session)."""
        if track.source == "local" and not (track.artists and track.title):
            self._now = None
            return
        self._now = {"id": track.id, "track": track, "play": play_of(track, time.time()), "heard": 0.0, "counted": False, "done": False, "told": False}

    def tick(self, seconds: float) -> bool:
        """Called every few seconds. True when a play was just added."""
        n, p = self._now, self.player
        if not n or n["done"] or not p.current or p.current.id != n["id"] or p.private:
            return False
        if p.playing:
            n["heard"] += seconds
        total = n["play"]["seconds"]
        if not n["counted"] and n["heard"] >= min(COUNTS, 0.4 * (total or 200)):
            n["counted"] = True
            if self.on_play:
                self.on_play(n["track"])
        if (total and total < LONG) or n["heard"] < min(total * HALF if total else ENOUGH, ENOUGH):
            return False
        n["done"] = True
        to = self._sites()
        if to:
            self.past.put("scrobble_waiting", [*(self.past.get("scrobble_waiting", []) or []), {**n["play"], "to": to}][-KEEP:])
        return bool(to)

    async def tell_now(self) -> None:
        """"Listening now" on your profiles there. It doesn't matter when one gets lost."""
        n = self._now
        if not n or n["told"] or n["heard"] < 8 or self.player.private:
            return
        n["told"] = True
        s, w = self._set(), n["play"]
        for site in self._sites():
            try:
                if site == "lastfm":
                    await self._lastfm(s[site], "track.updateNowPlaying", True, sk=s[site]["session"], artist=w["artist"], track=w["title"],
                                       **({"album": w["album"]} if w["album"] else {}), **({"duration": w["seconds"]} if w["seconds"] else {}))
                else:
                    await self._brainz(s[site], "playing_now", [w])
            except (NotNow, ScrobbleError) as e:
                log.debug("Now playing: %s", e)

    async def _brainz(self, s: dict, kind: str, plays: list[dict]) -> None:
        body = {"listen_type": kind, "payload": [{**({"listened_at": w["at"]} if kind != "playing_now" else {}), "track_metadata": {
            "artist_name": ", ".join(w["artists"]), "track_name": w["title"], **({"release_name": w["album"]} if w["album"] else {}),
            "additional_info": {"media_player": "Pulsar", "submission_client": "Pulsar", "submission_client_version": __version__,
                                **({"duration": w["seconds"]} if w["seconds"] else {}), **({"origin_url": w["url"]} if w["url"].startswith("https://") else {})}}} for w in plays]}
        try:
            r = await self.http().post(BRAINZ + "submit-listens", json=body, headers={"Authorization": f"Token {s['token']}"}, timeout=20)
        except Exception:
            raise NotNow("ListenBrainz didn't answer")
        if r.status_code == 401:
            raise ScrobbleError("ListenBrainz wants a new token")
        if r.status_code == 429 or r.status_code >= 500:
            raise NotNow("ListenBrainz is busy")
        if r.status_code >= 400:
            log.info("ListenBrainz refused %s plays: %s", len(plays), r.text[:200])  # asking again wouldn't help

    async def send(self) -> int:
        """Gives each site the plays that wait for it. Returns how many went."""
        async with self._going:
            sent, ok = 0, True
            for site in self._sites():
                mine = [w for w in self.past.get("scrobble_waiting", []) or [] if site in w["to"]][:50]
                if not mine:
                    continue
                s = self._set()[site]
                try:
                    if site == "listenbrainz":
                        await self._brainz(s, "import" if len(mine) > 1 else "single", mine)
                    else:
                        p = {}
                        for i, w in enumerate(mine):
                            p |= {f"artist[{i}]": w["artist"], f"track[{i}]": w["title"], f"timestamp[{i}]": w["at"]}
                            p |= {f"album[{i}]": w["album"]} if w["album"] else {}
                            p |= {f"duration[{i}]": w["seconds"]} if w["seconds"] else {}
                        await self._lastfm(s, "track.scrobble", True, sk=s["session"], **p)
                except NotNow as e:
                    ok = False
                    self.error[site] = f"{e}. Your plays wait here."
                    continue
                except ScrobbleError as e:
                    ok = False
                    self.error[site] = str(e)
                    continue
                self.error.pop(site, None)
                sent += len(mine)
                gone = {(w["at"], w["title"]) for w in mine}
                left = [{**w, "to": [x for x in w["to"] if x != site]} if (w["at"], w["title"]) in gone else w for w in self.past.get("scrobble_waiting", []) or []]
                self.past.put("scrobble_waiting", [w for w in left if w["to"]])
            self._wait = 0 if ok else time.monotonic() + 300
            return sent

    async def background(self) -> None:
        while True:
            await asyncio.sleep(TICK)
            try:
                self.tick(TICK)
                await self.tell_now()
                if time.monotonic() >= self._wait and self.past.get("scrobble_waiting"):
                    await self.send()
            except Exception as e:
                log.warning("Saving plays: %r", e)
                self._wait = time.monotonic() + 300
