"""Your TIDAL library, through TIDAL's own API (developer.tidal.com).

Like Spotify, you make a free app there once and paste its Client ID. Login uses PKCE, so there's no secret.
Pulsar reads your liked tracks and the playlists you made, and can copy playlists out to TIDAL. It never
removes anything there. The API speaks JSON:API: things point at each other, and what they point at is in
"included".
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

from .importers import Listed, Wanted, when

AUTH_URL, TOKEN_URL, API = "https://login.tidal.com/authorize", "https://auth.tidal.com/v1/oauth2/token", "https://openapi.tidal.com/v2"
SCOPES = "user.read collection.read playlists.read playlists.write search.read"
KIND = "application/vnd.api+json"
GAP = 0.25          # seconds between questions
MAX_PAGES = 1000


class TidalError(Exception):
    pass


def seconds(text: str | None) -> float | None:
    """PT3M20S -> 200."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?", text or "")
    n = sum(float(x or 0) * k for x, k in zip(m.groups(), (86400, 3600, 60, 1))) if m else 0
    return n or None


def songs(page: dict) -> list[tuple[str, Wanted]]:
    """The tracks a page of a list points at, in its order."""
    got = {(x.get("type"), x.get("id")): x for x in page.get("included") or []}
    out = []
    for link in page.get("data") or []:
        t = got.get(("tracks", link.get("id")))
        a = (t or {}).get("attributes") or {}
        if link.get("type") != "tracks" or not a.get("title"):
            continue
        rel = (t.get("relationships") or {}).get
        names = [((got.get(("artists", x.get("id"))) or {}).get("attributes") or {}).get("name") for x in (rel("artists") or {}).get("data") or []]
        album = next((((got.get(("albums", x.get("id"))) or {}).get("attributes") or {}).get("title") for x in (rel("albums") or {}).get("data") or []), None)
        title = f"{a['title']} ({a['version']})" if a.get("version") and a["version"].lower() not in a["title"].lower() else a["title"]
        out.append((link["id"], Wanted(title, [n for n in names if n], album, seconds(a.get("duration")), added_at=when((link.get("meta") or {}).get("addedAt")))))
    return out


class Tidal:
    def __init__(self, settings, http, folder: Path):
        self.settings, self._http = settings, http
        self.path = Path(folder) / "tidal_token.json"
        self._pending: dict[str, str] = {}
        self._last = 0.0
        self._lock = asyncio.Lock()
        try:
            self._token = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            self._token = None

    # ---- signing in ----
    @property
    def connected(self) -> bool:
        return bool(self._token)

    @property
    def redirect_uri(self) -> str:
        return f"http://127.0.0.1:{self.settings.port}/api/tidal/callback"

    def status(self) -> dict:
        return {"connected": self.connected, "user": (self._token or {}).get("user"), "client_id_set": bool(self.settings.tidal_client_id), "redirect_uri": self.redirect_uri}

    def login_url(self) -> str:
        if not self.settings.tidal_client_id:
            raise TidalError("Paste your TIDAL app's Client ID first.")
        verifier, state = secrets.token_urlsafe(64)[:96], secrets.token_urlsafe(16)
        self._pending = {state: verifier}
        return AUTH_URL + "?" + urlencode({"client_id": self.settings.tidal_client_id, "response_type": "code", "redirect_uri": self.redirect_uri, "scope": SCOPES, "state": state,
                                           "code_challenge_method": "S256", "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()})

    async def finish(self, code: str, state: str) -> str:
        verifier = self._pending.pop(state, None)
        if not verifier:
            raise TidalError("That login link expired. Click Connect TIDAL in Pulsar again.")
        self._keep(await self._ask_token({"grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri, "code_verifier": verifier}))
        me = ((await self.call("GET", "/users/me")).get("data") or {})
        a = me.get("attributes") or {}
        self._token.update(user=a.get("username") or a.get("firstName") or "your account", country=a.get("country"))
        self._write()
        return self._token["user"]

    def disconnect(self) -> None:
        self._token = None
        self.path.unlink(missing_ok=True)

    def _keep(self, d: dict) -> None:
        old = self._token or {}
        self._token = {**old, "access_token": d["access_token"], "refresh_token": d.get("refresh_token") or old.get("refresh_token"), "expires_at": time.time() + int(d.get("expires_in", 3600)) - 60}
        self._write()

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._token), "utf-8")
        os.replace(tmp, self.path)

    async def _ask_token(self, form: dict) -> dict:
        try:
            r = await self._http().post(TOKEN_URL, data={**form, "client_id": self.settings.tidal_client_id}, timeout=20)
            d = r.json()
        except (httpx.HTTPError, ValueError):
            raise TidalError("Couldn't reach TIDAL. Check the connection and try again.")
        if r.status_code != 200 or "access_token" not in d:
            if form["grant_type"] == "refresh_token" and r.status_code in (400, 401):
                self.disconnect()
                raise TidalError("TIDAL signed Pulsar out. Connect TIDAL again.")
            raise TidalError(f"TIDAL login failed: {d.get('error_description') or d.get('error') or r.status_code}")
        return d

    # ---- asking ----
    async def _access(self) -> str:
        if not self._token:
            raise TidalError("Connect TIDAL first (Import music > TIDAL).")
        if time.time() >= self._token.get("expires_at", 0):
            self._keep(await self._ask_token({"grant_type": "refresh_token", "refresh_token": self._token.get("refresh_token")}))
        return self._token["access_token"]

    async def call(self, method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict:
        async with self._lock:
            for attempt in range(5):
                await asyncio.sleep(max(0.0, self._last + GAP - time.monotonic()))
                head = {"Authorization": f"Bearer {await self._access()}", "Accept": KIND, **({"Content-Type": KIND} if body else {})}
                try:
                    r = await self._http().request(method, API + path, params=params, headers=head, content=json.dumps(body) if body else None, timeout=25)
                except httpx.HTTPError:
                    raise TidalError("Couldn't reach TIDAL. Check the connection and try again.")
                self._last = time.monotonic()
                if r.status_code == 429 or (r.status_code >= 500 and method == "GET"):
                    try:
                        wait = float(r.headers.get("retry-after", 1 + attempt * 2))
                    except ValueError:
                        wait = 5
                    if wait > 60:
                        break
                    await asyncio.sleep(wait)
                    continue
                if r.status_code == 401 and attempt == 0:
                    self._token["expires_at"] = 0
                    continue
                if r.status_code >= 400:
                    if r.status_code == 403:
                        raise TidalError("TIDAL refused. Check that your TIDAL app has the scopes Pulsar asks for, then connect again.")
                    raise TidalError(f"TIDAL answered {r.status_code}")
                try:
                    return r.json() if r.content else {}
                except ValueError:
                    raise TidalError("TIDAL sent an answer Pulsar can't read")
        raise TidalError("TIDAL asked Pulsar to slow down. Try again in a few minutes.")

    async def _pages(self, path: str, params: dict | None = None):
        params = {**({"countryCode": self._token["country"]} if (self._token or {}).get("country") else {}), **(params or {})}
        for _ in range(MAX_PAGES):
            page = await self.call("GET", path, params)
            yield page
            cursor = ((page.get("links") or {}).get("meta") or {}).get("nextCursor")
            if not cursor or params.get("page[cursor]") == cursor:
                return
            params = {**params, "page[cursor]": cursor}

    async def items(self, path: str) -> list[tuple[str, Wanted]]:
        return [s async for page in self._pages(path, {"include": "items,items.artists,items.albums"}) for s in songs(page)]

    async def library(self, skip: set[str] = frozenset()) -> tuple[list[Wanted], list[Listed]]:
        """(liked tracks, playlists you made), without Pulsar's own copies."""
        liked, lists = [w for _, w in await self.items("/userCollectionTracks/me/relationships/items")], []
        async for page in self._pages("/playlists", {"filter[owners.id]": "me"}):
            for p in page.get("data") or []:
                a = p.get("attributes") or {}
                if p["id"] in skip or a.get("numberOfTrackItems") == 0:
                    continue
                found = [w for _, w in await self.items(f"/playlists/{quote(p['id'])}/relationships/items")]
                if found:
                    lists.append(Listed(a.get("name") or "TIDAL playlist", found, url=f"https://tidal.com/playlist/{p['id']}", made_at=when(a.get("createdAt")), description=a.get("description") or ""))
        return liked, lists

    # ---- going out ----
    async def find(self, words: str) -> list[tuple[str, Wanted]]:
        params = {"include": "tracks,tracks.artists,tracks.albums"}
        if (self._token or {}).get("country"):
            params["countryCode"] = self._token["country"]
        return songs(await self.call("GET", f"/searchResults/{quote(words[:200], safe='')}/relationships/tracks", params))[:10]

    async def make(self, name: str) -> str:
        # TIDAL has no fully private setting for new playlists: unlisted means only people with the link.
        d = await self.call("POST", "/playlists", body={"data": {"type": "playlists", "attributes": {"name": name, "description": "Copied from Pulsar", "accessType": "UNLISTED"}}})
        new = (d.get("data") or {}).get("id")
        if not new:
            raise TidalError("TIDAL didn't make the playlist. Try again in a minute.")
        return new

    async def add(self, pid: str, ids: list[str]) -> None:
        await self.call("POST", f"/playlists/{quote(pid)}/relationships/items", body={"data": [{"id": i, "type": "tracks"} for i in ids], "meta": {"onDuplicates": "SKIP"}})
