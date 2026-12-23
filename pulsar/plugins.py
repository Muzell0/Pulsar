"""Plugins: small add-ons people can write, for a new place to find songs or a new page.

A plugin is a folder in the data folder's `plugins`, with a plugin.json ({"name", "about", "version", "by"}) and
one or both of:
- plugin.py with `def setup(pulsar)`, which gets an Api (below)
- page.js with `export default function (main, api)`, which draws a page in Pulsar

A new plugin does nothing until you turn it on, on the PC itself: it's a program, and it can do what Pulsar can.
One that breaks is reported in Settings and never takes Pulsar down with it. examples/plugins has two to start from.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib.util
import inspect
import io
import json
import logging
import re
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Callable

import httpx

from . import webfetch
from .models import Track

log = logging.getLogger("pulsar.plugins")

ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
FILES = {".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".woff2": "font/woff2"}
PATIENCE = 20  # seconds a plugin gets to answer


class PluginError(Exception):
    pass


async def _run(fn: Callable, *args):
    r = fn(*args) if inspect.iscoroutinefunction(fn) else await asyncio.to_thread(fn, *args)
    return await r if inspect.isawaitable(r) else r


class Api:
    """What a plugin's setup() gets."""

    def __init__(self, st, pid: str, folder: Path):
        self._st, self.id, self.folder = st, pid, folder
        self.log = logging.getLogger(f"pulsar.plugin.{pid}")
        self._search: tuple[str, Callable] | None = None
        self._audio: Callable | None = None
        self._answers: dict[str, Callable] = {}
        self._song: list[Callable] = []

    @property
    def http(self) -> httpx.AsyncClient:
        """For the internet: `r = await pulsar.http.get(url)`."""
        return self._st.http

    @property
    def player(self):
        return self._st.player

    @property
    def db(self):
        """Your library: likes(), playlists(), plays()…"""
        return self._st.db

    def search(self, name: str, find: Callable) -> None:
        """A new place in Search. find(words) gives [{"id", "title", "artists", "album", "duration", "cover", "url"}]."""
        self._search = (str(name)[:40], find)

    def audio(self, where: Callable) -> None:
        """where(id) gives a found song's web address or a file's path."""
        self._audio = where

    def on_song(self, tell: Callable) -> None:
        """tell(song) each time a song starts."""
        self._song.append(tell)

    def answer(self, name: str, fn: Callable) -> None:
        """page.js asks with api.ask(name, {…}). fn gets that object and gives back anything JSON can hold."""
        self._answers[name] = fn

    def songs(self, found) -> list[Track]:
        """Song dicts as Tracks, with ids that belong to this plugin."""
        out = []
        for d in list(found or [])[:100]:
            if not isinstance(d, dict) or not d.get("id") or not d.get("title") or len(sid := str(d["id"]).encode()) > 600:
                continue
            who, long = d.get("artists") or [], d.get("duration")
            link = lambda k: d[k] if isinstance(d.get(k), str) and d[k].startswith(("https://", "http://")) else None  # noqa: E731, B023
            out.append(Track(id=f"plug:{self.id}:{base64.urlsafe_b64encode(sid).decode().rstrip('=')}", source="plugin", title=str(d["title"])[:300], artists=[str(a)[:200] for a in ([who] if isinstance(who, str) else who)][:10],
                             album=str(d["album"])[:300] if d.get("album") else None, duration=float(long) if isinstance(long, (int, float)) else None, cover=link("cover"), url=link("url")))
        return out


class Plugins:
    def __init__(self, st, data_dir: Path):
        self.st, self.folder, self.file = st, Path(data_dir) / "plugins", Path(data_dir) / "plugins.json"
        try:
            self.on: list[str] = [p for p in json.loads(self.file.read_text("utf-8"))["on"] if ID.fullmatch(p)]
        except (OSError, ValueError, KeyError, TypeError):
            self.on = []
        self.live: dict[str, Api] = {}
        self.wrong: dict[str, str] = {}

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({"on": self.on}), "utf-8")

    # ---- what's there ----
    def _about(self, pid: str) -> dict | None:
        try:
            d = json.loads((self.folder / pid / "plugin.json").read_text("utf-8"))
        except (OSError, ValueError):
            return None
        return {k: str(d.get(k) or "")[:300] for k in ("name", "about", "version", "by")} if isinstance(d, dict) and d.get("name") else None

    def list(self) -> list[dict]:
        out = []
        for f in sorted(self.folder.iterdir() if self.folder.is_dir() else []):
            if f.is_dir() and ID.fullmatch(f.name) and (d := self._about(f.name)):
                api = self.live.get(f.name)
                out.append({"id": f.name, **d, "on": f.name in self.on, "wrong": self.wrong.get(f.name), "page": f.name in self.on and (f / "page.js").is_file(),
                            "search": api._search[0] if api and api._search and api._audio else None})
        return out

    # ---- on and off ----
    def start(self) -> None:
        for pid in self.on:
            self._load(pid)

    def _load(self, pid: str) -> None:
        self.live.pop(pid, None)
        self.wrong.pop(pid, None)
        code = self.folder / pid / "plugin.py"
        api = Api(self.st, pid, self.folder / pid)
        if code.is_file():
            try:
                spec = importlib.util.spec_from_file_location(f"pulsar_plugin_{pid.replace('-', '_')}", code)
                module = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = module
                spec.loader.exec_module(module)
                module.setup(api)
            except (Exception, SystemExit) as e:
                self._broke(pid, e)
                return
        self.live[pid] = api

    def _broke(self, pid: str, e: BaseException) -> None:
        log.warning("The plugin %s: %s", pid, e, exc_info=e)
        self.wrong[pid] = f"{type(e).__name__}: {e}"[:300]

    def turn(self, pid: str, on: bool) -> None:
        if not ID.fullmatch(pid) or not self._about(pid):
            raise PluginError("That plugin isn't there anymore")
        self.on = [p for p in self.on if p != pid] + ([pid] if on else [])
        self._save()
        if on:
            self._load(pid)
        else:
            self.live.pop(pid, None)
            self.wrong.pop(pid, None)

    def add(self, raw: bytes, name: str) -> str:
        """A plugin as a zip: its folder, or the files themselves."""
        try:
            z = zipfile.ZipFile(io.BytesIO(raw))
        except zipfile.BadZipFile:
            raise PluginError("That isn't a zip file")
        files = [i for i in z.infolist() if not i.is_dir() and "__MACOSX" not in i.filename]
        head = next((i.filename for i in sorted(files, key=lambda i: i.filename.count("/")) if i.filename.rsplit("/", 1)[-1] == "plugin.json"), None)
        if head is None:
            raise PluginError("There's no plugin.json in that zip, so it isn't a Pulsar plugin")
        if len(files) > 500 or sum(i.file_size for i in files) > 50_000_000:
            raise PluginError("That zip is too big for a plugin")
        top = head[:-len("plugin.json")]
        pid = re.sub(r"[^a-z0-9]+", "-", (top.rstrip("/").rsplit("/", 1)[-1] or name.rsplit(".", 1)[0]).lower()).strip("-")[:40]
        if not ID.fullmatch(pid):
            raise PluginError("The plugin's folder needs a name")
        home = self.folder / pid
        new = self.folder / f".{pid}.new"
        shutil.rmtree(new, ignore_errors=True)
        try:
            for i in files:
                if not i.filename.startswith(top):
                    continue
                to = (new / i.filename[len(top):]).resolve()
                if not to.is_relative_to(new.resolve()):
                    raise PluginError("That zip has files that want to be somewhere else, so it wasn't added")
                to.parent.mkdir(parents=True, exist_ok=True)
                to.write_bytes(z.read(i))
            try:
                ok = isinstance(json.loads((new / "plugin.json").read_text("utf-8")).get("name"), str)
            except (ValueError, AttributeError):
                ok = False
            if not ok:
                raise PluginError("Its plugin.json has no name in it")
            if home.exists():  # a newer version: off until you say so again, and whatever it saved itself stays
                if pid in self.on:
                    self.turn(pid, False)
                shutil.copytree(new, home, dirs_exist_ok=True)
            else:
                new.rename(home)
        finally:
            shutil.rmtree(new, ignore_errors=True)
        return pid

    def remove(self, pid: str) -> None:
        if not ID.fullmatch(pid) or not self._about(pid):
            raise PluginError("That plugin isn't there anymore")
        self.turn(pid, False)
        shutil.rmtree(self.folder / pid)

    # ---- using them ----
    async def _ask(self, pid: str, fn: Callable, *args):
        try:
            async with asyncio.timeout(PATIENCE):
                return await _run(fn, *args)
        except TimeoutError:
            raise PluginError("The plugin took too long to answer")
        except Exception as e:
            self._broke(pid, e)
            raise PluginError(f"The plugin ran into a problem: {e}"[:300])

    async def find(self, pid: str, words: str) -> list[Track]:
        api = self.live.get(pid)
        if not api or not api._search:
            raise PluginError("That plugin is off")
        return api.songs(await self._ask(pid, api._search[1], words))

    async def ask(self, pid: str, name: str, body: dict):
        api = self.live.get(pid)
        if not api or name not in api._answers:
            raise PluginError("That plugin doesn't answer that")
        return await self._ask(pid, api._answers[name], body)

    async def where(self, track_id: str) -> str | Path:
        """Where a plugin's song is: a web address, or a file."""
        _, pid, sid = track_id.split(":", 2) if track_id.count(":") >= 2 else ("", "", "")
        api = self.live.get(pid)
        if not api or not api._audio:
            raise PluginError("The plugin this song came from is off")
        try:
            sid = base64.urlsafe_b64decode(sid + "=" * (-len(sid) % 4)).decode()
        except ValueError:
            raise PluginError("The plugin couldn't find that song")
        got = await self._ask(pid, api._audio, sid)
        if isinstance(got, str) and got.startswith(("http://", "https://")):
            return got
        if got and Path(got).is_file():
            return Path(got)
        raise PluginError("The plugin couldn't find that song")

    async def download(self, track_id: str, folder: Path) -> Path:
        got = await self.where(track_id)
        name = "plug_" + hashlib.sha256(track_id.encode()).hexdigest()[:32]
        if isinstance(got, Path):
            to = folder / f"{name}{got.suffix}"
            await asyncio.to_thread(shutil.copyfile, got, to)
            return to
        try:
            r = await webfetch.get(self.st.http, got)
        except (httpx.HTTPError, webfetch.NotPublic) as e:
            raise PluginError("The song's site isn't answering") from e
        try:
            kind = (r.headers.get("content-type") or "").split(";")[0]
            if r.status_code != 200:
                raise PluginError(f"The song's site answered {r.status_code}")
            ext = {"audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/ogg": ".ogg", "audio/flac": ".flac", "audio/x-flac": ".flac", "audio/wav": ".wav", "audio/webm": ".webm"}.get(kind, ".mp3")
            part, to = folder / f"{name}.part", folder / f"{name}{ext}"
            with open(part, "wb") as f:
                async for chunk in r.aiter_bytes(256 * 1024):
                    f.write(chunk)
                    if f.tell() > 600_000_000:
                        raise PluginError("That file is too big")
            part.replace(to)
            return to
        except httpx.HTTPError as e:
            raise PluginError("The song's site stopped answering") from e
        finally:
            (folder / f"{name}.part").unlink(missing_ok=True)
            await r.aclose()

    def song_started(self, t: Track) -> None:
        loop = getattr(self.st, "loop", None)
        for pid, api in list(self.live.items()):
            for tell in api._song:
                async def go(pid=pid, tell=tell):
                    try:
                        await self._ask(pid, tell, t.model_dump())
                    except PluginError as e:
                        log.info("%s: %s", pid, e)
                if loop:
                    asyncio.run_coroutine_threadsafe(go(), loop)

    def page_file(self, pid: str, name: str) -> Path | None:
        """page.js and what it needs. Never the Python or anything a plugin saved."""
        if pid not in self.on or not ID.fullmatch(pid):
            return None
        root = (self.folder / pid).resolve()
        f = (root / name).resolve()
        ok = f.is_relative_to(root) and f.suffix in FILES and f.is_file() and (f.name == "page.js" or f.relative_to(root).parts[0] == "web")
        return f if ok else None
