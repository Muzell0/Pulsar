"""Connect Spotify: a live, one-way mirror of your Spotify library in Pulsar.

How it works
- You make your own Spotify developer app (Spotify requires Premium for that)
  and paste its Client ID into Settings. Login uses PKCE, so there is no client
  secret and Pulsar never sees your Spotify password.
- The first sync copies Liked Songs and every playlist in your library. After
  that Pulsar checks every 30 minutes (and on "Sync now"): new likes, added or
  removed songs, new, renamed or removed playlists all carry over.
- Spotify only lists the songs of playlists you own or collaborate on. Playlists
  you saved from other people go in one "Saved playlists" group; their songs are
  read from the public page only when you open one (then kept up to date).
- Covers, owners, descriptions, date added and who added each song come over too.
- Folders: Spotify's Web API has none, so they're read from the Spotify desktop
  app's cache on this PC when it's installed (see spotify_folders.py).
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
from .spotify_folders import FolderReadError, read_folders

log = logging.getLogger("pulsar.spotify")

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
SCOPES = ("playlist-read-private playlist-read-collaborative user-library-read playlist-modify-private "
          "user-read-playback-state user-modify-playback-state")  # the last two: "Play through Spotify"
CONTROL_SCOPE = "user-modify-playback-state"
COPY_SCOPE = "playlist-modify-private"  # copying a playlist to Spotify (platforms.py)
SYNC_EVERY = 30 * 60
RETRY_UNMATCHED_AFTER = 7 * 24 * 3600
MIN_GAP = 0.6  # seconds between Web API requests
MAX_FILLS_PER_SYNC = 100   # playlists whose songs get fetched per sync
BACKLOG_EVERY = 10 * 60    # seconds between syncs while playlists are still coming over
LIKES_FULL_EVERY = 6 * 3600  # full pass over Liked Songs (catches unlikes); otherwise just the newest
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
    saved_playlists: int = 0  # other people's playlists you saved, waiting in "Saved playlists"
    backlog: int = 0  # playlists still to bring over (big libraries go in batches)
    folders: int | None = None  # folders read from the Spotify app, None = not tried / not found
    folders_note: str = ""

    def public(self) -> dict:
        d = {k: getattr(self, k) for k in self.__dataclass_fields__}
        d["unmatched"] = self.unmatched[:300]
        d["unmatched_count"] = len(self.unmatched)
        return d


class Spotify:
    def __init__(self, db: Database, settings, youtube, http_getter, folder: Path | None = None):
        self.db = db
        self.settings = settings
        self.youtube = youtube
        self._http = http_getter
        self.token_path = Path(folder or settings.data_dir) / "spotify_token.json"  # each profile has its own
        self.status = SyncStatus()
        self._pending: dict[str, str] = {}  # login state -> PKCE verifier
        self._lock = asyncio.Lock()
        self._likes_full_at = 0.0
        self._blocked_until = 0.0   # Spotify said "wait" (rate limit) until this time
        self._last_call = 0.0
        self.skip = set  # playlists that are Pulsar's own copies: not to be brought back in
        self.on_synced = None  # called after each sync (playback refreshes its song map)
        self._loading: set[str] = set()  # saved playlists whose songs are loading now
        self._load_errors: dict[str, str] = {}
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
            "scope": data.get("scope") or old.get("scope") or "",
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

    async def _pace(self) -> None:
        """Keep a steady, polite pace (big libraries otherwise trip Spotify's rate limit),
        and don't knock at all while Spotify has asked us to wait."""
        wait = self._blocked_until - time.time()
        if wait > 0:
            raise SpotifyError(f"Spotify asked Pulsar to slow down. Syncing picks up again after "
                               f"{time.strftime('%I:%M %p', time.localtime(self._blocked_until)).lstrip('0')}.")
        gap = self._last_call + MIN_GAP - time.monotonic()
        if gap > 0:
            await asyncio.sleep(gap)
        self._last_call = time.monotonic()

    def _rate_limited(self, r: httpx.Response) -> float:
        """Seconds Spotify wants us to wait. Long waits are remembered instead of slept through."""
        try:
            wait = float(r.headers.get("Retry-After", "2"))
        except ValueError:
            wait = 5.0
        if wait > 30:
            self._blocked_until = time.time() + wait
            log.warning("Spotify rate limit: asked to wait %.0f s", wait)
        return wait

    async def get(self, path: str, params: dict | None = None) -> dict:
        url = path if path.startswith("http") else API + path
        for attempt in range(5):
            await self._pace()
            r = await self._http().get(url, params=params, headers={"Authorization": f"Bearer {await self._access()}"}, timeout=25)
            if r.status_code == 429:  # rate limited: wait as long as Spotify asks
                wait = self._rate_limited(r)
                if wait > 30:
                    await self._pace()  # raises the friendly "picks up again after" error
                await asyncio.sleep(wait + 1)
                continue
            if r.status_code == 401 and attempt == 0:
                self._token["expires_at"] = 0  # force a refresh and retry once
                continue
            if r.status_code == 403:
                raise SpotifyError(
                    "Spotify refused access. Check that your Spotify account is the one that made the developer app "
                    "(or is added under User Management there), and that it has Premium."
                )
            if r.status_code >= 500 and attempt < 4:  # Spotify's own hiccup (502, 503...): try again
                await asyncio.sleep(2 + attempt * 3)
                continue
            if r.status_code >= 400:
                raise SpotifyError(f"Spotify answered {r.status_code} for {path}")
            return r.json()
        raise SpotifyError("Spotify kept saying slow down. Try Sync now again in a minute.")

    @property
    def can_control(self) -> bool:
        """Did the login include permission to control playback? (Older logins didn't.)"""
        return bool(self._token) and CONTROL_SCOPE in (self._token.get("scope") or "")

    @property
    def can_make_playlists(self) -> bool:
        return bool(self._token) and COPY_SCOPE in (self._token.get("scope") or "")

    async def call(self, method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict | None:
        """Any Web API request. Returns the JSON answer, or None for 'no content'."""
        for attempt in range(3):
            await self._pace()
            r = await self._http().request(method, API + path, params=params, json=body,
                                           headers={"Authorization": f"Bearer {await self._access()}"}, timeout=15)
            if r.status_code == 429:
                wait = self._rate_limited(r)
                if wait > 30:
                    await self._pace()
                await asyncio.sleep(wait + 0.5)
                continue
            if r.status_code == 401 and attempt == 0:
                self._token["expires_at"] = 0
                continue
            if r.status_code >= 400:
                try:
                    reason = (r.json().get("error") or {}).get("reason") or (r.json().get("error") or {}).get("message")
                except (ValueError, AttributeError):
                    reason = None
                raise SpotifyError(reason or f"Spotify answered {r.status_code}", )
            if r.status_code == 204 or not r.content:
                return None
            try:
                return r.json()
            except ValueError:
                return None
        raise SpotifyError("Spotify kept saying slow down.")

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
            # While a big library is still coming over, check back sooner.
            await asyncio.sleep(BACKLOG_EVERY if self.status.backlog else SYNC_EVERY)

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
                # Playlists first: listing them is cheap and fixes covers, owners and folders
                # even when Liked Songs (the big one) runs into Spotify's limits.
                await self._sync_playlists()
                await self._sync_likes()
                st.last_sync = time.time()
                if self.on_synced:
                    self.on_synced()
            except SpotifyError as e:
                st.error = str(e)
            except httpx.HTTPError as e:
                st.error = f"Couldn't reach Spotify: {e.__class__.__name__}. It'll try again in 30 minutes."
            except Exception as e:
                log.exception("Spotify sync crashed")
                st.error = f"Sync stopped partway ({e.__class__.__name__}: {e}). Details are in pulsar.log."
            finally:
                if st.error:  # folders come from the Spotify app on this PC, not the API: still do them
                    await self.sync_folders_only()
                st.running, st.phase = False, ""
            return st

    async def sync_folders_only(self) -> int | None:
        """Bring over folders from the Spotify app without asking Spotify's servers anything."""
        me = (self._token or {}).get("user_id")
        mirrors = {sid: info["playlist_id"] for sid, info in self.db.spotify_playlists().items()}
        try:
            await self._sync_folders(me, mirrors)
        except Exception:
            log.exception("Folder sync failed")
        return self.status.folders

    async def _resolve(self, wanted: list[Wanted], counted: bool = True, errors: list[int] | None = None) -> list[Track | None]:
        """Match songs, reusing earlier matches. Order is kept.
        counted=False: an on-demand load, kept out of the sync's progress numbers.
        errors: a one-item list that gets the number of songs YouTube didn't answer for."""
        sem = asyncio.Semaphore(3)
        st = self.status if counted else SyncStatus()
        st.total += len(wanted)
        errors = errors if errors is not None else [0]

        async def one(w: Wanted) -> Track | None:
            known, track, when = self.db.spotify_match(w.key)
            if not known or (track is None and time.time() - when > RETRY_UNMATCHED_AFTER):
                async with sem:
                    try:
                        track = await match(self.youtube, w)
                    except SearchFailed:  # couldn't ask YouTube: try again next sync, don't remember a miss
                        st.done += 1
                        st.search_errors += 1
                        errors[0] += 1
                        return None
                self.db.save_spotify_match(w.key, track)
            st.done += 1
            if track is None and w.label not in st.unmatched:
                st.unmatched.append(w.label)  # each missing song listed once
            return track

        return list(await asyncio.gather(*(one(w) for w in wanted)))

    async def _recent_likes(self) -> list[dict] | None:
        """Newest likes until we reach ones we already have. None = do a full pass instead."""
        known = self.db.spotify_likes()
        if not known:
            return None
        out, offset = [], 0
        while offset < 2000:
            page = await self.get("/me/tracks", {"limit": 50, "offset": offset})
            items = page.get("items") or []
            fresh = [it for it in items if (_wanted(it.get("track") or it.get("item")) or Wanted("", [])).key not in known]
            out += fresh
            if len(fresh) < len(items) or not page.get("next"):
                return out
            offset += 50
        return None

    async def _sync_likes(self) -> None:
        self.status.phase = "Liked Songs"
        full = time.time() - self._likes_full_at > LIKES_FULL_EVERY
        items = None if full else await self._recent_likes()
        if items is not None:  # quick pass: just add the new ones
            wanted = [w for w in (_wanted(it.get("track") or it.get("item")) for it in items) if w]
            dates = {(_wanted(it.get("track") or it.get("item")) or Wanted("", [])).key: _ts(it.get("added_at")) for it in items}
            for w, t in zip(wanted, await self._resolve(wanted)):
                if t:
                    self.db.like(t, liked_at=dates.get(w.key))
                    self.db.set_spotify_like(w.key, t.id)
            self.status.liked = len(self.db.spotify_likes())
            return
        items = await self._all("/me/tracks")
        self._likes_full_at = time.time()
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
                if before.get(w.key):  # matched to a better version now: swap it
                    self.db.unlike(before[w.key])
                self.db.like(t, liked_at=added_at.get(w.key))  # Spotify's date added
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
        copies = self.skip()
        playlists = [p for p in await self._all("/me/playlists") if p and p.get("id") not in copies]
        mirrored = self.db.spotify_playlists()
        seen, copied, saved = set(), 0, 0
        fills, backlog = 0, 0
        mirrors: dict[str, str] = {}
        for pos, pl in enumerate(playlists):
            sid = pl.get("id")
            if not sid:
                continue
            seen.add(sid)
            name = pl.get("name") or "Spotify playlist"
            snap = pl.get("snapshot_id")
            owner_info = pl.get("owner") or {}
            mine = owner_info.get("id") == me
            collab = bool(pl.get("collaborative"))
            owner = None if mine else (owner_info.get("display_name") or owner_info.get("id") or "Someone")
            looks = dict(image=_image(pl), owner=owner, lib_pos=pos, collaborative=collab,
                         description=_text(pl.get("description")))
            info = mirrored.get(sid)
            pid = info["playlist_id"] if info else None
            if pid and not self.db.playlist(pid):  # deleted in Pulsar: make it again
                pid, info = None, None
            if not pid:
                pid = self.db.create_playlist(name, origin=ORIGIN, origin_url=f"https://open.spotify.com/playlist/{sid}")
            else:
                self.db.update_playlist(pid, name=name)
            self.db.set_playlist_looks(pid, **looks)
            mirrors[sid] = pid
            followed = not mine and not collab
            if followed:
                saved += 1
            if followed and not (info and info["loaded"]):
                # Someone else's playlist you saved: wait in "Saved playlists" until you open it.
                self.db.save_spotify_playlist(sid, pid, None, name, loaded=False)
                copied += 1
                continue
            if info and info["snapshot_id"] == snap and snap:
                self.db.save_spotify_playlist(sid, pid, snap, name)
                copied += 1
                continue  # nothing changed on Spotify
            if fills >= MAX_FILLS_PER_SYNC:  # big library: the rest next time, so Spotify doesn't block us
                backlog += 1
                copied += 1
                continue
            fills += 1
            self.status.phase = f"Playlist: {name}"
            if await self._fill(sid, pid, pl, me, name, snap):
                copied += 1
            else:
                self.status.unreadable.append(name)

        # Removed from your Spotify library: remove the mirror too.
        if playlists or len(mirrored) < 3:  # never wipe everything because of one empty answer
            for sid, info in mirrored.items():
                if sid not in seen:
                    if self.db.playlist_origin(info["playlist_id"]) == ORIGIN:
                        self.db.delete_playlist(info["playlist_id"])
                    self.db.forget_spotify_playlist(sid)
        self.status.playlists = copied
        self.status.saved_playlists = saved
        self.status.backlog = backlog
        await self._sync_folders(me, mirrors)

    async def _fill(self, sid: str, pid: str, pl: dict, me: str | None, name: str, snap: str | None,
                    counted: bool = True) -> bool:
        """Fetch a playlist's songs, match them and store them. False if Spotify won't show them."""
        wanted = await self._playlist_songs(pl, me)
        if wanted is None:
            return False
        errors = [0]
        found = await self._resolve(wanted, counted=counted, errors=errors)
        complete = errors[0] == 0
        keep = [(t, (w.added_at, w.added_by)) for w, t in zip(wanted, found) if t]
        self.db.replace_playlist_items(pid, [t for t, _ in keep], [a for _, a in keep])
        # Only remember Spotify's version when every song got checked, so gaps get filled next sync.
        self.db.save_spotify_playlist(sid, pid, snap if complete else None, name,
                                      found=len(keep), total=len(wanted), loaded=True)
        return True

    async def _sync_folders(self, me: str | None, mirrors: dict[str, str]) -> None:
        if not me:
            return
        try:
            tree = await asyncio.to_thread(read_folders, me)
        except FolderReadError as e:
            self.status.folders, self.status.folders_note = None, str(e)
            return
        except Exception as e:  # never let folders break the rest of the sync
            log.exception("Reading Spotify folders failed")
            self.status.folders, self.status.folders_note = None, f"Couldn't read folders from the Spotify app ({e.__class__.__name__})."
            return
        if tree is None:
            self.status.folders = None
            self.status.folders_note = ("Folders come from the Spotify desktop app, and it isn't on this PC. "
                                        "Install it and sign in once to bring your folders over.")
            return
        self.status.folders = self.db.sync_spotify_folders(tree, mirrors)
        self.status.folders_note = ""

    def loading(self, pid: str) -> bool:
        return pid in self._loading

    def load_playlist(self, pid: str) -> bool:
        """Start loading the songs of a saved (someone else's) playlist. False if it isn't one."""
        info = self.db.spotify_id_for(pid)
        if not info:
            return False
        if pid not in self._loading:
            self._loading.add(pid)
            asyncio.get_running_loop().create_task(self._load(info))
        return True

    async def _load(self, info: dict) -> None:
        pid, sid = info["playlist_id"], info["spotify_id"]
        try:
            me = self._token.get("user_id") if self._token else None
            pl = {"id": sid, "name": info["name"], "owner": {}}
            if not await self._fill(sid, pid, pl, me, info["name"], None, counted=False):
                self._load_errors[pid] = "Spotify wouldn't show the songs in this playlist."
            else:
                self._load_errors.pop(pid, None)
        except Exception as e:
            log.exception("Loading %s failed", info["name"])
            self._load_errors[pid] = f"Couldn't load it ({e.__class__.__name__}). Try again in a bit."
        finally:
            self._loading.discard(pid)

    async def _playlist_songs(self, pl: dict, me: str | None) -> list[Wanted] | None:
        """Songs of one playlist, or None if Spotify won't show them."""
        owner = (pl.get("owner") or {}).get("id")
        if owner == me or pl.get("collaborative"):
            try:
                items = await self._all(f"/playlists/{pl['id']}/items", limit=50)
                out = []
                for it in items:
                    w = _wanted(it.get("item") or it.get("track"))
                    if w:
                        w.added_at = _ts(it.get("added_at"))
                        who = (it.get("added_by") or {}).get("id")
                        w.added_by = who or None
                        out.append(w)
                return out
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


def _image(pl: dict) -> str | None:
    """The cover closest to 300px (Spotify sends 60, 300 and 640 sized ones)."""
    imgs = [i for i in (pl.get("images") or []) if i and i.get("url")]
    if not imgs:
        return None
    return min(imgs, key=lambda i: abs((i.get("width") or 300) - 300))["url"]


def _text(html: str | None) -> str | None:
    """Spotify descriptions arrive HTML-escaped, sometimes with links."""
    if html is None:
        return None
    import html as h
    import re
    return h.unescape(re.sub(r"<[^>]+>", "", html)).strip()


def _ts(iso: str | None) -> float | None:
    if not iso:
        return None
    from datetime import datetime

    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
