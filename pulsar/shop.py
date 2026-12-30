"""The plugin shop: plugins that are in Pulsar's own repository, to add from inside Pulsar. Like the look gallery
(looks.py), the list is a file there, so a new one shows up without an update.

The list says what every file should be (its sha256). A plugin whose files aren't exactly that isn't added.
After changing something in examples/plugins: python -m pulsar.shop"""
from __future__ import annotations

import hashlib
import io
import json
import re
import time
import zipfile
from pathlib import Path

import httpx

from .plugins import ID, PluginError

RAW = "https://raw.githubusercontent.com/Muzell0/Pulsar/main/"
OURS = Path(__file__).parent / "web" / "shop.json"
FRESH = 12 * 3600
MOST = 5_000_000  # bytes in one plugin
NAME = re.compile(r"(?!.*(?:^|/)\.)[\w.-]+(?:/[\w.-]+)*")


def entry(folder: Path) -> dict:
    about = json.loads((folder / "plugin.json").read_text("utf-8"))
    files = {}
    for f in sorted(folder.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts:
            files[f.relative_to(folder).as_posix()] = hashlib.sha256(_as_kept(f)).hexdigest()
    return {"id": folder.name, **{k: about.get(k, "") for k in ("name", "about", "version", "by")}, "files": files}


def _as_kept(f: Path) -> bytes:
    """The way Git keeps it: a Windows checkout can have other line ends."""
    raw = f.read_bytes()
    return raw.replace(b"\r\n", b"\n") if f.suffix in (".py", ".js", ".json", ".css", ".svg", ".md") else raw


def clean(raw) -> list[dict]:
    out = []
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict) or not isinstance(x.get("name"), str) or not ID.fullmatch(str(x.get("id") or "")):
            continue
        files = x.get("files")
        if not isinstance(files, dict) or "plugin.json" not in files or len(files) > 60 or not all(NAME.fullmatch(n) and isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h) for n, h in files.items()):
            continue
        out.append({"id": x["id"], **{k: str(x.get(k) or "")[:300] for k in ("name", "about", "version", "by")}, "files": files})
    return out[:300]


class Shop:
    def __init__(self, st):
        self.st = st
        self.got: list[dict] = []
        self.at = 0.0

    async def all(self, now: bool = False) -> list[dict]:
        if now or time.time() - self.at > FRESH:
            self.at = time.time()  # one try every so often, also when it fails
            try:
                r = await self.st.http.get(RAW + "pulsar/web/shop.json", timeout=6)
                self.got = clean(r.json()) if r.status_code == 200 else self.got
            except (httpx.HTTPError, ValueError):
                pass
        return self.got or clean(json.loads(OURS.read_text("utf-8")))

    async def shelf(self) -> list[dict]:
        """The list, with what you have of it."""
        have = {p["id"]: p["version"] for p in self.st.plugins.list()}
        return [{**{k: v for k, v in x.items() if k != "files"}, "program": "plugin.py" in x["files"], "have": x["id"] in have, "newer": x["id"] in have and have[x["id"]] != x["version"]} for x in await self.all()]

    async def add(self, pid: str) -> str:
        x = next((x for x in await self.all() if x["id"] == pid), None)
        if not x:
            raise PluginError("That one isn't in the shop anymore")
        box, size = io.BytesIO(), 0
        with zipfile.ZipFile(box, "w") as z:
            for name, sha in x["files"].items():
                try:
                    r = await self.st.http.get(f"{RAW}examples/plugins/{pid}/{name}", timeout=20)
                except httpx.HTTPError as e:
                    raise PluginError("GitHub isn't answering. Are you online?") from e
                if r.status_code != 200:
                    raise PluginError(f"GitHub didn't have all of it ({r.status_code}). Try again in a bit.")
                size += len(r.content)
                if size > MOST:
                    raise PluginError("That one is too big")
                if hashlib.sha256(r.content).hexdigest() != sha:
                    await self.all(now=True)  # it may have been changed a moment ago
                    raise PluginError("Its files aren't what the shop says they should be, so nothing was added. If it was just updated, try again in a few minutes.")
                z.writestr(f"{pid}/{name}", r.content)
        return self.st.plugins.add(box.getvalue(), f"{pid}.zip")


if __name__ == "__main__":
    home = Path(__file__).parent.parent / "examples" / "plugins"
    OURS.write_text(json.dumps([entry(f) for f in sorted(home.iterdir()) if (f / "plugin.json").is_file()], indent=1) + "\n", "utf-8", newline="\n")
