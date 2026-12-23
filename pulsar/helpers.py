"""Newer YouTube helpers without waiting for a Pulsar update.

YouTube changes every few weeks and yt-dlp catches up within a day or so. Pulsar ships with one version;
this gets the newest from PyPI (the Python package index), checks it against PyPI's own fingerprint, and
puts it in data/helpers. It's used from the next start. One that won't load is thrown out, and the version
that came with Pulsar is used again.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import logging
import re
import shutil
import sys
import time
import zipfile
from importlib import metadata
from importlib.machinery import PathFinder
from pathlib import Path

import httpx

from . import pc

log = logging.getLogger("pulsar.helpers")

PYPI = "https://pypi.org/pypi/{}/json"
FILES = "https://files.pythonhosted.org/"
CHECK_EVERY = 12 * 3600
MODULES = ("yt_dlp", "yt_dlp_ejs")
IN_USE = {"version": None, "shipped": None}


def numbers(v: str | None) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))


class _Finder:
    """Looks in the helpers folder first, also in the packaged app, which looks inside itself first."""

    def __init__(self, folder: Path):
        self.folder = str(folder)

    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] not in MODULES:
            return None
        return PathFinder.find_spec(name, path if "." in name else [self.folder], target)


def _shipped() -> str | None:
    try:
        return metadata.version("yt-dlp")
    except metadata.PackageNotFoundError:
        return None


def activate(data_dir: Path) -> str | None:
    """Before anything uses yt-dlp: switch to the newest good copy in data/helpers, if it's newer."""
    base = Path(data_dir) / "helpers"
    IN_USE["shipped"] = IN_USE["version"] = _shipped()
    ready = sorted((p for p in base.glob("yt-dlp-*") if p.is_dir() and not (p / "bad").exists()), key=lambda p: numbers(p.name), reverse=True) if base.is_dir() else []
    for folder in ready:
        version = folder.name.removeprefix("yt-dlp-")
        if numbers(version) <= numbers(IN_USE["shipped"]):
            break
        finder = _Finder(folder)
        sys.meta_path.insert(0, finder)
        sys.path.insert(0, str(folder))  # its version number is read from here
        for m in [m for m in sys.modules if m.split(".")[0] in MODULES]:
            del sys.modules[m]
        try:
            importlib.invalidate_caches()
            got = importlib.import_module("yt_dlp.version").__version__
            importlib.import_module("yt_dlp").YoutubeDL({"quiet": True})
            if numbers(got) != numbers(version):
                raise ImportError(f"it says it's {got}")
            IN_USE["version"] = version
            log.info("Using yt-dlp %s", version)
            return version
        except Exception as e:
            log.warning("yt-dlp %s doesn't work here, going back: %s", version, e)
            sys.meta_path.remove(finder)
            sys.path.remove(str(folder))
            for m in [m for m in sys.modules if m.split(".")[0] in MODULES]:
                del sys.modules[m]
            (folder / "bad").write_text(str(e)[:500], encoding="utf-8")
    return None


def _wheel(client: httpx.Client, package: str, version: str | None = None) -> tuple[str, str, str, dict]:
    """(version, address, sha256, everything PyPI said) of a package's pure-Python wheel."""
    d = client.get(PYPI.format(f"{package}/{version}" if version else package))
    d.raise_for_status()
    d = d.json()
    for f in d["urls"]:
        if f["packagetype"] == "bdist_wheel" and f["filename"].endswith("-none-any.whl") and f["url"].startswith(FILES) and not f.get("yanked"):
            return d["info"]["version"], f["url"], f["digests"]["sha256"], d
    raise RuntimeError(f"PyPI has no {package} for this computer")


def _unpack(client: httpx.Client, url: str, sha: str, to: Path) -> None:
    data = client.get(url).raise_for_status().content
    if hashlib.sha256(data).hexdigest() != sha:
        raise RuntimeError("The download didn't match PyPI's fingerprint, so it was thrown away")
    tmp = to / "wheel.zip"
    tmp.write_bytes(data)
    with zipfile.ZipFile(tmp) as z:
        if any(n.startswith(("/", "\\")) or ".." in Path(n).parts or ":" in n for n in z.namelist()):
            raise RuntimeError("That download isn't a normal package")
        z.extractall(to)
    tmp.unlink()


def update(data_dir: Path, client: httpx.Client | None = None) -> str | None:
    """Gets the newest yt-dlp if it's newer than any here. Returns its version, or None."""
    base = Path(data_dir) / "helpers"
    own = client is None
    client = client or httpx.Client(follow_redirects=True, timeout=60)
    try:
        version, url, sha, d = _wheel(client, "yt-dlp")
        folder = base / f"yt-dlp-{version}"
        if folder.exists() or numbers(version) <= numbers(IN_USE["version"] or IN_USE["shipped"] or _shipped()):
            return None
        need = d["info"].get("requires_python")
        if (m := re.search(r">=\s*(\d+)\.(\d+)", need or "")) and sys.version_info[:2] < (int(m[1]), int(m[2])):
            log.info("yt-dlp %s needs a newer Python than this Pulsar has", version)
            return None
        making = base / "making"
        shutil.rmtree(making, ignore_errors=True)
        making.mkdir(parents=True)
        _unpack(client, url, sha, making)
        # The part that solves YouTube's puzzles goes with one exact version.
        if m := next((m for r in d["info"].get("requires_dist") or [] if (m := re.match(r"yt-dlp-ejs\s*\(?==\s*([\w.]+)", r))), None):
            _, url, sha, _ = _wheel(client, "yt-dlp-ejs", m[1])
            _unpack(client, url, sha, making)
        making.rename(folder)
        for old in sorted((p for p in base.glob("yt-dlp-*") if p.is_dir()), key=lambda p: numbers(p.name))[:-2]:
            if old.name != f"yt-dlp-{IN_USE['version']}":
                shutil.rmtree(old, ignore_errors=True)
        log.info("yt-dlp %s is ready for the next start", version)
        return version
    finally:
        if own:
            client.close()


class Helpers:
    def __init__(self, data_dir: Path, on_ready=None):
        self.data_dir = Path(data_dir)
        self.on_ready = on_ready
        self.waiting: str | None = None
        self.checked: float | None = None

    @property
    def auto(self) -> bool:
        return pc.load(self.data_dir).get("auto_helpers", True) is not False

    def status(self) -> dict:
        return {"auto": self.auto, "version": IN_USE["version"] or _shipped(), "shipped": IN_USE["shipped"], "waiting": self.waiting, "checked": self.checked}

    async def check(self) -> str | None:
        got = await asyncio.to_thread(update, self.data_dir)
        self.checked = time.time()
        if got:
            self.waiting = got
            if self.on_ready:
                self.on_ready()
        return got

    async def background(self) -> None:
        await asyncio.sleep(60)
        while True:
            if self.auto:
                try:
                    await self.check()
                except (httpx.HTTPError, RuntimeError, OSError, KeyError, ValueError, json.JSONDecodeError) as e:
                    log.info("Couldn't look for newer helpers: %s", e)
            await asyncio.sleep(CHECK_EVERY)
