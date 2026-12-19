"""Bringing music in from other apps.

Spotify: its Web API now needs a Premium developer account and only lets five
people use an app, so Pulsar doesn't log in to Spotify at all. Instead it reads:
  1. public playlist/album links (the same data Spotify's embed player shows), and
  2. Spotify's own "Download your data" export (YourLibrary.json, Playlist*.json),
     which has every liked song and playlist. CSV exports (Exportify,
     TuneMyMusic) work too.
Each Spotify song is then matched to the same song on YouTube Music.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import re
import time
import unicodedata
import uuid
import zipfile
from dataclasses import dataclass, field

import httpx

from .db import Database
from .models import Track

log = logging.getLogger("pulsar.import")

BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


@dataclass
class Wanted:
    """A song we know by name only, waiting to be found on YouTube Music."""
    title: str
    artists: list[str]
    album: str | None = None
    duration: float | None = None  # seconds
    spotify_id: str | None = None
    added_at: float | None = None   # when it went into the playlist (Spotify only)
    added_by: str | None = None     # Spotify user id of who added it

    @property
    def key(self) -> str:
        """Stable id for remembering the match: Spotify's id, else name and artist."""
        return self.spotify_id or f"{self.title.lower()}|{(self.artists[0] if self.artists else '').lower()}"

    @property
    def label(self) -> str:
        return f"{self.title} by {', '.join(self.artists)}" if self.artists else self.title


# ---- Spotify links ---------------------------------------------------------------
def parse_spotify_url(url: str) -> tuple[str, str] | None:
    m = re.search(r"open\.spotify\.com/(?:intl-[a-z-]+/)?(?:embed/)?(playlist|album|track)/([A-Za-z0-9]{22})", url)
    if m:
        return m.group(1), m.group(2)
    m = re.fullmatch(r"spotify:(playlist|album|track):([A-Za-z0-9]{22})", url.strip())
    return (m.group(1), m.group(2)) if m else None


async def fetch_spotify_embed(http: httpx.AsyncClient, kind: str, sid: str) -> tuple[str, list[Wanted]]:
    """Read a public Spotify playlist/album/track from its embed page (no login needed)."""
    r = await http.get(f"https://open.spotify.com/embed/{kind}/{sid}", headers={"User-Agent": BROWSER_UA})
    if r.status_code == 404:
        raise ImportError_("Spotify says that link doesn't exist. Private playlists can't be read from a link; use your data export instead.")
    r.raise_for_status()
    return parse_spotify_embed(r.text)


def parse_spotify_embed(html: str) -> tuple[str, list[Wanted]]:
    m = re.search(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise ImportError_("Spotify changed its page layout, so that link can't be read right now. The data export still works.")
    data = json.loads(m.group(1))
    entity = _find_entity(data)
    if not entity:
        raise ImportError_("Couldn't find any songs on that Spotify page.")
    name = entity.get("name") or entity.get("title") or "Spotify import"
    if entity.get("trackList"):
        songs = [
            Wanted(
                title=_clean(t.get("title", "")),
                artists=_split_artists(t.get("subtitle", "")),
                duration=(t.get("duration") or 0) / 1000 or None,
                spotify_id=_track_id(t.get("uri")),
            )
            for t in entity["trackList"] if t.get("title")
        ]
    else:  # a single track
        songs = [Wanted(
            title=_clean(entity.get("title") or entity.get("name") or ""),
            artists=[a.get("name") for a in entity.get("artists") or [] if a.get("name")],
            duration=(entity.get("duration") or 0) / 1000 or None,
        )]
    return name, [s for s in songs if s.title]


def _track_id(uri: str | None) -> str | None:
    m = re.fullmatch(r"spotify:track:([A-Za-z0-9]{22})", uri or "")
    return m.group(1) if m else None


def _find_entity(node):
    if isinstance(node, dict):
        if "trackList" in node or (node.get("type") == "track" and node.get("title")):
            return node
        if isinstance(node.get("entity"), dict):
            return node["entity"]
        for v in node.values():
            found = _find_entity(v)
            if found:
                return found
    elif isinstance(node, list):
        for v in node:
            found = _find_entity(v)
            if found:
                return found
    return None


# ---- Spotify data export / CSV ------------------------------------------------------
@dataclass
class LibraryExport:
    liked: list[Wanted] = field(default_factory=list)
    playlists: list[tuple[str, list[Wanted]]] = field(default_factory=list)


def parse_export(files: dict[str, bytes]) -> LibraryExport:
    """Accepts YourLibrary.json, Playlist*.json, CSV files, or a zip of them."""
    out = LibraryExport()
    expanded: dict[str, bytes] = {}
    for name, data in files.items():
        if name.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for info in z.infolist():
                    if info.filename.lower().endswith((".json", ".csv")) and not info.is_dir():
                        expanded[info.filename.rsplit("/", 1)[-1]] = z.read(info)
        else:
            expanded[name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]] = data

    for name, data in sorted(expanded.items()):
        low = name.lower()
        try:
            if low.startswith("yourlibrary") and low.endswith(".json"):
                lib = json.loads(data.decode("utf-8-sig"))
                out.liked += [
                    Wanted(_clean(t.get("track", "")), _split_artists(t.get("artist", "")), t.get("album"))
                    for t in lib.get("tracks") or [] if t.get("track")
                ]
            elif low.startswith("playlist") and low.endswith(".json"):
                for pl in json.loads(data.decode("utf-8-sig")).get("playlists") or []:
                    songs = []
                    for item in pl.get("items") or []:
                        t = item.get("track") or {}
                        if t.get("trackName"):
                            songs.append(Wanted(_clean(t["trackName"]), _split_artists(t.get("artistName", "")), t.get("albumName")))
                    if songs:
                        out.playlists.append((pl.get("name") or "Spotify playlist", songs))
            elif low.endswith(".csv"):
                songs = _parse_csv(data.decode("utf-8-sig"))
                if songs:
                    title = re.sub(r"\.csv$", "", name, flags=re.I).replace("_", " ").strip()
                    if title.lower() in ("liked songs", "liked_songs", "your music library"):
                        out.liked += songs
                    else:
                        out.playlists.append((title or "Imported playlist", songs))
        except (ValueError, KeyError) as e:
            log.warning("Skipping %s: %s", name, e)
    if not out.liked and not out.playlists:
        raise ImportError_(
            "No songs found. Pick YourLibrary.json and the Playlist files from your Spotify data download "
            "(or the whole zip), or a CSV with track and artist columns."
        )
    return out


def _parse_csv(text: str) -> list[Wanted]:
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 2:
        return []
    head = [h.strip().lower() for h in rows[0]]

    def col(*needles):
        for i, h in enumerate(head):
            if all(n in h for n in needles):
                return i
        return None

    ti = col("track", "name") if col("track", "name") is not None else col("title")
    if ti is None:
        ti = col("track")
    ai, bi = col("artist"), col("album")
    di = col("duration")
    if ti is None or ai is None:
        return []
    out = []
    for r in rows[1:]:
        if len(r) <= max(ti, ai) or not r[ti].strip():
            continue
        dur = None
        if di is not None and di < len(r) and r[di].strip().isdigit():
            dur = int(r[di]) / 1000
        out.append(Wanted(_clean(r[ti]), _split_artists(r[ai]), r[bi] if bi is not None and bi < len(r) else None, dur))
    return out


def _split_artists(s: str) -> list[str]:
    s = s.replace(" ", " ")
    return [a.strip() for a in re.split(r",|;|\s&\s", s) if a.strip()]


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace(" ", " ")).strip()


# ---- matching -----------------------------------------------------------------------
def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\(.*?\)|\[.*?\]|- remaster.*$|feat\..*$|ft\..*$", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _parts(want: Wanted, t: Track) -> tuple[float, float, float]:
    """(title overlap 0..1, artist 0/0.5/1, length -0.5..1)"""
    wt, tt = set(_norm(want.title).split()), set(_norm(t.title).split())
    title = len(wt & tt) / max(1, len(wt | tt))
    wa = {_norm(a) for a in want.artists}
    ta = {_norm(a) for a in t.artists}
    artist = 1.0 if wa & ta else (0.5 if any(a in " ".join(ta) or " ".join(ta) in a for a in wa if a) else 0.0)
    dur = 0.0
    if want.duration and t.duration:
        diff = abs(want.duration - t.duration)
        dur = 1.0 if diff <= 3 else 0.5 if diff <= 10 else -0.5 if diff > 40 else 0.0
    return title, artist, dur


def score(want: Wanted, t: Track) -> float:
    title, artist, dur = _parts(want, t)
    return title * 2 + artist * 1.5 + dur


# Words that mark a different version of a song. A match may only have one if the Spotify
# song has it too, so "Song" never turns into "Song (Sped Up)" or "Song - Live".
VERSION_WORDS = re.compile(
    r"\b(remix|rmx|sped ?up|speed ?up|slowed|reverb|nightcore|daycore|8d|live|cover|karaoke|instrumental|"
    r"acoustic|mashup|bass ?boosted|lo-?fi|extended|edit|version|tiktok|phonk|remaster(?:ed)?|demo|piano|orchestral)\b",
    re.I)


def _version_words(text: str) -> set[str]:
    return {m.lower().replace(" ", "").replace("-", "") for m in VERSION_WORDS.findall(text or "")}


def different_version(want: Wanted, t: Track) -> bool:
    """The candidate is a remix/live/sped-up/cover... that the Spotify song isn't."""
    extra = _version_words(t.title) - _version_words(want.title)
    extra.discard("remastered")  # a remaster is the same recording
    extra.discard("remaster")
    return bool(extra)


def acceptable(want: Wanted, t: Track) -> bool:
    """Same song: the artist matches, or (when the artist is spelled differently) the
    title is nearly identical and the length agrees. Never just 'similar title', and
    never a remix, live, sped-up or cover version of it."""
    if different_version(want, t):
        return False
    title, artist, dur = _parts(want, t)
    if dur < 0:  # more than 40 s apart: a different recording
        return False
    if artist > 0:
        return title * 2 + artist * 1.5 + dur >= 1.6
    return title >= 0.8 and dur >= 1.0


class SearchFailed(Exception):
    """YouTube Music didn't answer (rate limit, network). Not the same as 'not found'."""


async def _search(youtube, query: str) -> list[Track]:
    for wait in (0, 1.5, 4):  # a couple of retries, YouTube sometimes says slow down
        if wait:
            await asyncio.sleep(wait)
        try:
            return await youtube.search(query, kind="songs", limit=5)
        except Exception as e:
            last = e
    raise SearchFailed(str(last))


async def match(youtube, want: Wanted) -> Track | None:
    """Find the same song on YouTube Music. None = really not there.
    Raises SearchFailed when YouTube couldn't be asked, so callers don't remember a miss."""
    queries = [f"{want.title} {' '.join(want.artists[:2])}".strip()]
    if want.artists:
        queries.append(f"{_norm(want.title)} {want.artists[0]}")  # without (feat. ...) / - Remastered
        queries.append(f"{want.artists[0]} {_norm(want.title)} official audio")  # when remixes crowd the top results
    best, best_score = None, -1.0
    for q in dict.fromkeys(queries):  # unique, in order
        for t in await _search(youtube, q):
            sc = score(want, t)
            if acceptable(want, t) and sc > best_score:
                best, best_score = t, sc
        if best is not None:
            break
    return best


# ---- background jobs -----------------------------------------------------------------
@dataclass
class Job:
    id: str
    label: str
    total: int
    done: int = 0
    matched: int = 0
    missed: list[str] = field(default_factory=list)
    status: str = "running"  # reading | running | done | failed
    error: str | None = None
    playlist_ids: list[str] = field(default_factory=list)
    liked_added: int = 0
    direct: bool = False  # songs were already playable, nothing had to be matched
    started_at: float = field(default_factory=time.time)

    def public(self) -> dict:
        return {
            "id": self.id, "label": self.label, "total": self.total, "done": self.done,
            "matched": self.matched, "missed": self.missed[:200], "missed_count": len(self.missed),
            "status": self.status, "error": self.error, "playlist_ids": self.playlist_ids,
            "liked_added": self.liked_added, "direct": self.direct,
        }


class ImportError_(Exception):
    pass


class Importer:
    CONCURRENCY = 4

    def __init__(self, db: Database, youtube):
        self.db = db
        self.youtube = youtube
        self.jobs: dict[str, Job] = {}

    def start(self, label: str, playlists: list[tuple[str, list[Wanted]]], liked: list[Wanted] | None = None,
              origin: str = "spotify", origin_url: str | None = None) -> Job:
        liked = liked or []
        total = len(liked) + sum(len(s) for _, s in playlists)
        job = Job(id=uuid.uuid4().hex[:10], label=label, total=total)
        self.jobs[job.id] = job
        asyncio.create_task(self._run(job, playlists, liked, origin, origin_url))
        return job

    def start_direct(self, label: str, liked: list[Track], playlists: list[tuple[str, str, list[Track]]],
                     origin: str, read=None) -> Job:
        """Songs that are already playable (YouTube Music, SoundCloud): nothing to match.
        read: an optional coroutine that fetches (liked, playlists) first, so a slow library
        read runs in the background too. Importing the same playlist again updates it
        instead of making a copy."""
        job = Job(id=uuid.uuid4().hex[:10], label=label, total=len(liked) + sum(len(t) for *_, t in playlists),
                  direct=True)
        self.jobs[job.id] = job
        asyncio.create_task(self._run_direct(job, liked, playlists, origin, read))
        return job

    async def _run_direct(self, job: Job, liked, playlists, origin, read) -> None:
        try:
            if read is not None:
                job.status = "reading"
                liked, playlists = await read
                job.total = len(liked) + sum(len(t) for *_, t in playlists)
                job.status = "running"
            base = time.time()
            # Newest like first in the list; give each an older time so the order is kept.
            for i, t in enumerate(liked):
                if not self.db.is_liked(t):
                    self.db.like(t, liked_at=base - i * 0.001)
                    job.liked_added += 1
                job.done += 1
                job.matched += 1
            for name, url, tracks in playlists:
                pid = self.db.playlist_by_origin_url(url)
                if pid:
                    self.db.replace_playlist_items(pid, tracks)
                else:
                    pid = self.db.create_playlist(name, origin=origin, origin_url=url, tracks=tracks)
                job.playlist_ids.append(pid)
                job.done += len(tracks)
                job.matched += len(tracks)
                await asyncio.sleep(0)
            job.status = "done"
        except Exception as e:
            log.warning("Import failed: %s", e)
            job.status, job.error = "failed", str(e)

    async def _run(self, job: Job, playlists, liked, origin, origin_url) -> None:
        sem = asyncio.Semaphore(self.CONCURRENCY)

        async def find(w: Wanted) -> Track | None:
            async with sem:
                try:
                    t = await match(self.youtube, w)
                except SearchFailed:
                    t = None
            job.done += 1
            if t:
                job.matched += 1
            else:
                job.missed.append(w.label)
            return t

        try:
            if liked:
                found = await asyncio.gather(*(find(w) for w in liked))
                # Oldest first so the newest Spotify like ends up on top, like it was there.
                for t in reversed([t for t in found if t]):
                    self.db.like(t)
                    job.liked_added += 1
            for name, songs in playlists:
                found = await asyncio.gather(*(find(w) for w in songs))
                tracks = [t for t in found if t]
                pid = self.db.create_playlist(name, origin=origin, origin_url=origin_url, tracks=tracks)
                job.playlist_ids.append(pid)
            job.status = "done"
        except Exception as e:
            log.exception("Import failed")
            job.status, job.error = "failed", str(e)
