"""Finds the helper programs yt-dlp needs, preferring the copies Pulsar ships with.

- Deno: YouTube requires a JavaScript runtime to unlock streams. The `deno` pip
  package bundles the official binary, so nothing has to be installed by hand.
- ffmpeg: needed to turn SoundCloud's HLS streams into a single playable file.
  The `imageio-ffmpeg` pip package bundles a static build.
"""
from __future__ import annotations

import functools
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
    return opts


def status() -> dict:
    return {"deno": deno_path(), "ffmpeg": ffmpeg_path()}
