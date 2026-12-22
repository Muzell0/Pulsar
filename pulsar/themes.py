"""Themes: the ones you saved, Spicetify's theme gallery, and importing color.ini files.

A Pulsar theme is a name and a handful of colors (the CSS variables in styles.css):
  night  panels (the main background)      star   text
  void   the gaps between panels           haze   secondary text
  deep   cards, hover, inputs              beam   accent (buttons, progress)
  heart  the like button
The page works out the rest (raised surfaces, dividers, text on the accent). Which
theme a device uses is kept on that device; the themes themselves are saved here so
every device can pick them.

Spicetify themes (github.com/spicetify/spicetify-themes) are made for the Spotify app.
Pulsar only takes their colors: each color.ini holds one or more color schemes.
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

GALLERY_REPO = "https://raw.githubusercontent.com/spicetify/spicetify-themes/master/"
GALLERY_PAGE = "https://github.com/spicetify/spicetify-themes/tree/master/"
GALLERY_TTL = 24 * 60 * 60
COLOR_KEYS = ("night", "void", "deep", "star", "haze", "beam", "heart")
SHARE_PREFIX = "pulsar-theme:"
MAX_THEMES = 200
_HEX = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")
_GITHUB_HOSTS = {"github.com", "raw.githubusercontent.com", "gist.githubusercontent.com"}


class ThemeError(ValueError):
    pass


def hex_color(value: str) -> str | None:
    """'1db954', '#1DB954' or 'fff' -> '#1db954' / '#ffffff'. Anything else -> None."""
    m = _HEX.match(str(value).strip())
    if not m:
        return None
    h = m.group(1).lower()
    return "#" + ("".join(c * 2 for c in h) if len(h) == 3 else h)


def parse_color_ini(text: str) -> dict[str, dict[str, str]]:
    """Spicetify's color.ini: [Scheme] sections of `key = hex ; comment`."""
    schemes: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    for raw in text.splitlines():
        line = raw.strip() if raw.strip().startswith("[") else raw.split(";", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and "]" in line:
            current = schemes.setdefault(line[1:line.index("]")].strip() or "Default", {})
        elif "=" in line and current is not None:
            key, _, value = line.partition("=")
            if color := hex_color(value):
                current[key.strip().lower()] = color
    return {name: c for name, c in schemes.items() if c}


def from_spicetify(c: dict[str, str]) -> dict[str, str]:
    """A Spicetify color scheme -> Pulsar's colors (missing ones are worked out by the page)."""
    out: dict[str, str] = {}
    main = c.get("main") or c.get("sidebar") or c.get("player")
    if main:
        out["night"] = main
    for key, fall in (("star", ("text",)), ("haze", ("subtext", "text")),
                      ("beam", ("button", "accent", "button-active", "notification"))):
        if v := next((c[k] for k in fall if c.get(k)), None):
            out[key] = v
    # the gaps: Spotify's sidebar or player color, when it differs from the main one
    edge = next((c[k] for k in ("sidebar", "player") if c.get(k) and c[k] != main), None)
    if edge:
        out["void"] = edge
    card = next((c[k] for k in ("card", "main-elevated", "main-secondary") if c.get(k) and c[k] != main), None)
    if card:
        out["deep"] = card
    if c.get("button-active") and c["button-active"] != out.get("beam"):
        out["heart"] = c["button-active"]
    if "night" in out and "star" not in out:  # some schemes only set the backgrounds and accent
        out["star"] = "#000000" if luminance(out["night"]) > 0.5 else "#ffffff"
    return out


def luminance(color: str) -> float:
    """0 (black) to 1 (white), as people see it."""
    n = int(color.lstrip("#"), 16)
    r, g, b = (n >> 16) & 255, (n >> 8) & 255, n & 255
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255


def clean_theme(raw: dict) -> dict:
    """Check a theme from the page or a share code; keeps only what Pulsar uses."""
    if not isinstance(raw, dict):
        raise ThemeError("That isn't a theme.")
    colors = {k: hex_color(v) for k, v in (raw.get("colors") or {}).items() if k in COLOR_KEYS}
    colors = {k: v for k, v in colors.items() if v}
    if not {"night", "star", "beam"} <= colors.keys():
        raise ThemeError("A theme needs at least a background, a text and an accent color.")
    base = raw.get("base") if raw.get("base") in BASES else "spotify"
    name = re.sub(r"\s+", " ", str(raw.get("name") or "My theme")).strip()[:60] or "My theme"
    source = str(raw.get("source") or "")[:200]
    return {"name": name, "base": base, "colors": colors, "source": source}


def decode_share(code: str) -> dict:
    """'pulsar-theme:<base64 JSON>' (Customize > Share) -> a theme."""
    body = code.strip()[len(SHARE_PREFIX):].strip()
    try:
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, json.JSONDecodeError):
        raise ThemeError("That share code is cut off or mistyped. Copy it again.")
    return clean_theme(data)


def github_raw_url(url: str) -> str:
    """Only GitHub links, turned into the raw file (github.com/u/r/blob/b/f -> raw.githubusercontent.com/u/r/b/f)."""
    u = urlparse(url.strip())
    if u.scheme != "https" or u.hostname not in _GITHUB_HOSTS:
        raise ThemeError("Paste a GitHub link to a color.ini file (github.com/...).")
    if u.hostname == "github.com":
        parts = u.path.strip("/").split("/")
        if len(parts) < 5 or parts[2] not in ("blob", "raw"):
            raise ThemeError("Open the color.ini file on GitHub and copy that page's link.")
        return f"https://raw.githubusercontent.com/{parts[0]}/{parts[1]}/{'/'.join(parts[3:])}"
    return url.strip()


# ---- your saved themes ------------------------------------------------------------
# The built-in looks (theme.js THEMES) a theme of yours can build on.
BASES = ("spotify", "pulsar", "midnight", "ytmusic", "soundcloud", "pandora", "applemusic", "tidal", "amazon", "deezer")


class ThemeStore:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "themes.json"

    def all(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _write(self, themes: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(themes, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def save(self, raw: dict) -> dict:
        theme = clean_theme(raw)
        themes = self.all()
        tid = str(raw.get("id") or "")
        old = next((t for t in themes if t.get("id") == tid), None)
        if old:
            old.update(theme, updated=time.time())
            theme = old
        else:
            if len(themes) >= MAX_THEMES:
                raise ThemeError(f"You have {MAX_THEMES} themes. Delete a few first.")
            theme = {"id": secrets.token_hex(4), **theme, "updated": time.time()}
            themes.append(theme)
        self._write(themes)
        return theme

    def delete(self, tid: str) -> bool:
        themes = self.all()
        keep = [t for t in themes if t.get("id") != tid]
        if len(keep) != len(themes):
            self._write(keep)
            self._write_gone({**self.gone(), tid: time.time()})
        return len(keep) != len(themes)

    # ---- syncing with your other PC (sync.py) ----
    @property
    def _gone_path(self) -> Path:
        return self.path.with_name("themes-gone.json")

    def gone(self) -> dict[str, float]:
        """Themes deleted here: id -> when."""
        try:
            data = json.loads(self._gone_path.read_text(encoding="utf-8"))
            return {str(k): float(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except (OSError, ValueError, AttributeError):
            return {}

    def _write_gone(self, gone: dict[str, float]) -> None:
        self._gone_path.parent.mkdir(parents=True, exist_ok=True)
        self._gone_path.write_text(json.dumps(gone), encoding="utf-8")

    def merge(self, theirs: list[dict], their_gone: dict[str, float]) -> int:
        """Another PC's themes: newer edits win, deletions carry over. Returns how many changed."""
        themes, gone = self.all(), self.gone()
        by_id = {t.get("id"): t for t in themes}
        changed = 0
        for t in theirs:
            tid = str(t.get("id") or "")
            if not tid or gone.get(tid, 0) >= float(t.get("updated") or 0):
                continue
            try:
                clean = {**clean_theme(t), "id": tid, "updated": float(t.get("updated") or 0)}
            except ThemeError:
                continue
            mine = by_id.get(tid)
            if mine is None and len(themes) < MAX_THEMES:
                themes.append(clean)
                by_id[tid] = clean
                changed += 1
            elif mine is not None and clean["updated"] > float(mine.get("updated") or 0):
                mine.clear()
                mine.update(clean)
                changed += 1
        for tid, at in their_gone.items():
            mine = by_id.get(tid)
            if mine is not None and float(mine.get("updated") or 0) <= at:
                themes.remove(mine)
                by_id.pop(tid)
                changed += 1
            if gone.get(tid, 0) < at:
                gone[tid] = at
        if changed:
            self._write(themes)
        if their_gone:
            self._write_gone(gone)
        return changed


# ---- Spicetify's gallery -------------------------------------------------------------
class Gallery:
    """spicetify-themes' manifest.json and every theme's color.ini, cached for a day."""

    def __init__(self, data_dir: Path, client_factory=None):
        self.cache = Path(data_dir) / "cache" / "spicetify-themes.json"
        self._client = client_factory or (lambda: httpx.AsyncClient(timeout=20, follow_redirects=True,
                                                                     headers={"User-Agent": "Pulsar"}))
        self._lock = asyncio.Lock()

    def _cached(self, fresh_only: bool) -> list[dict] | None:
        try:
            data = json.loads(self.cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if fresh_only and time.time() - data.get("at", 0) > GALLERY_TTL:
            return None
        return data.get("themes")

    async def themes(self, refresh: bool = False) -> list[dict]:
        async with self._lock:
            if not refresh and (hit := self._cached(fresh_only=True)) is not None:
                return hit
            try:
                themes = await self._fetch()
            except (httpx.HTTPError, ValueError) as e:
                if (old := self._cached(fresh_only=False)) is not None:
                    return old  # offline: yesterday's list is fine
                raise ThemeError("Couldn't reach GitHub for the theme gallery. Check your internet and try again.") from e
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            self.cache.write_text(json.dumps({"at": time.time(), "themes": themes}), encoding="utf-8")
            return themes

    async def _fetch(self) -> list[dict]:
        async with self._client() as client:
            r = await client.get(GALLERY_REPO + "manifest.json")
            r.raise_for_status()
            manifest = r.json()
            if not isinstance(manifest, list):
                raise ValueError("unexpected manifest")
            with_schemes = [m for m in manifest if isinstance(m, dict) and str(m.get("schemes") or "").endswith(".ini")]
            sem = asyncio.Semaphore(6)

            async def one(m: dict) -> dict | None:
                async with sem:
                    try:
                        ini = await client.get(GALLERY_REPO + m["schemes"])
                        ini.raise_for_status()
                    except httpx.HTTPError:
                        return None
                folder = m["schemes"].rsplit("/", 1)[0]
                schemes = [{"name": name, "colors": from_spicetify(c)} for name, c in parse_color_ini(ini.text).items()]
                schemes = [s for s in schemes if {"night", "star", "beam"} <= s["colors"].keys()]
                if not schemes:
                    return None
                preview = str(m.get("preview") or "")
                return {
                    "name": str(m.get("name") or folder)[:60],
                    "description": str(m.get("description") or "")[:300],
                    "authors": [str(a.get("name", "")) for a in m.get("authors") or [] if isinstance(a, dict)][:4],
                    "tags": [str(t) for t in m.get("tags") or []][:6],
                    "preview": GALLERY_REPO + preview if preview and "://" not in preview else "",
                    "page": GALLERY_PAGE + folder,
                    "folder": folder,
                    "schemes": schemes,
                }

            found = await asyncio.gather(*(one(m) for m in with_schemes))
        return [t for t in found if t]


async def read_import(text: str = "", url: str = "", client_factory=None) -> list[dict]:
    """Whatever was pasted, dropped or linked -> the themes in it (one per color scheme)."""
    if url:
        raw = github_raw_url(url)
        make = client_factory or (lambda: httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": "Pulsar"}))
        try:
            async with make() as client:
                r = await client.get(raw)
                r.raise_for_status()
        except httpx.HTTPError:
            raise ThemeError("Couldn't download that file from GitHub. Check the link.")
        text = r.text[:200_000]
        source = url.strip()
    else:
        source = ""
    text = (text or "").strip()
    if not text:
        raise ThemeError("Paste a color.ini, a Pulsar share code, or a GitHub link.")
    if text.startswith(SHARE_PREFIX):
        return [decode_share(text)]
    if text.startswith("{"):
        try:
            return [clean_theme(json.loads(text))]
        except json.JSONDecodeError:
            raise ThemeError("That theme file is broken.")
    schemes = parse_color_ini(text)
    themes = []
    for name, c in schemes.items():
        try:
            themes.append(clean_theme({"name": name, "colors": from_spicetify(c), "source": source}))
        except ThemeError:
            continue
    if not themes:
        raise ThemeError("No color schemes found. A Spicetify color.ini has [Name] sections with lines like main = 121212.")
    return themes
