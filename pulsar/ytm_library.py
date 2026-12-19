"""Your YouTube Music library, read with the YouTube sign-in Pulsar already has.

Settings > YouTube sign-in keeps a cookies.txt (Netscape format). The same cookies
open YouTube Music's own library pages, so ytmusicapi can list your liked songs and
your playlists without a second sign-in. No password or Google API key is involved:
it's the same thing the YouTube Music website asks for when you open your library.
"""
from __future__ import annotations

import asyncio
import logging

from .models import Track

log = logging.getLogger("pulsar.ytmusic")

# Playlists every account has that aren't really "yours" (Liked Music, Episodes for later).
SKIP_PLAYLISTS = {"LM", "SE"}


class LibraryError(Exception):
    pass


def cookie_header(netscape_text: str) -> str:
    """The youtube.com cookies from a cookies.txt, as one Cookie header."""
    pairs: dict[str, str] = {}
    for line in (netscape_text or "").splitlines():
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        elif not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        domain, name, value = parts[0].lstrip("."), parts[5], parts[6].strip()
        if domain == "youtube.com" or domain.endswith(".youtube.com"):
            pairs[name] = value
    return "; ".join(f"{k}={v}" for k, v in pairs.items())


def headers(netscape_text: str) -> dict:
    cookie = cookie_header(netscape_text)
    if "__Secure-3PAPISID=" not in cookie:
        raise LibraryError(
            "Your YouTube sign-in is missing the cookie YouTube Music needs. "
            "Sign in again under Settings > YouTube sign-in, then try once more.")
    return {
        "cookie": cookie,
        # ytmusicapi only checks that this is a SAPISIDHASH header, then makes a fresh one per request.
        "authorization": "SAPISIDHASH 0_0",
        "x-goog-authuser": "0",
        "origin": "https://music.youtube.com",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    }


def _tracks(items, to_track) -> list[Track]:
    out, seen = [], set()
    for it in items or []:
        t = to_track(it)
        if t and t.id not in seen:
            seen.add(t.id)
            out.append(t)
    return out


def read(netscape_text: str, ytm_factory=None) -> tuple[list[Track], list[tuple[str, str, list[Track]]]]:
    """(liked songs, [(playlist name, playlist id, songs)]). Blocking; run it in a thread."""
    from .sources.youtube import to_track

    if ytm_factory is None:
        from ytmusicapi import YTMusic

        ytm_factory = YTMusic
    try:
        ytm = ytm_factory(auth=headers(netscape_text))
        liked = ytm.get_liked_songs(limit=None)
        listed = ytm.get_library_playlists(limit=None)
    except LibraryError:
        raise
    except Exception as e:
        log.warning("Reading the YouTube Music library failed: %s", e)
        raise LibraryError(
            "YouTube Music didn't let Pulsar read your library. Your sign-in may have run out: "
            "sign in again under Settings > YouTube sign-in.") from e

    playlists = []
    for p in listed or []:
        pid = p.get("playlistId")
        if not pid or pid in SKIP_PLAYLISTS:
            continue
        try:
            full = ytm.get_playlist(pid, limit=None)
        except Exception as e:  # one broken playlist shouldn't stop the rest
            log.warning("Skipping YouTube Music playlist %s: %s", pid, e)
            continue
        playlists.append((p.get("title") or full.get("title") or "YouTube Music playlist", pid,
                          _tracks(full.get("tracks"), to_track)))
    return _tracks((liked or {}).get("tracks"), to_track), playlists


async def read_async(netscape_text: str, ytm_factory=None):
    return await asyncio.to_thread(read, netscape_text, ytm_factory)
