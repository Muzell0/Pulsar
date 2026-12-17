"""Settings, loaded from pulsar.toml with sane defaults, editable from the app.

Where pulsar.toml lives:
  - PULSAR_CONFIG environment variable, if set
  - running from source: pulsar.toml in the current folder or the project folder
  - the installed app (Pulsar.exe): %APPDATA%\\Pulsar\\pulsar.toml (made on first run)
"""
from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

COOKIE_BROWSERS = ("firefox", "chrome", "edge", "brave", "opera", "vivaldi")
PROJECT_ROOT = Path(__file__).resolve().parent.parent
FROZEN = bool(getattr(sys, "frozen", False))  # running as the packaged app


def app_home() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "Pulsar"


@dataclass
class Settings:
    host: str = "127.0.0.1"
    port: int = 8765
    # Folders scanned for local audio files.
    music_dirs: list[Path] = field(default_factory=lambda: [Path.home() / "Music"])
    # Where the database, downloads and caches live.
    data_dir: Path = field(default_factory=lambda: (app_home() if FROZEN else PROJECT_ROOT) / "data")
    # Shared secret for other devices. Leave empty when Pulsar only listens on 127.0.0.1.
    token: str = ""
    # "compat" prefers AAC/m4a so every browser (including iPhone Safari) can play it.
    # "best" takes the highest bitrate stream, usually Opus/webm.
    audio_quality: str = "compat"
    # Whisper model for making lyrics when none exist: off, base (fast), small, medium (best).
    whisper_model: str = "small"
    # Your own Spotify developer app's Client ID (Settings > Spotify). No secret needed.
    spotify_client_id: str = ""
    # Install waiting updates automatically when Pulsar quits.
    auto_update: bool = False
    # Play songs that came from Spotify in the Spotify app (Pulsar becomes the remote).
    spotify_playback: bool = False
    # A browser to borrow your YouTube sign-in from, for when YouTube asks to
    # "confirm you're not a bot". "pulsar" is Pulsar's own sign-in (signin.py). "" means off.
    youtube_cookies: str = ""
    # The file these settings came from (and get saved back to).
    path: Path | None = None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "pulsar.db"

    @property
    def shared(self) -> bool:
        return self.host not in ("127.0.0.1", "localhost", "::1")


def _find_config() -> Path | None:
    candidates = []
    if env := os.environ.get("PULSAR_CONFIG"):
        candidates.append(Path(env))
    if FROZEN:
        candidates.append(app_home() / "pulsar.toml")
    else:
        candidates += [Path.cwd() / "pulsar.toml", PROJECT_ROOT / "pulsar.toml"]
    for c in candidates:
        if c.is_file():
            return c
    return None


def default_config_path() -> Path:
    if env := os.environ.get("PULSAR_CONFIG"):
        return Path(env)
    return app_home() / "pulsar.toml" if FROZEN else PROJECT_ROOT / "pulsar.toml"


def load_settings(path: Path | None = None) -> Settings:
    s = Settings()
    path = path or _find_config()
    if path is None:
        s.path = default_config_path()
        return s
    s.path = path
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
    if "whisper_model" in raw:
        w = str(raw["whisper_model"]).lower()
        if w not in ("off", "base", "small", "medium"):
            raise ValueError("whisper_model must be off, base, small or medium")
        s.whisper_model = w
    if "spotify_client_id" in raw:
        s.spotify_client_id = str(raw["spotify_client_id"]).strip()
    if "auto_update" in raw:
        s.auto_update = bool(raw["auto_update"])
    if "spotify_playback" in raw:
        s.spotify_playback = bool(raw["spotify_playback"])
    if "youtube_cookies" in raw:
        b = str(raw["youtube_cookies"]).lower().strip()
        s.youtube_cookies = b if b in COOKIE_BROWSERS or b == "pulsar" else ""
    return s


def save_settings(s: Settings) -> Path:
    """Write the settings back to pulsar.toml (comments are not preserved)."""
    path = s.path or default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    def q(v: str) -> str:
        return '"' + str(v).replace("\\", "/").replace('"', '\\"') + '"'

    lines = [
        "# Pulsar settings. You can also change these from Settings inside the app.",
        f"music_dirs = [{', '.join(q(p) for p in s.music_dirs)}]",
        f"host = {q(s.host)}",
        f"port = {int(s.port)}",
        f"token = {q(s.token)}",
        f"audio_quality = {q(s.audio_quality)}",
        f"whisper_model = {q(s.whisper_model)}",
        f"spotify_client_id = {q(s.spotify_client_id)}",
        f"auto_update = {'true' if s.auto_update else 'false'}",
        f"spotify_playback = {'true' if s.spotify_playback else 'false'}",
        f"youtube_cookies = {q(s.youtube_cookies)}",
        f"data_dir = {q(s.data_dir)}",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    s.path = path
    return path


def _resolve(base: Path, value: str) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(str(value))))
    return p if p.is_absolute() else (base / p).resolve()
