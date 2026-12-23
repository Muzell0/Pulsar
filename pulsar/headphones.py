"""Headphone presets: how thousands of headphones measure, and the equalizer that evens each one out.

They come from the AutoEq project (https://github.com/jaakkopasanen/AutoEq, MIT). Its list is fetched when you
first look for your headphones, and one small text file for the pair you pick.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from urllib.parse import quote, unquote

from .db import _fold

BASE = "https://raw.githubusercontent.com/jaakkopasanen/AutoEq/master/results/"
KEEP = 30 * 86400
LINE = re.compile(r"- \[(?P<name>.+)\]\(\./(?P<path>.+)\) by (?P<by>.+?)(?: on (?P<rig>.+))?$")
FILTER = re.compile(r"Filter \d+: ON (LSC|HSC|LS|HS|PK) Fc ([\d.]+) Hz Gain (-?[\d.]+) dB Q ([\d.]+)")
KINDS = {"LSC": "lowshelf", "LS": "lowshelf", "HSC": "highshelf", "HS": "highshelf", "PK": "peaking"}
BEST = ["oratory1990", "crinacle", "Rtings", "Innerfidelity"]  # whose measurements to offer first


class HeadphoneError(RuntimeError):
    pass


def read_index(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        if m := LINE.match(line.strip()):
            out.append({"name": m["name"], "path": unquote(m["path"]), "by": m["by"], "rig": m["rig"]})
    return out


def find(index: list[dict], q: str, limit: int = 30) -> list[dict]:
    words = _fold(q).split()
    if not words:
        return []
    got = [h for h in index if all(w in _fold(h["name"]) for w in words)]
    rank = lambda h: next((i for i, b in enumerate(BEST) if h["by"].startswith(b)), len(BEST))  # noqa: E731
    got.sort(key=lambda h: (not _fold(h["name"]).startswith(words[0]), len(h["name"]), h["name"], rank(h)))
    return got[:limit]


def read_profile(text: str) -> dict:
    """{"preamp": dB, "bands": [{type, freq, gain, q}]} from AutoEq's "ParametricEQ.txt"."""
    bands = [{"type": KINDS[k], "freq": float(f), "gain": float(g), "q": float(q)} for k, f, g, q in FILTER.findall(text)]
    if not bands:
        raise HeadphoneError("That preset can't be read")
    m = re.search(r"Preamp: (-?[\d.]+) dB", text)
    return {"preamp": float(m[1]) if m else 0.0, "bands": bands[:10]}


class Headphones:
    def __init__(self, data_dir: Path, http):
        self.path, self.http = Path(data_dir) / "headphones.md", http
        self._index: list[dict] = []

    async def _get(self, url: str) -> str:
        try:
            r = await self.http().get(url, timeout=20)
        except Exception as e:
            raise HeadphoneError("The headphone list couldn't be reached. Are you online?") from e
        if r.status_code != 200:
            raise HeadphoneError("The headphone list didn't answer. Try again in a bit.")
        return r.text

    async def index(self) -> list[dict]:
        if self._index:
            return self._index
        old = self.path.read_text(encoding="utf-8") if self.path.is_file() else ""
        if not old or time.time() - self.path.stat().st_mtime > KEEP:
            try:
                old = await self._get(BASE + "INDEX.md")
                self.path.write_text(old, encoding="utf-8")
            except HeadphoneError:
                if not old:
                    raise
        self._index = read_index(old)
        return self._index

    async def search(self, q: str) -> list[dict]:
        return find(await self.index(), q)

    async def profile(self, path: str) -> dict:
        h = next((h for h in await self.index() if h["path"] == path), None)  # only ever something on the list
        if not h:
            raise HeadphoneError("That isn't on the list")
        name = path.rsplit("/", 1)[-1]
        return {"name": h["name"], "by": h["by"], **read_profile(await self._get(f"{BASE}{quote(path)}/{quote(name)}%20ParametricEQ.txt"))}
