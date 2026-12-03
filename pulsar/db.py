"""SQLite storage: the local library index, liked songs and play history.

One connection per call keeps this safe to use from threads (the library scan
runs in a worker thread) without any locking gymnastics.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .models import Track

SCHEMA = """
CREATE TABLE IF NOT EXISTS local_tracks (
    id        TEXT PRIMARY KEY,
    path      TEXT NOT NULL UNIQUE,
    mtime     REAL NOT NULL,
    title     TEXT NOT NULL,
    artists   TEXT NOT NULL,      -- JSON list
    album     TEXT,
    duration  REAL,
    has_cover INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_local_title ON local_tracks(title COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS likes (
    id       TEXT PRIMARY KEY,
    track    TEXT NOT NULL,       -- JSON Track
    liked_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS history (
    rowid     INTEGER PRIMARY KEY AUTOINCREMENT,
    id        TEXT NOT NULL,
    track     TEXT NOT NULL,
    played_at REAL NOT NULL
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # ---- local library -------------------------------------------------
    def local_mtimes(self) -> dict[str, float]:
        with self.conn() as c:
            return {r["path"]: r["mtime"] for r in c.execute("SELECT path, mtime FROM local_tracks")}

    def upsert_local(self, rows: list[dict]) -> None:
        if not rows:
            return
        with self.conn() as c:
            c.executemany(
                """INSERT INTO local_tracks (id, path, mtime, title, artists, album, duration, has_cover)
                   VALUES (:id, :path, :mtime, :title, :artists, :album, :duration, :has_cover)
                   ON CONFLICT(path) DO UPDATE SET
                     mtime=excluded.mtime, title=excluded.title, artists=excluded.artists,
                     album=excluded.album, duration=excluded.duration, has_cover=excluded.has_cover""",
                [{**r, "artists": json.dumps(r["artists"])} for r in rows],
            )

    def delete_local_paths(self, paths: list[str]) -> None:
        if not paths:
            return
        with self.conn() as c:
            c.executemany("DELETE FROM local_tracks WHERE path = ?", [(p,) for p in paths])

    def local_path(self, track_id: str) -> str | None:
        with self.conn() as c:
            r = c.execute("SELECT path FROM local_tracks WHERE id = ?", (track_id,)).fetchone()
            return r["path"] if r else None

    def local_track(self, track_id: str) -> Track | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM local_tracks WHERE id = ?", (track_id,)).fetchone()
            return _row_to_track(r) if r else None

    def local_tracks(self, query: str = "", limit: int = 500, offset: int = 0) -> list[Track]:
        sql = "SELECT * FROM local_tracks"
        args: list = []
        if query:
            like = f"%{query}%"
            sql += " WHERE title LIKE ? OR artists LIKE ? OR album LIKE ?"
            args += [like, like, like]
        sql += " ORDER BY artists COLLATE NOCASE, album COLLATE NOCASE, title COLLATE NOCASE LIMIT ? OFFSET ?"
        args += [limit, offset]
        with self.conn() as c:
            return [_row_to_track(r) for r in c.execute(sql, args)]

    def local_count(self) -> int:
        with self.conn() as c:
            return c.execute("SELECT COUNT(*) FROM local_tracks").fetchone()[0]

    # ---- likes -----------------------------------------------------------
    def like(self, track: Track) -> None:
        with self.conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO likes (id, track, liked_at) VALUES (?, ?, ?)",
                (track.id, track.model_dump_json(), time.time()),
            )

    def unlike(self, track_id: str) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM likes WHERE id = ?", (track_id,))

    def likes(self) -> list[Track]:
        with self.conn() as c:
            rows = c.execute("SELECT track FROM likes ORDER BY liked_at DESC").fetchall()
        return [Track.model_validate_json(r["track"]) for r in rows]

    def liked_ids(self) -> set[str]:
        with self.conn() as c:
            return {r["id"] for r in c.execute("SELECT id FROM likes")}

    # ---- history -----------------------------------------------------------
    def add_history(self, track: Track) -> None:
        with self.conn() as c:
            c.execute(
                "INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)",
                (track.id, track.model_dump_json(), time.time()),
            )

    def recent(self, limit: int = 50) -> list[Track]:
        """Most recently played, one entry per track."""
        with self.conn() as c:
            rows = c.execute(
                """SELECT track FROM history h
                   WHERE rowid = (SELECT MAX(rowid) FROM history WHERE id = h.id)
                   ORDER BY played_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        return [Track.model_validate_json(r["track"]) for r in rows]


def _row_to_track(r: sqlite3.Row) -> Track:
    return Track(
        id=r["id"],
        source="local",
        title=r["title"],
        artists=json.loads(r["artists"]),
        album=r["album"],
        duration=r["duration"],
        cover=f"/api/cover/{r['id']}" if r["has_cover"] else None,
    )
