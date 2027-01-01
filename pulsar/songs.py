"""What you add to a song yourself: where it starts and ends, stars, a note and tags.

It belongs to the song's id, so it's there wherever the song is: any playlist, search or the queue.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .models import Track

FIELDS = {"start": "start_at", "end": "end_at", "stars": "stars", "note": "note"}
CODECS = {"mp4a": "AAC", "aac": "AAC", "opus": "Opus", "mp3": "MP3", "flac": "FLAC", "alac": "ALAC", "vorbis": "Vorbis"}


def clean_tag(tag: str) -> str:
    return " ".join(tag.replace("#", " ").split()).lower()[:40]


class Songs:
    def __init__(self, db):
        self.db = db  # () -> Database: each profile has its own

    # ---- reading ----
    def get(self, track_id: str) -> dict:
        with self.db().conn() as c:
            r = c.execute("SELECT * FROM song_extras WHERE track_id = ?", (track_id,)).fetchone()
            tags = [t["tag"] for t in c.execute("SELECT tag FROM song_tags WHERE track_id = ? ORDER BY tag", (track_id,))]
        return {**{k: r[col] if r else None for k, col in FIELDS.items()}, "noted_at": r["noted_at"] if r else None, "tags": tags}

    def marks(self, track_id: str) -> tuple[float | None, float | None] | None:
        with self.db().conn() as c:
            r = c.execute("SELECT start_at, end_at FROM song_extras WHERE track_id = ?", (track_id,)).fetchone()
        return (r["start_at"], r["end_at"]) if r and (r["start_at"] or r["end_at"]) else None

    def silence(self, track_id: str) -> tuple[float | None, float | None] | None:
        w = self.db().waveform(track_id)
        return tuple(v or None for v in w["edges"]) if w and w["edges"] else None

    def all(self) -> dict[str, dict]:
        """{id: {"stars", "tags"}} for every song that has any: what a list shows next to its songs."""
        out: dict[str, dict] = {}
        with self.db().conn() as c:
            for r in c.execute("SELECT track_id, stars FROM song_extras WHERE stars IS NOT NULL"):
                out[r["track_id"]] = {"stars": r["stars"]}
            for r in c.execute("SELECT track_id, tag FROM song_tags ORDER BY tag"):
                out.setdefault(r["track_id"], {}).setdefault("tags", []).append(r["tag"])
        return out

    def tags(self) -> list[dict]:
        with self.db().conn() as c:
            return [dict(r) for r in c.execute("SELECT tag, COUNT(*) AS count FROM song_tags GROUP BY tag ORDER BY count DESC, tag")]

    def tagged(self, tag: str) -> list[dict]:
        with self.db().conn() as c:
            return [{**json.loads(r["track"]), "added_at": r["added_at"]} for r in
                    c.execute("SELECT track, added_at FROM song_tags WHERE tag = ? ORDER BY added_at DESC", (tag,))]

    def rated(self) -> list[dict]:
        with self.db().conn() as c:
            return [json.loads(r["track"]) for r in
                    c.execute("SELECT track FROM song_extras WHERE stars IS NOT NULL ORDER BY stars DESC, updated_at DESC")]

    def notes(self) -> list[dict]:
        with self.db().conn() as c:
            return [{**json.loads(r["track"]), "note": r["note"], "noted_at": r["noted_at"]} for r in
                    c.execute("SELECT track, note, noted_at FROM song_extras WHERE note IS NOT NULL ORDER BY noted_at DESC")]

    # ---- changing ----
    def tag(self, tracks: list[Track], add: list[str] = (), remove: list[str] = ()) -> None:
        with self.db().conn() as c:
            for t in tracks:
                c.executemany("INSERT OR IGNORE INTO song_tags (tag, track_id, track, added_at) VALUES (?, ?, ?, ?)",
                              [(tag, t.id, t.model_dump_json(), time.time()) for tag in add])
                c.executemany("DELETE FROM song_tags WHERE tag = ? AND track_id = ?", [(tag, t.id) for tag in remove])

    def rename_tag(self, old: str, new: str | None) -> None:
        """None takes the tag off every song."""
        with self.db().conn() as c:
            if new:
                c.execute("UPDATE OR IGNORE song_tags SET tag = ? WHERE tag = ?", (new, old))
            if new != old:
                c.execute("DELETE FROM song_tags WHERE tag = ?", (old,))

    def set(self, track: Track, changes: dict) -> dict:
        """changes: any of start, end, stars and note. None takes one away."""
        now = time.time()
        with self.db().conn() as c:
            c.execute("INSERT INTO song_extras (track_id, track, updated_at) VALUES (?, ?, ?)"
                      " ON CONFLICT(track_id) DO UPDATE SET track = excluded.track, updated_at = excluded.updated_at",
                      (track.id, track.model_dump_json(), now))
            for k, v in changes.items():
                c.execute(f"UPDATE song_extras SET {FIELDS[k]} = ? WHERE track_id = ?", (v or None, track.id))
                if k == "note":
                    c.execute("UPDATE song_extras SET noted_at = CASE WHEN ? THEN COALESCE(noted_at, ?) END WHERE track_id = ?", (bool(v), now, track.id))
            c.execute("DELETE FROM song_extras WHERE track_id = ? AND start_at IS NULL AND end_at IS NULL AND stars IS NULL AND note IS NULL", (track.id,))
        return self.get(track.id)


# ---- what you're hearing ----
def file_format(path: str) -> dict:
    """{"codec", "kbps", "hz", "bits"} of a file on this PC."""
    from mutagen import File

    try:
        f = File(path)
        info = f.info if f else None
    except Exception:
        info = None
    name = Path(path).suffix.lstrip(".").lower()
    codec = str(getattr(info, "codec", "") or {"m4a": "aac", "ogg": "vorbis"}.get(name, name))
    kbps = getattr(info, "bitrate", 0) or 0
    if not kbps and getattr(info, "length", 0):
        kbps = Path(path).stat().st_size * 8 / info.length
    return {"codec": codec, "kbps": kbps / 1000 or None, "hz": getattr(info, "sample_rate", None), "bits": getattr(info, "bits_per_sample", None)}


LOSSLESS = ("FLAC", "ALAC", "WAV", "AIFF")
# How far a codec gets with the same number of kbps, next to AAC.
WORTH = {"Opus": 1.3, "MP3": 0.75, "Vorbis": 1.1}


def _codec(f: dict) -> str:
    codec = (f.get("codec") or "").lower()
    return next((v for k, v in CODECS.items() if codec.startswith(k)), codec.upper())


def quality(f: dict) -> float | None:
    """One number to tell which of two copies sounds better, or None when that isn't known."""
    name = _codec(f)
    return 10_000 if name in LOSSLESS else round(f["kbps"] * WORTH.get(name, 1)) if f.get("kbps") else None


def format_words(f: dict) -> str:
    """"AAC, 128 kbps, 44.1 kHz\""""
    name = _codec(f)
    lossless = name in LOSSLESS
    return ", ".join(x for x in (
        name, "lossless" if lossless else "", f"{f['bits']}-bit" if lossless and f.get("bits") else "",
        f"{round(f['kbps'])} kbps" if f.get("kbps") else "", f"{f['hz'] / 1000:g} kHz" if f.get("hz") else "") if x)
