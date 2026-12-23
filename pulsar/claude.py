"""Let Claude control Pulsar: a small MCP server, so any Claude chat can search your library, play music,
build playlists and read your stats.

It's off until you turn it on. The address itself is the secret (long and random), and works in two places:
Claude Code on this PC, and any Claude chat as a custom connector once you also open that one address to the
internet (Tailscale Funnel). It can't delete anything, change settings, or read your messages.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import re
import secrets
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

import httpx

from . import __version__, say
from .importers import Wanted, acceptable, score
from .models import Track
from .securelink import LinkError, SecureLink

log = logging.getLogger("pulsar.claude")

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
ABOUT = ("Pulsar is the user's own music player. Songs can be given as an id from an earlier answer or as \"Title by Artist\". "
         "Look at their stats, history or library before you suggest music, and say which songs weren't found.")


class ToolError(Exception):
    pass


def _tool(name: str, title: str, about: str, /, look: bool = False, **props) -> dict:
    need = [k for k, v in props.items() if v.pop("need", False)]
    return {"name": name, "title": title, "description": about, "inputSchema": {"type": "object", "properties": props, "required": need, "additionalProperties": False},
            "annotations": {"title": title, "readOnlyHint": look, "destructiveHint": False, "openWorldHint": False}}


SONGS = {"type": "array", "items": {"type": "string", "maxLength": 300}, "minItems": 1, "maxItems": 100, "description": "Song ids, or \"Title by Artist\"."}
WHOLE = lambda about, most: {"type": "integer", "minimum": 1, "maximum": most, "description": about}  # noqa: E731
TOOLS = [
    _tool("now_playing", "What's playing", "What's playing, how far in, and what comes next.", look=True),
    _tool("search", "Search for music", "Search the user's own library first, then YouTube Music.", look=True,
          query={"type": "string", "minLength": 1, "maxLength": 200, "need": True}, mine_only={"type": "boolean", "description": "Only songs the user already has."}),
    _tool("play", "Play songs", "Play these songs now, or after the one that's on, or at the end of the queue.",
          songs={**SONGS, "need": True}, when={"type": "string", "enum": ["now", "next", "later"], "default": "now"}),
    _tool("play_playlist", "Play a playlist", "Play one of the user's playlists by name, or \"Liked Songs\".",
          name={"type": "string", "maxLength": 200, "need": True}, shuffle={"type": "boolean"}),
    _tool("control", "Control the player", "Pause, resume, skip, go back, set the volume (0 to 100), like the song that's on, or set a sleep timer in minutes.",
          action={"type": "string", "enum": ["pause", "resume", "next", "previous", "volume", "like", "sleep"], "need": True}, value={"type": "number", "minimum": 0, "maximum": 600}),
    _tool("list_playlists", "List playlists", "The user's playlists with their size.", look=True),
    _tool("get_playlist", "Read a playlist", "The songs in a playlist, or in \"Liked Songs\".", look=True,
          name={"type": "string", "maxLength": 200, "need": True}, limit=WHOLE("How many songs, 100 if left out.", 500)),
    _tool("create_playlist", "Make a playlist", "Make a new playlist from these songs. Says which weren't found.",
          name={"type": "string", "minLength": 1, "maxLength": 120, "need": True}, songs={**SONGS, "need": True}, description={"type": "string", "maxLength": 1000}),
    _tool("add_to_playlist", "Add to a playlist", "Add songs to a playlist the user already has. Songs that are in it stay there once.",
          name={"type": "string", "maxLength": 200, "need": True}, songs={**SONGS, "need": True}),
    _tool("listening_stats", "Listening stats", "Totals, top songs and top artists for the last so many days, from every app the user brought in.", look=True, days=WHOLE("30 if left out. 36500 for all time.", 36500)),
    _tool("history", "Listening history", "What was played, newest first. Give a day to look at that day.", look=True,
          day={"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$", "description": "YYYY-MM-DD"}, limit=WHOLE("50 if left out.", 200)),
]


class Claude:
    def __init__(self, st, link: SecureLink):
        self.st, self.link = st, link
        self.path = Path(st.settings.data_dir) / "claude.json"
        try:
            self.data = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.seen: OrderedDict[str, Track] = OrderedDict()  # songs in earlier answers, so an id is enough
        self.last = 0.0
        self.public: str | None = None

    # ---- on, off, and where ----
    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data), "utf-8")
        os.replace(tmp, self.path)

    @property
    def on(self) -> bool:
        return bool(self.data.get("on") and self.data.get("key"))

    def right(self, key: str) -> bool:
        return self.on and hmac.compare_digest(key.encode(), self.data["key"].encode())

    def turn(self, on: bool) -> None:
        if not on:
            self.close_outside()
        self.data = {**self.data, "on": on, "key": self.data.get("key") or secrets.token_urlsafe(32)}
        self._save()

    def new_key(self) -> None:
        self.close_outside()
        self.data["key"] = secrets.token_urlsafe(32)
        self._save()

    def status(self) -> dict:
        here = f"http://127.0.0.1:{self.st.settings.port}/claude/{self.data.get('key')}"
        return {"on": self.on, "command": f"claude mcp add --transport http --scope user pulsar {here}" if self.on else None, "public": self._outside() if self.on else None, "last": self.last or None}

    def _spot(self) -> str:
        return f"/claude/{self.data['key']}"

    def _outside(self) -> str | None:
        """The internet address, when Tailscale Funnel has it open."""
        self.public = None
        if self.link._find():
            serving = self.link._json("funnel", "status", "--json")
            for at, web in (serving.get("Web") or {}).items():
                if self._spot() in (web.get("Handlers") or {}) and (serving.get("AllowFunnel") or {}).get(at):
                    self.public = f"https://{at.removesuffix(':443')}{self._spot()}"
        return self.public

    def open_outside(self) -> None:
        """One address of Pulsar on the internet, and only that one: everything else stays closed."""
        s = self.link.status()
        if not s["tailscale"] or not s["ready"]:
            raise LinkError("Install Tailscale on this PC and sign in first. It's free for yourself.", "https://tailscale.com/download")
        if self._outside():
            return
        used = {int(k) for k in (self.link._json("serve", "status", "--json").get("TCP") or {}) if str(k).isdigit()}
        port = next((p for p in (8443, 10000, 443) if p not in used), None)  # never one that already shows something: a port is public or it isn't
        if not port:
            raise LinkError("Tailscale is already using every port it can open")
        _, out = self.link._run(["funnel", "--bg", f"--https={port}", f"--set-path={self._spot()}", f"http://127.0.0.1:{self.st.settings.port}{self._spot()}"])
        if not self._outside():
            page = re.search(r"https://login\.tailscale\.com/\S+", out)
            log.warning("tailscale funnel: %s", out[:500].replace(self.data["key"], "…"))
            raise LinkError("Tailscale wants you to allow Funnel once. Allow it on the page that opens, then try again." if page else "Tailscale didn't open it. Turn on Funnel in Tailscale's admin page, then try again.",
                            page[0] if page else "https://login.tailscale.com/admin/acls")

    def close_outside(self) -> None:
        if self.data.get("key") and (url := self._outside()):
            port = m[1] if (m := re.match(r"https://[^/:]+:(\d+)/", url)) else "443"
            self.link._run(["funnel", f"--https={port}", f"--set-path={self._spot()}", "off"])
            self.public = None

    # ---- talking to Claude (JSON-RPC over plain POSTs) ----
    async def answer(self, m) -> dict | None:
        """The answer to one message. None when it doesn't want one."""
        if not isinstance(m, dict) or m.get("jsonrpc") != "2.0" or not isinstance(m.get("method"), str):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Not a JSON-RPC request"}}
        if "id" not in m:
            return None
        ok = lambda r: {"jsonrpc": "2.0", "id": m["id"], "result": r}  # noqa: E731
        bad = lambda code, text: {"jsonrpc": "2.0", "id": m["id"], "error": {"code": code, "message": text}}  # noqa: E731
        what, p = m["method"], m.get("params") if isinstance(m.get("params"), dict) else {}
        if what == "initialize":
            asked = p.get("protocolVersion")
            return ok({"protocolVersion": asked if asked in VERSIONS else VERSIONS[0], "capabilities": {"tools": {}},
                       "serverInfo": {"name": "pulsar", "title": "Pulsar", "version": __version__}, "instructions": ABOUT})
        if what == "ping":
            return ok({})
        if what == "tools/list":
            return ok({"tools": TOOLS})
        if what != "tools/call":
            return bad(-32601, f"Pulsar doesn't know {what[:60]}")
        tool, args = next((t for t in TOOLS if t["name"] == p.get("name")), None), p.get("arguments") or {}
        if not tool:
            return bad(-32602, "No such tool")
        self.last = time.time()
        try:
            self._check(tool["inputSchema"], args)
            d = await getattr(self, f"_{tool['name']}")(**args)
            return ok({"content": [{"type": "text", "text": json.dumps(d, ensure_ascii=False)}]})
        except (ToolError, say.Unclear, ValueError) as e:
            words = str(e)
        except Exception:
            log.exception("Claude asked for %s", tool["name"])
            words = "Pulsar couldn't do that. Its log says why."
        return ok({"content": [{"type": "text", "text": words}], "isError": True})

    @staticmethod
    def _check(schema: dict, args) -> None:
        if not isinstance(args, dict):
            raise ToolError("Arguments have to be an object")
        for k in schema["required"]:
            if k not in args:
                raise ToolError(f"{k} is missing")
        kinds = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list}
        for k, v in args.items():
            s = schema["properties"].get(k)
            if not s:
                raise ToolError(f"There's no {k}")
            if not isinstance(v, kinds[s["type"]]) or (isinstance(v, bool) and s["type"] != "boolean"):
                raise ToolError(f"{k} has to be a {s['type']}")
            if "enum" in s and v not in s["enum"]:
                raise ToolError(f"{k} has to be one of {', '.join(s['enum'])}")
            if isinstance(v, (int, float)) and not s.get("minimum", v) <= v <= s.get("maximum", v):
                raise ToolError(f"{k} has to be from {s['minimum']} to {s['maximum']}")
            if isinstance(v, str) and (len(v) > s.get("maxLength", 300) or len(v.strip()) < s.get("minLength", 0) or not re.search(s.get("pattern", ""), v)):
                raise ToolError(f"{k} isn't right")
            if isinstance(v, list) and (not 1 <= len(v) <= s["maxItems"] or not all(isinstance(x, str) and 0 < len(x) <= 300 for x in v)):
                raise ToolError(f"{k} has to be 1 to {s['maxItems']} songs as text")

    # ---- songs ----
    def _song(self, t: Track, **more) -> dict:
        self.seen[t.id] = t
        self.seen.move_to_end(t.id)
        while len(self.seen) > 5000:
            self.seen.popitem(last=False)
        return {"id": t.id, "title": t.title, "artist": t.artist_line, **({"album": t.album} if t.album else {}), **more}

    async def _find(self, songs: list[str]) -> tuple[list[Track], list[str]]:
        found, missing = [], []
        for text in songs:
            t = self.seen.get(text) or (None if re.match(r"(yt|sc|local|pod):", text) else await self._named(text))
            found.append(t) if t else missing.append(text)
        return found, missing

    async def _named(self, text: str) -> Track | None:
        title, _, artist = text.rpartition(" by ")
        if not title:
            title, artist = text, ""
        want, plain = Wanted(title, [artist] if artist else [], None, None), f"{title} {artist}".strip()
        for options in (lambda: self._mine(plain), lambda: self.st.youtube.search(plain, limit=6)):
            try:
                good = [t for t in await options() if (acceptable(want, t) if artist else say._norm(t.title) == say._norm(title))]
            except Exception as e:
                log.info("Search for Claude: %s", e)
                continue
            if good:
                return max(good, key=lambda t: score(want, t))
        return None

    async def _mine(self, q: str) -> list[Track]:
        return [h["track"] if isinstance(h["track"], Track) else Track(**h["track"]) for h in self.st.db.search_library(q[:200], 20)]

    def _list(self, name: str) -> tuple[str, list[Track], dict | None]:
        if say._norm(name) in ("liked", "liked songs", "likes"):
            return "Liked Songs", self.st.db.likes(), None
        p = say.closest(name, say._playlists(self.st), 0.72)
        if not p:
            raise ToolError(f"There's no playlist called {name}")
        full = self.st.db.playlist(p["id"])
        return p["name"], full["tracks"], full

    # ---- the tools ----
    async def _now_playing(self) -> dict:
        p = self.st.player
        return {"playing": p.playing, "song": self._song(p.current) if p.current else None, "seconds_in": round(p.live_position()),
                "volume": round(p.volume * 100), "next": [self._song(t) for t in p.queue[p.index + 1:p.index + 6]], "device": p.output is not None}

    async def _search(self, query: str, mine_only: bool = False) -> dict:
        out = {"yours": [self._song(t) for t in await self._mine(query)]}
        if not mine_only:
            out["youtube_music"] = [self._song(t) for t in await self.st.youtube.search(query, limit=10)]
        return out

    async def _play(self, songs: list[str], when: str = "now") -> dict:
        found, missing = await self._find(songs)
        if not found:
            raise ToolError("None of those songs were found")
        p = self.st.player
        {"now": p.play, "next": p.play_next, "later": p.add}[when](found)
        return {"added": [self._song(t) for t in found], "not_found": missing, **self._nobody()}

    def _nobody(self) -> dict:
        return {} if self.st.player.output else {"note": "Pulsar isn't open anywhere, so it starts when the user opens it."}

    async def _play_playlist(self, name: str, shuffle: bool = False) -> dict:
        title, tracks, full = self._list(name)
        if not tracks:
            raise ToolError(f"{title} is empty")
        self.st.player.play(tracks, None if shuffle else 0, shuffle=shuffle, source={"href": f"#/playlist/{full['id']}" if full else "#/liked", "title": title, "kind": "Playlist"})
        return {"playing": title, "songs": len(tracks), **self._nobody()}

    async def _control(self, action: str, value: float | None = None) -> dict:
        p = self.st.player
        if action == "volume":
            if value is None or value > 100:
                raise ToolError("The volume goes from 0 to 100")
            p.set_volume(value / 100)
            return {"done": f"Volume {round(value)}"}
        return {"done": await say.do(self.st, f"sleep {int(value or 30)}" if action == "sleep" else action)}

    async def _list_playlists(self) -> dict:
        return {"playlists": [{"name": p["name"], "songs": p.get("count"), "from": p.get("origin")} for p in self.st.db.playlists()], "liked_songs": len(self.st.db.likes())}

    async def _get_playlist(self, name: str, limit: int = 100) -> dict:
        title, tracks, _ = self._list(name)
        return {"name": title, "total": len(tracks), "songs": [self._song(t) for t in tracks[:limit]]}

    async def _create_playlist(self, name: str, songs: list[str], description: str = "") -> dict:
        found, missing = await self._find(songs)
        if not found:
            raise ToolError("None of those songs were found, so no playlist was made")
        r = await self._app("POST", "/api/playlists", {"name": name, "description": description, "tracks": [t.model_dump() for t in found]})
        self.st.player._broadcast({"type": "synced"})  # open pages read the library again
        return {"made": name, "id": r.get("id"), "songs": len(found), "not_found": missing}

    async def _add_to_playlist(self, name: str, songs: list[str]) -> dict:
        title, _, full = self._list(name)
        found, missing = await self._find(songs)
        if not found:
            raise ToolError("None of those songs were found")
        if full is None:
            raise ToolError("Liked Songs is the user's own list. Make a playlist instead.")
        r = await self._app("POST", f"/api/playlists/{full['id']}/tracks", {"tracks": [t.model_dump() for t in found], "duplicates": "skip"})
        self.st.player._broadcast({"type": "synced"})
        return {"playlist": title, "added": r.get("added", len(found)), "not_found": missing}

    async def _listening_stats(self, days: int = 30) -> dict:
        since = time.time() - days * 86400
        plays = [p for p in self.st.past.plays() if p.at >= since]
        from .past import top
        songs, artists = top(plays, 25)
        return {"days": days, "plays": len(plays), "hours": round(sum(p.seconds for p in plays) / 3600, 1),
                "top_songs": [{"title": p.title, "artist": p.artist, "plays": n} for p, n in songs], "top_artists": [{"artist": a, "plays": n} for a, n in artists]}

    async def _history(self, day: str = "", limit: int = 50) -> dict:
        plays = self.st.past.plays()
        if day:
            start = datetime.strptime(day, "%Y-%m-%d").timestamp()
            plays = [p for p in plays if start <= p.at < start + 86400]
        return {"plays": [{"at": datetime.fromtimestamp(p.at).strftime("%Y-%m-%d %H:%M"), "title": p.title, "artist": p.artist, "app": p.app} for p in reversed(plays[-limit:])]}

    async def _app(self, method: str, path: str, body: dict) -> dict:
        """The same doors the app itself uses, with the same rules (read-only playlists, kid profiles)."""
        async with httpx.AsyncClient(transport=httpx.ASGITransport(self.st.app, client=("127.0.0.1", 0)), base_url="http://127.0.0.1") as c:
            r = await c.request(method, path, json=body)
        if r.status_code >= 400:
            d = r.json().get("detail")
            raise ToolError(d if isinstance(d, str) else "Pulsar didn't take that")
        return r.json()
