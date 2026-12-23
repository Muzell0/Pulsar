"""What you add to a song yourself: where it starts and ends, stars, a note and tags.

It belongs to the song's id, so it's there wherever the song is: any playlist, search or the queue.
"""
from __future__ import annotations

import time
from pathlib import Path

from .models import Track

FIELDS = {"start": "start_at", "end": "end_at", "stars": "stars", "note": "note"}
CODECS = {"mp4a": "AAC", "aac": "AAC", "opus": "Opus", "mp3": "MP3", "flac": "FLAC", "alac": "ALAC", "vorbis": "Vorbis"}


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

    # ---- changing ----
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


def format_words(f: dict) -> str:
    """"AAC, 128 kbps, 44.1 kHz\""""
    codec = (f.get("codec") or "").lower()
    name = next((v for k, v in CODECS.items() if codec.startswith(k)), codec.upper())
    lossless = name in ("FLAC", "ALAC", "WAV", "AIFF")
    return ", ".join(x for x in (
        name, "lossless" if lossless else "", f"{f['bits']}-bit" if lossless and f.get("bits") else "",
        f"{round(f['kbps'])} kbps" if f.get("kbps") else "", f"{f['hz'] / 1000:g} kHz" if f.get("hz") else "") if x)
