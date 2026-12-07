"""Connect Spotify: a live, one-way mirror of your Spotify library in Pulsar.

How it works
- You make your own Spotify developer app (Spotify requires Premium for that)
  and paste its Client ID into Settings. Login uses PKCE, so there is no client
  secret and Pulsar never sees your Spotify password.
- The first sync copies Liked Songs and every playlist in your library. After
  that Pulsar checks every 30 minutes (and on "Sync now"): new likes, added or
  removed songs, new, renamed or removed playlists all carry over.
- Spotify only lists the songs of playlists you own or collaborate on. Playlists
  you follow from other people are read from their public page instead.
- Each Spotify song is matched to YouTube Music once and remembered.

Tokens live in data/spotify_token.json, not in pulsar.toml.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlencode

import httpx

from .db import Database
from .importers import SearchFailed, Wanted, fetch_spotify_embed, match
from .models import Track

log = logging.getLogger("pulsar.spotify")

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
SCOPES = "playlist-read-private playlist-read-collaborative user-library-read"
SYNC_EVERY = 30 * 60
RETRY_UNMATCHED_AFTER = 7 * 24 * 3600
ORIGIN = "spotify-sync"


class SpotifyError(Exception):
    pass


@dataclass
class SyncStatus:
    connected: bool = False
    user: str | None = None
    running: bool = False
    phase: str = ""
    done: int = 0
    total: int = 0
    last_sync: float | None = None
    error: str | None = None
    liked: int = 0
    playlists: int = 0
    unmatched: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    search_errors: int = 0  # songs YouTube Music didn't answer for this time

    def public(self) -> dict:
        d = {k: getattr(self, k) for k in self.__dataclass_fields__}
        d["unmatched"] = self.unmatched[:300]
        d["unmatched_count"] = len(self.unmatched)
        return d


class Spotify:
    def __init__(self, db: Database, settings, youtube, http_getter):
        self.db = db
        self.settings = settings
        self.youtube = youtube
        self._http = http_getter
        self.token_path = Path(settings.data_dir) / "spotify_token.json"
        self.status = SyncStatus()
        self._pending: dict[str, str] = {}  # login state -> PKCE verifier
        self._lock = asyncio.Lock()
        self._token = self._load_token()
        self.status.connected = self._token is not None
        self.status.user = (self._token or {}).get("user")

    # ---- login -----------------------------------------------------------------------
    @property
    def redirect_uri(self) -> str:
        return f"http://127.0.0.1:{self.settings.port}/api/spotify/callback"

    def login_url(self) -> str:
        if not self.settings.spotify_client_id:
            raise SpotifyError("Paste your Spotify app's Client ID first.")
        verifier = secrets.token_urlsafe(64)[:96]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        self._pending = {state: verifier}  # only the newest login attempt counts
        return AUTH_URL + "?" + urlencode({
            "client_id": self.settings.spotify_client_id,
            "response_type": "code",
            "redirect_uri": self.redirect_uri,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
            "state": state,
            "scope": SCOPES,
        })

    async def finish_login(self, code: str, state: str) -> str:
        verifier = self._pending.pop(state, None)
        if not verifier:
            raise SpotifyError("That login link expired. Click Connect Spotify in Pulsar again.")
        data = await self._token_request({
            "grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri,
            "client_id": self.settings.spotify_client_id, "code_verifier": verifier,
        })
        self._save_token(data)
        me = await self.get("/me")
        self._token["user"] = me.get("display_name") or me.get("id")
        self._token["user_id"] = me.get("id")
        self._write_token()
        self.status.connected, self.status.user, self.status.error = True, self._token["user"], None
        return self._token["user"]

    def retry_missing(self) -> int:
        """Forget every 'not found' and re-check all playlists on the next sync."""
        n = self.db.forget_unmatched()
        self.start_sync()
        return n

    def disconnect(self) -> None:
        """Stop syncing. Mirrored playlists stay, as normal editable playlists."""
        self._token = None
        try:
            self.token_path.unlink()
        except FileNotFoundError:
            pass
        for info in self.db.spotify_playlists().values():
            if self.db.playlist_origin(info["playlist_id"]) == ORIGIN:
                self.db.set_playlist_origin(info["playlist_id"], "spotify")
        self.db.clear_spotify()
        self.status = SyncStatus()

    # ---- tokens --------------------------------------------------------------------------
    def _load_token(self) -> dict | None:
        try:
            return json.loads(self.token_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None

    def _write_token(self) -> None:
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.token_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._token), encoding="utf-8")
        os.replace(tmp, self.token_path)

    def _save_token(self, data: dict) -> None:
        old = self._token or {}
        self._token = {
            **old,
            "access_token": data["access_token"],
            "refresh_token": data.get("refresh_token") or old.get("refresh_token"),
            "expires_at": time.time() + int(data.get("expires_in", 3600)) - 60,
        }
        self._write_token()

    async def _token_request(self, form: dict) -> dict:
        r = await self._http().post(TOKEN_URL, data=form, timeout=20)
        if r.status_code != 200:
            try:
                err = r.json()
            except ValueError:
                err = {}
            reason = err.get("error_description") or err.get("error") or f"HTTP {r.status_code}"
            if err.get("error") == "invalid_grant" and form.get("grant_type") == "refresh_token":
                self.disconnect()
                raise SpotifyError("Spotify signed Pulsar out. Click Connect Spotify again.")
            raise SpotifyError(f"Spotify login failed: {reason}")
        return r.json()

    async def _access(self) -> str:
        if not self._token:
            raise SpotifyError("Spotify isn't connected.")
        if time.time() >= self._token.get("expires_at", 0):
            data = await self._token_request({
                "grant_type": "refresh_token", "refresh_token": self._token["refresh_token"],
                "client_id": self.settings.spotify_client_id,
            })
            self._save_token(data)
        return self._token["access_token"]

    async def get(self, path: str, params: dict | None = None) -> dict:
        url = path if path.startswith("http") else API + path
        for attempt in range(5):
            r = await self._http().get(url, params=params, headers={"Authorization": f"Bearer {await self._access()}"}, timeout=25)
            if r.status_code == 429:  # rate limited: wait as long as Spotify asks
                await asyncio.sleep(min(30, int(r.headers.get("Retry-After", "2")) + 1))
                continue
            if r.status_code == 401 and attempt == 0:
                self._token["expires_at"] = 0  # force a refresh and retry once
                continue
            if r.status_code == 403:
                raise SpotifyError(
                    "Spotify refused access. Check that your Spotify account is the one that made the developer app "
                    "(or is added under User Management there), and that it has Premium."
                )
            if r.status_code >= 400:
                raise SpotifyError(f"Spotify answered {r.status_code} for {path}")
            return r.json()
        raise SpotifyError("Spotify kept saying slow down. Try Sync now again in a minute.")

    async def _all(self, path: str, limit: int = 50) -> list[dict]:
        out, url, params = [], path, {"limit": limit}
        while url:
            page = await self.get(url, params)
            out += page.get("items") or []
            url, params = page.get("next"), None
        return out

    # ---- syncing ----------------------------------------------------------------------------
    async def background(self) -> None:
        await asyncio.sleep(20)
        while True:
            if self.status.connected and not self.status.running:
                try:
                    await self.sync()
                except Exception:
                    log.exception("Spotify sync failed")
            await asyncio.sleep(SYNC_EVERY)

    def start_sync(self) -> None:
        if not self.status.running:
            asyncio.get_running_loop().create_task(self._sync_safely())

    async def _sync_safely(self) -> None:
        try:
            await self.sync()
        except Exception:
            log.exception("Spotify sync failed")

    async def sync(self) -> SyncStatus:
        async with self._lock:
            st = self.status
            st.running, st.error, st.done, st.total = True, None, 0, 0
            st.unmatched, st.unreadable, st.search_errors = [], [], 0
            try:
                await self._sync_likes()
                await self._sync_playlists()
                st.last_sync = time.time()
            except SpotifyError as e:
                st.error = str(e)
            except httpx.HTTPError as e:
                st.error = f"Couldn't reach Spotify: {e.__class__.__name__}. It'll try again in 30 minutes."
            except Exception as e:
                log.exception("Spotify sync crashed")
                st.error = f"Sync stopped partway ({e.__class__.__name__}: {e}). Details are in pulsar.log."
            finally:
                st.running, st.phase = False, ""
            return st

    async def _resolve(self, wanted: list[Wanted]) -> list[Track | None]:
        """Match songs, reusing earlier matches. Order is kept."""
        sem = asyncio.Semaphore(3)
        self.status.total += len(wanted)

        async def one(w: Wanted) -> Track | None:
            known, track, when = self.db.spotify_match(w.key)
            if not known or (track is None and time.time() - when > RETRY_UNMATCHED_AFTER):
                async with sem:
                    try:
                        track = await match(self.youtube, w)
                    except SearchFailed:  # couldn't ask YouTube: try again next sync, don't remember a miss
                        self.status.done += 1
                        self.status.search_errors += 1
                        return None
                self.db.save_spotify_match(w.key, track)
            self.status.done += 1
            if track is None and w.label not in self.status.unmatched:
                self.status.unmatched.append(w.label)  # each missing song listed once
            return track

        return list(await asyncio.gather(*(one(w) for w in wanted)))

    async def _sync_likes(self) -> None:
        self.status.phase = "Liked Songs"
        items = await self._all("/me/tracks")
        wanted, added_at = [], {}
        for it in items:
            w = _wanted(it.get("track") or it.get("item"))
            if w:
                wanted.append(w)
                added_at[w.key] = _ts(it.get("added_at"))
        tracks = await self._resolve(wanted)
        before = self.db.spotify_likes()
        now_keys = set()
        for w, t in zip(wanted, tracks):
            if not t:
                continue
            now_keys.add(w.key)
            if before.get(w.key) != t.id:
                self.db.like(t, liked_at=added_at.get(w.key))  # keeps Spotify's order
                self.db.set_spotify_like(w.key, t.id)
        # Unliked on Spotify: remove only likes that came from Spotify.
        if items or len(before) < 5:  # an empty answer when there were many likes is a glitch, not a purge
            for key, track_id in before.items():
                if key not in now_keys:
                    self.db.unlike(track_id)
                    self.db.set_spotify_like(key, None)
        self.status.liked = len(now_keys)

    async def _sync_playlists(self) -> None:
        self.status.phase = "Playlists"
        me = self._token.get("user_id") or (await self.get("/me")).get("id")
        playlists = await self._all("/me/playlists")
        mirrored = self.db.spotify_playlists()
        seen, copied = set(), 0
        for pl in playlists:
            sid = pl.get("id")
            if not sid:
                continue
            seen.add(sid)
            name = pl.get("name") or "Spotify playlist"
            snap = pl.get("snapshot_id")
            info = mirrored.get(sid)
            pid = info["playlist_id"] if info else None
            if pid and not self.db.playlist(pid):  # deleted in Pulsar: make it again
                pid = None
            if pid and info["snapshot_id"] == snap and snap:
                if info["name"] != name:
                    self.db.update_playlist(pid, name=name)
                    self.db.save_spotify_playlist(sid, pid, snap, name)
                copied += 1
                continue  # nothing changed on Spotify
            self.status.phase = f"Playlist: {name}"
            wanted = await self._playlist_songs(pl, me)
            if wanted is None:  # keep what we had; don't create an empty copy
                self.status.unreadable.append(name)
                copied += 1 if pid else 0
                continue
            errors_before = self.status.search_errors
            found = await self._resolve(wanted)
            tracks = [t for t in found if t]
            complete = self.status.search_errors == errors_before
            if not pid:
                pid = self.db.create_playlist(name, pl.get("description") or "", origin=ORIGIN,
                                              origin_url=f"https://open.spotify.com/playlist/{sid}")
            else:
                self.db.update_playlist(pid, name=name)
            self.db.replace_playlist_items(pid, tracks)
            # Only remember Spotify's version when every song got checked, so gaps get filled next sync.
            self.db.save_spotify_playlist(sid, pid, snap if complete else None, name, found=len(tracks), total=len(wanted))
            copied += 1

        # Removed from your Spotify library: remove the mirror too.
        if playlists or len(mirrored) < 3:  # never wipe everything because of one empty answer
            for sid, info in mirrored.items():
                if sid not in seen:
                    if self.db.playlist_origin(info["playlist_id"]) == ORIGIN:
                        self.db.delete_playlist(info["playlist_id"])
                    self.db.forget_spotify_playlist(sid)
        self.status.playlists = copied

    async def _playlist_songs(self, pl: dict, me: str | None) -> list[Wanted] | None:
        """Songs of one playlist, or None if Spotify won't show them."""
        owner = (pl.get("owner") or {}).get("id")
        if owner == me or pl.get("collaborative"):
            try:
                items = await self._all(f"/playlists/{pl['id']}/items", limit=50)
                return [w for w in (_wanted(it.get("item") or it.get("track")) for it in items) if w]
            except SpotifyError as e:
                log.info("Couldn't list %s through the API (%s); trying its public page", pl.get("name"), e)
        try:  # someone else's playlist: read its public page
            _, songs = await fetch_spotify_embed(self._http(), "playlist", pl["id"])
            return songs
        except Exception as e:
            log.info("Couldn't read %s: %s", pl.get("name"), e)
            return None


def _wanted(t: dict | None) -> Wanted | None:
    if not t or t.get("type", "track") != "track" or not t.get("name"):
        return None  # podcasts episodes and empty slots
    return Wanted(
        title=t["name"],
        artists=[a.get("name") for a in t.get("artists") or [] if a.get("name")],
        album=(t.get("album") or {}).get("name"),
        duration=(t.get("duration_ms") or 0) / 1000 or None,
        spotify_id=t.get("id") if not t.get("is_local") else None,
    )


def _ts(iso: str | None) -> float | None:
    if not iso:
        return None
    from datetime import datetime

    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
