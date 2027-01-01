"""Settings, loaded from pulsar.toml with sane defaults, editable from the app.

Where pulsar.toml lives:
  - PULSAR_CONFIG environment variable, if set
  - running from source: pulsar.toml in the current folder or the project folder
  - the installed app (Pulsar.exe): %APPDATA%\\Pulsar\\pulsar.toml (made on first run)
"""
from __future__ import annotations

import logging
import os
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("pulsar.config")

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
    tidal_client_id: str = ""
    # Install waiting updates automatically when Pulsar quits.
    auto_update: bool = False
    # Play songs that came from Spotify in the Spotify app (Pulsar becomes the remote).
    spotify_playback: bool = False
    # A browser to borrow your YouTube sign-in from, for when YouTube asks to
    # "confirm you're not a bot". "pulsar" is Pulsar's own sign-in (signin.py). "" means off.
    youtube_cookies: str = ""
    # The ntfy server friends' notes go through (friends.py). Friends must all use the same one.
    friends_relay: str = "https://ntfy.sh"
    # Other names this Pulsar may be opened by, like one your own reverse proxy gives it (guard.py).
    allowed_hosts: list[str] = field(default_factory=list)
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


def _read(path: Path) -> dict:
    """What's in the file. One with a mistake in it never stops Pulsar: it's put aside as pulsar.toml.broken,
    and every setting in it that still makes sense is used."""
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")  # some editors put a mark in front
    except UnicodeDecodeError:
        text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "cp1252", "replace")
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        log.warning("There's a mistake in %s (%s). Using what's readable. The file as it was is next to it, as %s.broken", path, e, path.name)
    raw: dict = {}
    text = text.replace("\r\n", "\n")  # Notepad's line endings: half of one left on a line would make that line unreadable too
    for part in re.split(r"^(?=[A-Za-z_]+[ \t]*=)", text, flags=re.M):
        first = part.split("\n", 1)[0]
        for t in (part, part.replace("\\", "/"), first, first.replace("\\", "/")):  # C:\Music in quotes is the usual mistake
            try:
                raw |= tomllib.loads(t)
                break
            except tomllib.TOMLDecodeError:
                continue
    if not raw.get("token"):
        raw.pop("host", None)  # without its secret, Pulsar is only open to this PC
    try:
        path.with_name(path.name + ".broken").write_bytes(data)
    except OSError as e:
        log.warning("Couldn't put it aside: %s", e)
    return raw


def load_settings(path: Path | None = None) -> Settings:
    s = Settings()
    path = path or _find_config()
    if path is None:
        s.path = default_config_path()
        return s
    s.path = path
    raw = _read(path)
    base = path.parent
    if "host" in raw:
        s.host = str(raw["host"])
    if "port" in raw:
        s.port = int(raw["port"]) if re.fullmatch(r"\d{1,5}", str(raw["port"])) else s.port
    if "music_dirs" in raw:
        s.music_dirs = [_resolve(base, p) for p in ([raw["music_dirs"]] if isinstance(raw["music_dirs"], str) else raw["music_dirs"])]
    if "data_dir" in raw:
        s.data_dir = _resolve(base, raw["data_dir"])
    if "token" in raw:
        s.token = str(raw["token"])
    if "audio_quality" in raw:
        q = str(raw["audio_quality"]).lower()
        if q not in ("compat", "best"):
            log.warning("audio_quality must be 'compat' or 'best', not %s", q)
        else:
            s.audio_quality = q
    if "whisper_model" in raw:
        w = str(raw["whisper_model"]).lower()
        if w not in ("off", "base", "small", "medium"):
            log.warning("whisper_model must be off, base, small or medium, not %s", w)
        else:
            s.whisper_model = w
    if "spotify_client_id" in raw:
        s.spotify_client_id = str(raw["spotify_client_id"]).strip()
    if "tidal_client_id" in raw:
        s.tidal_client_id = str(raw["tidal_client_id"]).strip()
    if "auto_update" in raw:
        s.auto_update = bool(raw["auto_update"])
    if "spotify_playback" in raw:
        s.spotify_playback = bool(raw["spotify_playback"])
    if "youtube_cookies" in raw:
        b = str(raw["youtube_cookies"]).lower().strip()
        s.youtube_cookies = b if b in COOKIE_BROWSERS or b == "pulsar" else ""
    if "friends_relay" in raw:
        relay = str(raw["friends_relay"]).strip().rstrip("/")
        if not relay.startswith(("https://", "http://")):
            log.warning("friends_relay must be a web address, like https://ntfy.sh, not %s", relay)
        else:
            s.friends_relay = relay
    if "allowed_hosts" in raw:
        s.allowed_hosts = [str(h).strip() for h in ([raw["allowed_hosts"]] if isinstance(raw["allowed_hosts"], str) else raw["allowed_hosts"]) if str(h).strip()]
    return s


def settings_text(s: Settings, leave: tuple = ()) -> str:
    """The settings as pulsar.toml, one line each. leave: settings that don't go in."""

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
        *([f"tidal_client_id = {q(s.tidal_client_id)}"] if s.tidal_client_id else []),
        f"auto_update = {'true' if s.auto_update else 'false'}",
        f"spotify_playback = {'true' if s.spotify_playback else 'false'}",
        f"youtube_cookies = {q(s.youtube_cookies)}",
        *([f"friends_relay = {q(s.friends_relay)}"] if s.friends_relay != Settings.friends_relay else []),
        *([f"allowed_hosts = [{', '.join(q(h) for h in s.allowed_hosts)}]"] if s.allowed_hosts else []),
        f"data_dir = {q(s.data_dir)}",
        "",
    ]
    return "\n".join(ln for ln in lines if ln.split(" = ")[0] not in leave)


def save_settings(s: Settings) -> Path:
    """Write the settings back to pulsar.toml (comments are not preserved)."""
    path = s.path or default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(settings_text(s), encoding="utf-8")
    s.path = path
    return path


def move_old_install() -> str | None:
    """First run of the installed app (Pulsar-Setup.exe) on a PC that had the install.bat copy.

    That copy kept its settings and data in its own folder (%LOCALAPPDATA%\\Pulsar\\app).
    The installed app keeps them in %APPDATA%\\Pulsar, so they're moved over once:
    library, downloads, sign-ins and settings. Moving within one drive is instant.
    Returns what was moved, or None when there was nothing to do.
    """
    import shutil

    if not FROZEN or os.environ.get("PULSAR_CONFIG"):
        return None
    home = app_home()
    old = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Pulsar" / "app"
    if (home / "pulsar.toml").exists() or (home / "data").exists():
        return None  # already set up
    old_toml, old_data = old / "pulsar.toml", old / "data"
    if not old_toml.is_file() and not old_data.is_dir():
        return None
    home.mkdir(parents=True, exist_ok=True)
    s = load_settings(old_toml) if old_toml.is_file() else Settings()
    if not old_toml.is_file() or "data_dir" not in _read(old_toml):
        s.data_dir = old_data  # that copy's default: data next to the code
    moved = []
    if s.data_dir.resolve() == old_data.resolve() and old_data.is_dir():
        shutil.move(str(old_data), str(home / "data"))
        s.data_dir = home / "data"
        moved.append("library and downloads")
    s.path = home / "pulsar.toml"
    save_settings(s)  # a data folder somewhere else (your own choice) stays where it is
    moved.append("settings")
    try:
        (old / "MOVED.txt").write_text(
            "Pulsar is installed properly now, and your library and settings moved to %APPDATA%\\Pulsar.\n"
            "You can delete this folder.\n", encoding="utf-8")
    except OSError:
        pass
    return " and ".join(moved)


def _resolve(base: Path, value: str) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(str(value))))
    return p if p.is_absolute() else (base / p).resolve()
