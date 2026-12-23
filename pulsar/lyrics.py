"""Lyrics: synced lyrics from LRCLIB, or made on your PC with Whisper.

LRCLIB (lrclib.net) is a free, open lyrics database with timestamps; it needs
no account or key. When it has nothing for a song, Whisper can listen to the
song on your computer and write timed lyrics itself (see whisper.py).
Everything is cached in the database, so each song is looked up once.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

import httpx

from . import __version__
from .db import Database
from .models import Track

log = logging.getLogger("pulsar.lyrics")

LRCLIB = "https://lrclib.net/api"
USER_AGENT = f"Pulsar/{__version__} (personal music player; https://github.com/Muzell0/Pulsar)"
RETRY_MISSING_AFTER = 7 * 24 * 3600  # look again for songs that had no lyrics last week

# Junk YouTube adds to titles that lyrics sites don't have.
_NOISE = re.compile(
    r"\s*[\(\[\{][^\)\]\}]*\b(official|lyrics?|lyric video|audio|video|visualizer|music video|mv|hd|hq|4k|"
    r"remaster(ed)?|explicit|clean|color coded|live|performance)\b[^\)\]\}]*[\)\]\}]",
    re.I,
)
_FEAT = re.compile(r"\s*[\(\[]?\s*\b(feat\.?|ft\.?|featuring)\s+[^\)\]]*[\)\]]?", re.I)
_SUFFIX = re.compile(r"\s+-\s+((\d{4}\s+)?(remaster(ed)?|live|radio edit|mono|stereo|single version|bonus track)).*$", re.I)


@dataclass
class Query:
    title: str
    artist: str
    album: str | None
    duration: float | None


def build_query(t: Track) -> Query:
    title = _SUFFIX.sub("", _FEAT.sub("", _NOISE.sub("", t.title))).strip(" -|")
    artist = t.artists[0] if t.artists else ""
    artist = re.sub(r"\s*(- Topic|VEVO)$", "", artist, flags=re.I).strip()
    # Videos (no album) are often titled "Artist - Song" and uploaded by some channel.
    if " - " in title and not t.album:
        left, right = (x.strip() for x in title.split(" - ", 1))
        if left and right:
            artist, title = left, right
    return Query(title=title.strip(), artist=artist, album=t.album, duration=t.duration)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def _seconds(m: str, s: str) -> float:
    return round(int(m) * 60 + float(s.replace(":", ".")), 2)


def _stamp(t: float) -> str:
    m, s = divmod(round(max(0.0, t), 2), 60)
    return f"{int(m):02d}:{s:05.2f}"


def parse_lrc(text: str) -> list[dict]:
    """'[01:02.34] words' -> [{"t": 62.34, "text": "words"}], sorted by time."""
    lines = []
    for raw in (text or "").splitlines():
        stamps = re.findall(r"\[(\d+):(\d+(?:[.:]\d+)?)\]", raw)
        rest = re.sub(r"\[[^\]]*\]", "", raw).strip()
        sung = [[_seconds(m, s), w] for m, s, w in re.findall(r"<(\d+):(\d+(?:[.:]\d+)?)>([^<]*)", rest) if w.strip()]
        words = re.sub(r"\s+", " ", re.sub(r"<\d+:\d+(?:[.:]\d+)?>", "", rest)).strip()
        for m, s in stamps:
            line = {"t": _seconds(m, s), "text": words}
            if len(sung) > 1 and len(stamps) == 1:
                line["words"] = sung  # when each word is sung, for karaoke
            lines.append(line)
    lines.sort(key=lambda x: x["t"])
    return lines


def to_lrc(lines: list[dict]) -> str:
    out = []
    for line in lines:
        text = "".join(f"<{_stamp(t)}>{w}" for t, w in line["words"]) if line.get("words") else line["text"]
        out.append(f"[{_stamp(line['t'])}] {text}")
    return "\n".join(out)


class Lyrics:
    def __init__(self, db: Database, http_getter):
        self.db = db
        self._http = http_getter  # function returning the shared httpx.AsyncClient
        self.whisper = None       # set by the app when Whisper is available

    async def get(self, track: Track) -> dict:
        if track.spoken:  # nobody looks up the words of a podcast by its title
            return self._shape(track, {"source": "none", "synced": None, "plain": None, "created_at": time.time()})
        cached = self.db.get_lyrics(track.id)
        if cached and not (cached["source"] == "none" and time.time() - cached["created_at"] > RETRY_MISSING_AFTER):
            return self._shape(track, cached)
        found = await self._lrclib(track)
        if found:
            self.db.save_lyrics(track.id, **found)
            return self._shape(track, self.db.get_lyrics(track.id))
        self.db.save_lyrics(track.id, source="none", synced=None, plain=None)
        return self._shape(track, self.db.get_lyrics(track.id))

    def nudge(self, track_id: str, by: float) -> None:
        """All the lines earlier (minus) or later."""
        row = self.db.get_lyrics(track_id)
        if not row or not row["synced"]:
            raise ValueError("These lyrics aren't timed")
        lines = [{**x, "t": x["t"] + by, **({"words": [[t + by, w] for t, w in x["words"]]} if x.get("words") else {})} for x in parse_lrc(row["synced"])]
        self.db.save_lyrics(track_id, source=row["source"], synced=to_lrc(lines), plain=row["plain"])

    def write(self, track_id: str, lines: list[dict] | None, plain: str | None):
        """Your own words, or your own timing. Gives back a way to undo it."""
        before = self.db.get_lyrics(track_id)
        text = plain if plain is not None else "\n".join(x["text"] for x in lines or [])
        self.db.save_lyrics(track_id, source="yours", synced=to_lrc(sorted(lines, key=lambda x: x["t"])) if lines else None, plain=text)
        def back():
            if before:
                self.db.save_lyrics(track_id, source=before["source"], synced=before["synced"], plain=before["plain"])
            else:
                self.db.delete_lyrics(track_id)
        return back

    def _shape(self, track: Track, row: dict | None) -> dict:
        job = self.whisper.job(track.id) if self.whisper else None
        base = {
            "track_id": track.id,
            "can_generate": bool(self.whisper and self.whisper.available()),
            "job": job,
        }
        if not row or row["source"] == "none":
            return {**base, "status": "missing", "source": None, "lines": [], "plain": None}
        if row["source"] == "instrumental":
            return {**base, "status": "instrumental", "source": "lrclib", "lines": [], "plain": None}
        lines = parse_lrc(row["synced"]) if row["synced"] else []
        return {
            **base,
            "status": "synced" if lines else "plain",
            "source": row["source"],
            "lines": lines,
            "plain": row["plain"],
        }

    async def _lrclib(self, track: Track) -> dict | None:
        q = build_query(track)
        if not q.title:
            return None
        http: httpx.AsyncClient = self._http()
        headers = {"User-Agent": USER_AGENT}
        try:
            if q.artist and q.duration:
                params = {"track_name": q.title, "artist_name": q.artist, "duration": round(q.duration)}
                if q.album:
                    params["album_name"] = q.album
                r = await http.get(f"{LRCLIB}/get", params=params, headers=headers, timeout=12)
                if r.status_code == 200:
                    hit = _from_lrclib(r.json())
                    if hit:
                        return hit
            params = {"track_name": q.title}
            if q.artist:
                params["artist_name"] = q.artist
            r = await http.get(f"{LRCLIB}/search", params=params, headers=headers, timeout=12)
            if r.status_code != 200:
                return None
            results = r.json() if isinstance(r.json(), list) else []
        except (httpx.HTTPError, ValueError) as e:
            log.info("LRCLIB lookup failed for %s: %s", track.id, e)
            raise LyricsUnavailable("Couldn't reach the lyrics service. Check your internet connection.") from e
        return _pick(results, q)


class LyricsUnavailable(Exception):
    pass


def _from_lrclib(item: dict) -> dict | None:
    if item.get("instrumental"):
        return {"source": "instrumental", "synced": None, "plain": None}
    synced, plain = item.get("syncedLyrics"), item.get("plainLyrics")
    if not synced and not plain:
        return None
    return {"source": "lrclib", "synced": synced, "plain": plain}


def _pick(results: list[dict], q: Query) -> dict | None:
    """Best search result: right length (within a few seconds), synced beats plain."""
    def score(item):
        s = 0.0
        if q.duration and item.get("duration"):
            diff = abs(float(item["duration"]) - q.duration)
            if diff > 8:
                return -1
            s += 2 - diff / 4
        if item.get("syncedLyrics"):
            s += 2
        if _norm(item.get("trackName", "")) == _norm(q.title):
            s += 1
        if q.artist and _norm(q.artist) in _norm(item.get("artistName", "")):
            s += 1
        return s

    ranked = sorted((r for r in results if score(r) >= 0), key=score, reverse=True)
    for item in ranked:
        hit = _from_lrclib(item)
        if hit and hit["source"] != "instrumental":
            return hit
    return None

