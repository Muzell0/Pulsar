"""Local audio files: scan folders, read tags, pull out cover art.

The scan is incremental: files whose modified-time hasn't changed are skipped,
files that disappeared are dropped from the index.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path

import mutagen
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from mutagen.mp4 import MP4

from ..books import _natural
from ..db import Database
from ..models import Track
from ..relink import relink

log = logging.getLogger("pulsar.local")

AUDIO_EXTS = {".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".m4b"}
FOLDER_COVERS = ("cover.jpg", "cover.png", "folder.jpg", "folder.png", "front.jpg", "album.jpg")

MIME = {
    ".mp3": "audio/mpeg", ".flac": "audio/flac", ".m4a": "audio/mp4", ".aac": "audio/aac",
    ".ogg": "audio/ogg", ".opus": "audio/ogg", ".wav": "audio/wav", ".m4b": "audio/mp4",
}


def track_id_for(path: Path) -> str:
    digest = hashlib.sha1(str(path.resolve()).encode("utf-8")).hexdigest()[:16]
    return f"local:{digest}"


def folders(settings) -> list[Path]:
    """Your music folders, and where songs you drop on Pulsar are kept."""
    dropped = settings.data_dir / "dropped"
    return [*settings.music_dirs, *([dropped] if dropped.is_dir() else [])]


def scan(db: Database, music_dirs: list[Path]) -> dict:
    """Index every audio file under music_dirs. Returns a small report."""
    known = db.local_mtimes()
    seen: set[str] = set()
    rows: list[dict] = []
    failed = 0

    for root in music_dirs:
        if not root.is_dir():
            log.warning("Music folder not found, skipping: %s", root)
            continue
        for path in root.rglob("*"):
            if path.suffix.lower() not in AUDIO_EXTS or not path.is_file():
                continue
            key = str(path.resolve())
            seen.add(key)
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if known.get(key) == mtime:
                continue
            try:
                rows.append(read_tags(path, mtime))
            except Exception as e:  # a single broken file should never stop the scan
                failed += 1
                log.debug("Could not read %s: %s", path, e)
            if len(rows) >= 200:
                db.upsert_local(rows)
                rows.clear()

    db.upsert_local(rows)
    keep = set(opened(db))
    gone = [p for p in known if p not in seen and not (p in keep and Path(p).is_file())]
    db.delete_local_paths(gone)
    moved = relink(db)
    report = {"total": db.local_count(), "removed": len(gone), "unreadable": failed, "moved": moved}
    log.info("Library scan done: %s", report)
    return report


def opened(db: Database) -> list[str]:
    """Files played with "Open with Pulsar" that aren't in your music folders."""
    with db.conn() as c:
        r = c.execute("SELECT value FROM keep_kv WHERE key = 'opened_files'").fetchone()
    return json.loads(r["value"]) if r else []


def open_file(db: Database, path: Path):
    """One file from anywhere on this PC, ready to play. None when it isn't music."""
    path = path.resolve()
    if path.suffix.lower() not in AUDIO_EXTS or not path.is_file():
        return None
    row = read_tags(path, path.stat().st_mtime)
    db.upsert_local([row])
    with db.conn() as c:
        c.execute("INSERT OR REPLACE INTO keep_kv (key, value) VALUES ('opened_files', ?)", (json.dumps([*(p for p in opened(db) if p != str(path)), str(path)][-500:]),))
        r = c.execute("SELECT id FROM local_tracks WHERE path = ?", (str(path),)).fetchone()
    return db.local_track(r["id"]) if r else None


def read_tags(path: Path, mtime: float) -> dict:
    audio = mutagen.File(path, easy=True)
    tags = (audio.tags if audio is not None else None) or {}

    def first(key: str) -> str | None:
        v = tags.get(key)
        return str(v[0]).strip() if v else None

    artists: list[str] = []
    for a in tags.get("artist", []) or []:
        artists += [x.strip() for x in str(a).replace(";", "/").split("/") if x.strip()]

    return {
        "id": track_id_for(path),
        "path": str(path.resolve()),
        "mtime": mtime,
        "title": first("title") or path.stem,
        "artists": artists,
        "album": first("album"),
        "duration": float(audio.info.length) if audio is not None and audio.info else None,
        "has_cover": int(find_cover(path) is not None),
        "genre": "; ".join(str(g).strip() for g in tags.get("genre", []) or [] if str(g).strip())[:300],
    }


PICTURES = ("image/jpeg", "image/png", "image/webp", "image/gif", "image/bmp")


def album_order(songs: list[tuple[str, Track]]) -> list[Track]:
    """An album's files front to back: by disc and track number, and without those by file name."""
    def place(path: str) -> tuple:
        def number(key: str) -> int:
            m = re.match(r"\s*(\d+)", str((tags.get(key) or [""])[0]))
            return int(m[1]) if m else 0
        try:
            tags = getattr(mutagen.File(path, easy=True), "tags", None) or {}
        except Exception:
            tags = {}
        return number("discnumber"), number("tracknumber"), _natural(path)
    return [t for _, t in sorted(songs, key=lambda x: place(x[0]))]


def find_cover(path: Path) -> tuple[bytes, str] | None:
    """Embedded art first, then a cover image sitting in the same folder."""
    try:
        if art := _embedded_cover(path):
            return art[0], art[1] if art[1] in PICTURES else "image/jpeg"  # a file can claim its cover is anything, also a web page
    except Exception:
        pass
    for name in FOLDER_COVERS:
        p = path.parent / name
        if p.is_file():
            return p.read_bytes(), "image/png" if p.suffix == ".png" else "image/jpeg"
    return None


def _embedded_cover(path: Path) -> tuple[bytes, str] | None:
    ext = path.suffix.lower()
    if ext == ".mp3":
        tags = ID3(path)
        for frame in tags.getall("APIC"):
            return frame.data, frame.mime or "image/jpeg"
    elif ext == ".flac":
        pics = FLAC(path).pictures
        if pics:
            return pics[0].data, pics[0].mime or "image/jpeg"
    elif ext in (".m4a", ".m4b", ".aac"):
        covr = (MP4(path).tags or {}).get("covr")
        if covr:
            fmt = getattr(covr[0], "imageformat", 13)
            return bytes(covr[0]), "image/png" if fmt == 14 else "image/jpeg"
    return None


def mime_for(path: str) -> str:
    return MIME.get(Path(path).suffix.lower(), "application/octet-stream")
