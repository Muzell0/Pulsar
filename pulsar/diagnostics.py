"""Troubleshooting: a step-by-step YouTube check, helper updates, and the log file.

The YouTube check runs each step songs go through (search, unlock the stream,
download the first bit of audio) and reports exactly which one fails and why,
with the full error rather than the short one the player shows.
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
import threading
import time
from importlib import metadata
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .sources import tools

log = logging.getLogger("pulsar.diagnostics")

TEST_QUERY = "Nirvana Heart-Shaped Box"
FALLBACK_VIDEO = "dQw4w9WgXcQ"
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def setup_logging(data_dir: Path) -> Path:
    """Log to the console and to data/pulsar.log (kept small: 3 files of 1 MB)."""
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "pulsar.log"
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs whole addresses, and some hold a key
    if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        fh = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    if not any(type(h) is logging.StreamHandler for h in root.handlers) and sys.stderr:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
    _hear_everything()
    return path


def _hear_everything() -> None:
    """Errors Python would only print, where nobody looks: the log and Settings > Debugging get them too (trace.py's LogTap)."""
    def crashed(kind, err, tb):
        if issubclass(kind, KeyboardInterrupt):
            return sys.__excepthook__(kind, err, tb)
        log.critical("Pulsar stopped", exc_info=(kind, err, tb))

    def thread_ended(a):
        if a.exc_type is not SystemExit:
            log.error("%s stopped", a.thread.name if a.thread else "A background job", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))

    def unheard(a):
        try:
            log.warning("%s: %s", a.err_msg or "Ignored while cleaning up", type(a.object).__name__, exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
        except Exception:  # Python is closing: there may be no log left
            pass
    sys.excepthook, threading.excepthook, sys.unraisablehook = crashed, thread_ended, unheard


def _version(pkg: str) -> str:
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError:
        return "not installed"


def _deno_version() -> str:
    path = tools.deno_path()
    if not path:
        return "not found"
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW)
        return (out.stdout.splitlines() or ["?"])[0]
    except Exception as e:
        return f"found but won't run: {e}"


async def youtube_check(app_state) -> dict:
    steps: list[dict] = []

    def add(name: str, ok: bool, detail: str, started: float) -> None:
        steps.append({"name": name, "ok": ok, "detail": detail[:900], "ms": round((time.time() - started) * 1000)})

    t = time.time()
    versions = {
        "pulsar": __import__("pulsar").__version__,
        "yt-dlp": _version("yt-dlp"),
        "yt-dlp-ejs": _version("yt-dlp-ejs"),
        "ytmusicapi": _version("ytmusicapi"),
        "deno": await asyncio.to_thread(_deno_version),
        "python": sys.version.split()[0],
    }
    add("Helpers", "not" not in versions["deno"] and versions["yt-dlp"] != "not installed",
        ", ".join(f"{k} {v}" for k, v in versions.items()), t)

    yt = app_state.youtube
    video = FALLBACK_VIDEO
    t = time.time()
    try:
        hits = await yt.search(TEST_QUERY, limit=3)
        if hits:
            video = hits[0].id[3:]
        add("Search YouTube Music", bool(hits), f"{len(hits)} results, testing with {hits[0].title if hits else video}", t)
    except Exception as e:
        add("Search YouTube Music", False, str(e), t)

    t = time.time()
    track_id = f"yt:{video}"
    try:
        yt.forget(track_id)
        stream = await yt.resolve(track_id, force=True)
        host = stream.url.split("/")[2] if "://" in stream.url else "?"
        warn = f". yt-dlp warned: {' / '.join(stream.warnings)}" if stream.warnings else ""
        add("Unlock the audio stream (yt-dlp + Deno)", True, f"{stream.mime} from {host}{warn}", t)
    except Exception as e:
        cause = e.__cause__ or e
        add("Unlock the audio stream (yt-dlp + Deno)", False, f"{e}\n\nFull error: {cause}", t)
        return {"ok": False, "steps": steps, "versions": versions}

    t = time.time()
    direct_ok = False
    try:
        headers = {**stream.headers, "Range": "bytes=0-65535"}
        r = await app_state.http.get(stream.url, headers=headers, timeout=20)
        direct_ok = r.status_code in (200, 206) and len(r.content) > 1000
        add("Stream audio directly", direct_ok, f"YouTube answered {r.status_code} with {len(r.content):,} bytes", t)
    except Exception as e:
        add("Stream audio directly", False, f"{type(e).__name__}: {e}", t)

    if not direct_ok:  # what Pulsar falls back to: yt-dlp's own downloader
        t = time.time()
        from .models import Track

        try:
            path = await app_state.downloads.ensure(Track(id=track_id, source="youtube", title="Pulsar test"))
            size = Path(path).stat().st_size
            app_state.youtube.download_mode = True
            add("Download with yt-dlp instead (Pulsar's fallback)", size > 10_000,
                f"Got {size / 1e6:.1f} MB. Songs will play this way, starting a second or two later.", t)
            steps[-2]["fallback_ok"] = True
        except Exception as e:
            add("Download with yt-dlp instead (Pulsar's fallback)", False, str(e), t)

    works = steps[-1]["ok"]
    return {"ok": works, "steps": steps, "versions": versions}


def update_helpers(data_dir: Path | None = None) -> dict:
    if data_dir and getattr(sys, "frozen", False):  # the installed app has no pip: helpers.py
        from . import helpers
        had = helpers.IN_USE["version"]
        got = helpers.update(data_dir)
        return {"changed": {"yt-dlp": f"{had} to {got}"} if got else {}, "restart_needed": bool(got)}
    """pip install -U the YouTube pieces. They change every few weeks as YouTube does."""
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe" and python.with_name("python.exe").exists():
        python = python.with_name("python.exe")
    before = {p: _version(p) for p in ("yt-dlp", "ytmusicapi", "yt-dlp-ejs")}
    r = subprocess.run(
        [str(python), "-m", "pip", "install", "--upgrade", "--quiet", "--disable-pip-version-check",
         "yt-dlp[default]", "ytmusicapi"],
        capture_output=True, text=True, timeout=600, creationflags=NO_WINDOW,
    )
    if r.returncode != 0:
        tail = (r.stderr or r.stdout).strip().splitlines()[-3:]
        raise RuntimeError("Updating failed: " + " ".join(tail))
    # metadata caches per process; read fresh versions from pip itself
    after = {}
    for p in before:
        out = subprocess.run([str(python), "-m", "pip", "show", p], capture_output=True, text=True,
                             timeout=60, creationflags=NO_WINDOW).stdout
        after[p] = next((line.split(":", 1)[1].strip() for line in out.splitlines() if line.startswith("Version:")), "?")
    changed = {p: f"{before[p]} to {after[p]}" for p in before if before[p] != after[p]}
    return {"changed": changed, "restart_needed": bool(changed)}
