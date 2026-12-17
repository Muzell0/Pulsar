"""Finds the helper programs yt-dlp needs, preferring the copies Pulsar ships with.

- Deno: YouTube requires a JavaScript runtime to unlock streams. The `deno` pip
  package bundles the official binary, so nothing has to be installed by hand.
- ffmpeg: needed to turn SoundCloud's HLS streams into a single playable file.
  The `imageio-ffmpeg` pip package bundles a static build.
"""
from __future__ import annotations

import functools
import io
import logging
import shutil
import sys
from pathlib import Path

log = logging.getLogger("pulsar.tools")


def _bundled(name: str) -> str | None:
    """Pulsar.exe ships helpers in its own bin folder."""
    base = getattr(sys, "_MEIPASS", None)
    if not base:
        return None
    for candidate in (Path(base) / "bin" / f"{name}.exe", Path(base) / "bin" / name):
        if candidate.is_file():
            return str(candidate)
    return None


@functools.cache
def deno_path() -> str | None:
    if found := _bundled("deno"):
        return found
    try:
        import deno  # type: ignore

        path = deno.find_deno_bin()
        if path:
            return str(path)
    except Exception:
        pass
    return shutil.which("deno")


@functools.cache
def ffmpeg_path() -> str | None:
    if found := _bundled("ffmpeg"):
        return found
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


# The YouTube sign-in yt-dlp uses (Settings > YouTube sign-in): a browser to read it
# from, or the text of Pulsar's own cookies.txt (signin.py). At most one is set.
_cookies_browser = ""
_cookie_text: str | None = None


def set_cookies_browser(name: str) -> None:
    global _cookies_browser, _cookie_text
    _cookies_browser = name or ""
    if _cookies_browser:
        _cookie_text = None


def set_cookie_text(text: str | None) -> None:
    global _cookies_browser, _cookie_text
    _cookie_text = text or None
    if _cookie_text:
        _cookies_browser = ""


def cookies_browser() -> str:
    return _cookies_browser


def signin_name() -> str:
    """Where the sign-in comes from, for messages: "Firefox", "Pulsar", or "" when off."""
    if _cookie_text:
        return "Pulsar"
    return _cookies_browser.title()


def check_cookies(browser: str) -> tuple[bool, str]:
    """Can yt-dlp read a YouTube sign-in from this browser? Says what it found, for the UI."""
    try:
        from yt_dlp.cookies import extract_cookies_from_browser

        jar = extract_cookies_from_browser(browser)
    except Exception as e:
        text = str(e).replace("ERROR: ", "").strip().splitlines()[0] if str(e).strip() else type(e).__name__
        if browser in ("chrome", "edge", "brave", "opera", "vivaldi") and ("decrypt" in text.lower() or "copy" in text.lower()):
            text += ". Chrome-based browsers lock their cookies while open on Windows; Firefox works best"
        return False, f"Couldn't read {browser.title()}'s cookies: {text[:200]}"
    names = {c.name for c in jar if c.domain.endswith("youtube.com")}
    from ..signin import signed_in

    if not signed_in(names):
        return False, f"{browser.title()} isn't signed in to YouTube. Sign in at youtube.com in {browser.title()}, close it, then try again."
    return True, f"Found your YouTube sign-in in {browser.title()}."


def ydl_base_options() -> dict:
    """Options every yt-dlp call in Pulsar shares."""
    runtimes: dict = {}
    if deno := deno_path():
        runtimes["deno"] = {"path": deno}
    else:
        runtimes["deno"] = {}
    runtimes["node"] = {}  # Node 22+ also works if it happens to be installed
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "js_runtimes": runtimes,
    }
    if ff := ffmpeg_path():
        opts["ffmpeg_location"] = ff
    if _cookies_browser:
        opts["cookiesfrombrowser"] = (_cookies_browser,)
    elif _cookie_text:
        # A fresh in-memory copy each time: yt-dlp rewrites its cookie file when it's
        # done, and several songs load at once, so the real file is never handed over.
        opts["cookiefile"] = io.StringIO(_cookie_text)
    return opts


def status() -> dict:
    return {"deno": deno_path(), "ffmpeg": ffmpeg_path()}
