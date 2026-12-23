"""What a profile may play: the parental controls (and Spotify's "Allow explicit content").

YouTube Music marks explicit songs. YouTube videos and SoundCloud don't mark anything, so nobody can
tell for those: they have their own switch, and with it off only songs that are known to be marked
(or not) are left. Your own files are always fine: you put them there.

This keeps honest people honest. Someone who can use the PC's files can get around it.
"""
from __future__ import annotations

from .models import Track

DEFAULT = {"explicit": True, "videos": True, "friends": True, "artists": []}
KID = {"explicit": False, "videos": False, "friends": False, "artists": []}
MAX_ARTISTS = 200


def clean(raw, start: dict | None = None) -> dict:
    out = {**DEFAULT, **(start or {})}
    raw = raw if isinstance(raw, dict) else {}
    for k in ("explicit", "videos", "friends"):
        if isinstance(raw.get(k), bool):
            out[k] = raw[k]
    if isinstance(raw.get("artists"), list):
        names = [str(a).strip()[:200] for a in raw["artists"] if str(a).strip()]
        out["artists"] = list(dict.fromkeys(names))[:MAX_ARTISTS]
    return out


def why_blocked(track: Track | dict, limits: dict) -> str | None:
    """None when it's fine to play, else what to tell the person."""
    from .db import _fold
    get = track.get if isinstance(track, dict) else lambda k: getattr(track, k)
    if limits.get("artists"):
        names = {_fold(a) for a in limits["artists"]}
        if any(_fold(a) in names for a in get("artists") or []):
            return "This artist is blocked on this profile"
    if get("source") == "local":
        return None
    explicit = get("explicit")
    if explicit and not limits.get("explicit", True):
        return "Explicit songs are off on this profile"
    if explicit is None and not limits.get("videos", True):
        return "Videos and songs with no explicit label are off on this profile"
    return None
