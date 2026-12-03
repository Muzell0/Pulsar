"""Settings, loaded from pulsar.toml (optional) with sane defaults.

Lookup order for the config file:
  1. the path in the PULSAR_CONFIG environment variable
  2. pulsar.toml in the current folder
  3. pulsar.toml next to the pulsar package (project root)
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Settings:
    host: str = "127.0.0.1"
    port: int = 8765
    # Folders scanned for local audio files.
    music_dirs: list[Path] = field(default_factory=lambda: [Path.home() / "Music"])
    # Where the SQLite database and caches live.
    data_dir: Path = PROJECT_ROOT / "data"
    # Optional shared secret. Leave empty when Pulsar only listens on 127.0.0.1.
    # Set it before exposing Pulsar to other devices (Tailscale, LAN).
    token: str = ""
    # "compat" prefers AAC/m4a so every browser (including iPhone Safari) can play it.
    # "best" takes the highest bitrate stream, usually Opus/webm.
    audio_quality: str = "compat"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "pulsar.db"


def _find_config() -> Path | None:
    candidates = []
    if env := os.environ.get("PULSAR_CONFIG"):
        candidates.append(Path(env))
    candidates += [Path.cwd() / "pulsar.toml", PROJECT_ROOT / "pulsar.toml"]
    for c in candidates:
        if c.is_file():
            return c
    return None


def load_settings(path: Path | None = None) -> Settings:
    s = Settings()
    path = path or _find_config()
    if path is None:
        return s
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    base = path.parent
    if "host" in raw:
        s.host = str(raw["host"])
    if "port" in raw:
        s.port = int(raw["port"])
    if "music_dirs" in raw:
        s.music_dirs = [_resolve(base, p) for p in raw["music_dirs"]]
    if "data_dir" in raw:
        s.data_dir = _resolve(base, raw["data_dir"])
    if "token" in raw:
        s.token = str(raw["token"])
    if "audio_quality" in raw:
        q = str(raw["audio_quality"]).lower()
        if q not in ("compat", "best"):
            raise ValueError("audio_quality must be 'compat' or 'best'")
        s.audio_quality = q
    return s


def _resolve(base: Path, value: str) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(str(value))))
    return p if p.is_absolute() else (base / p).resolve()
