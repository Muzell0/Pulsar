"""SQLite storage: the local library index, liked songs and play history.

One connection per call keeps this safe to use from threads (the library scan
runs in a worker thread) without any locking gymnastics.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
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

CREATE TABLE IF NOT EXISTS playlists (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    origin      TEXT NOT NULL DEFAULT 'pulsar',   -- pulsar | spotify | youtube | soundcloud
    origin_url  TEXT,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS playlist_items (
    playlist_id TEXT NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    pos         INTEGER NOT NULL,
    track_id    TEXT NOT NULL,
    track       TEXT NOT NULL,                    -- JSON Track
    added_at    REAL NOT NULL,
    PRIMARY KEY (playlist_id, pos)
);

CREATE TABLE IF NOT EXISTS downloads (
    id        TEXT PRIMARY KEY,
    track     TEXT NOT NULL,                       -- JSON Track
    path      TEXT NOT NULL,
    size      INTEGER NOT NULL,
    pinned    INTEGER NOT NULL DEFAULT 0,          -- 1 = user downloaded it, never evicted
    used_at   REAL NOT NULL
);

-- Spotify sync: which Spotify song is which Pulsar song (matched once, reused)
CREATE TABLE IF NOT EXISTS spotify_matches (
    spotify_key TEXT PRIMARY KEY,                  -- Spotify track id, or "name|artist" when there's no id
    track       TEXT,                              -- JSON Track, NULL = not found on YouTube Music
    matched_at  REAL NOT NULL
);
-- Spotify playlists mirrored into Pulsar
CREATE TABLE IF NOT EXISTS spotify_playlists (
    spotify_id  TEXT PRIMARY KEY,
    playlist_id TEXT NOT NULL,                     -- the Pulsar playlist it mirrors into
    snapshot_id TEXT,
    name        TEXT NOT NULL,
    synced_at   REAL NOT NULL,
    found       INTEGER,                           -- songs matched on YouTube Music
    total       INTEGER                            -- songs in the Spotify playlist
);
-- Likes that came from Spotify (so unliking there removes only those here)
CREATE TABLE IF NOT EXISTS spotify_likes (
    spotify_key TEXT PRIMARY KEY,
    track_id    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lyrics (
    track_id   TEXT PRIMARY KEY,
    source     TEXT NOT NULL,                      -- lrclib | whisper | instrumental | none
    synced     TEXT,                               -- LRC text with timestamps
    plain      TEXT,
    created_at REAL NOT NULL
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
            self._migrate(c)

    def _migrate(self, c: sqlite3.Connection) -> None:
        version = c.execute("PRAGMA user_version").fetchone()[0]
        if version < 2:
            # 0.5.1: per-playlist found/total counts, and undo the old bug where a YouTube
            # hiccup was saved as "not found" (which emptied playlists for a week).
            for col in ("found", "total"):
                try:
                    c.execute(f"ALTER TABLE spotify_playlists ADD COLUMN {col} INTEGER")
                except sqlite3.OperationalError:
                    pass  # already there
            c.execute("DELETE FROM spotify_matches WHERE track IS NULL")
            c.execute("UPDATE spotify_playlists SET snapshot_id = NULL")
            c.execute("PRAGMA user_version = 2")

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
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
    def like(self, track: Track, liked_at: float | None = None) -> None:
        with self.conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO likes (id, track, liked_at) VALUES (?, ?, ?)",
                (track.id, track.model_dump_json(), liked_at or time.time()),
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


    # ---- playlists -----------------------------------------------------------
    def create_playlist(self, name: str, description: str = "", origin: str = "pulsar",
                        origin_url: str | None = None, tracks: list[Track] | None = None) -> str:
        pid = uuid.uuid4().hex[:12]
        now = time.time()
        with self.conn() as c:
            c.execute(
                "INSERT INTO playlists (id, name, description, origin, origin_url, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (pid, name.strip() or "New playlist", description, origin, origin_url, now, now),
            )
        if tracks:
            self.add_to_playlist(pid, tracks)
        return pid

    def playlists(self) -> list[dict]:
        with self.conn() as c:
            rows = c.execute(
                """SELECT p.*, COUNT(i.pos) AS count
                   FROM playlists p LEFT JOIN playlist_items i ON i.playlist_id = p.id
                   GROUP BY p.id ORDER BY p.updated_at DESC"""
            ).fetchall()
            out = []
            for r in rows:
                d = _playlist_row(r)
                d["count"] = r["count"]
                d["covers"] = self._covers(c, r["id"])
                out.append(d)
            return out

    def playlist(self, pid: str) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM playlists WHERE id = ?", (pid,)).fetchone()
            if not r:
                return None
            items = c.execute(
                "SELECT track FROM playlist_items WHERE playlist_id = ? ORDER BY pos", (pid,)
            ).fetchall()
            d = _playlist_row(r)
            d["tracks"] = [Track.model_validate_json(i["track"]) for i in items]
            d["count"] = len(d["tracks"])
            d["covers"] = self._covers(c, pid)
            return d

    @staticmethod
    def _covers(c: sqlite3.Connection, pid: str) -> list[str]:
        """Up to four distinct covers for a Spotify-style mosaic."""
        covers: list[str] = []
        for row in c.execute("SELECT track FROM playlist_items WHERE playlist_id = ? ORDER BY pos LIMIT 40", (pid,)):
            cover = json.loads(row["track"]).get("cover")
            if cover and cover not in covers:
                covers.append(cover)
            if len(covers) == 4:
                break
        return covers

    def update_playlist(self, pid: str, name: str | None = None, description: str | None = None) -> bool:
        sets, args = [], []
        if name is not None:
            sets.append("name = ?"); args.append(name.strip() or "Untitled playlist")
        if description is not None:
            sets.append("description = ?"); args.append(description)
        sets.append("updated_at = ?"); args.append(time.time())
        with self.conn() as c:
            return c.execute(f"UPDATE playlists SET {', '.join(sets)} WHERE id = ?", (*args, pid)).rowcount > 0

    def delete_playlist(self, pid: str) -> bool:
        with self.conn() as c:
            return c.execute("DELETE FROM playlists WHERE id = ?", (pid,)).rowcount > 0

    def add_to_playlist(self, pid: str, tracks: list[Track]) -> int:
        with self.conn() as c:
            if not c.execute("SELECT 1 FROM playlists WHERE id = ?", (pid,)).fetchone():
                raise KeyError("Playlist not found")
            start = c.execute("SELECT COALESCE(MAX(pos) + 1, 0) FROM playlist_items WHERE playlist_id = ?", (pid,)).fetchone()[0]
            now = time.time()
            c.executemany(
                "INSERT INTO playlist_items (playlist_id, pos, track_id, track, added_at) VALUES (?, ?, ?, ?, ?)",
                [(pid, start + i, t.id, t.model_dump_json(), now) for i, t in enumerate(tracks)],
            )
            c.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (now, pid))
        return len(tracks)

    def replace_playlist_items(self, pid: str, tracks: list[Track]) -> None:
        """Set a playlist's songs to exactly this list (used by Spotify sync)."""
        now = time.time()
        with self.conn() as c:
            c.execute("DELETE FROM playlist_items WHERE playlist_id = ?", (pid,))
            c.executemany(
                "INSERT INTO playlist_items (playlist_id, pos, track_id, track, added_at) VALUES (?, ?, ?, ?, ?)",
                [(pid, i, t.id, t.model_dump_json(), now) for i, t in enumerate(tracks)],
            )
            c.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (now, pid))

    def playlist_origin(self, pid: str) -> str | None:
        with self.conn() as c:
            r = c.execute("SELECT origin FROM playlists WHERE id = ?", (pid,)).fetchone()
            return r["origin"] if r else None

    def set_playlist_origin(self, pid: str, origin: str) -> None:
        with self.conn() as c:
            c.execute("UPDATE playlists SET origin = ? WHERE id = ?", (origin, pid))

    # ---- Spotify sync bookkeeping ------------------------------------------------------
    def spotify_match(self, key: str) -> tuple[bool, Track | None, float]:
        """(known, track or None if not found, when it was matched)"""
        with self.conn() as c:
            r = c.execute("SELECT track, matched_at FROM spotify_matches WHERE spotify_key = ?", (key,)).fetchone()
        if not r:
            return False, None, 0.0
        return True, (Track.model_validate_json(r["track"]) if r["track"] else None), r["matched_at"]

    def save_spotify_match(self, key: str, track: Track | None) -> None:
        with self.conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO spotify_matches (spotify_key, track, matched_at) VALUES (?, ?, ?)",
                (key, track.model_dump_json() if track else None, time.time()),
            )

    def spotify_playlists(self) -> dict[str, dict]:
        with self.conn() as c:
            return {r["spotify_id"]: dict(r) for r in c.execute("SELECT * FROM spotify_playlists")}

    def save_spotify_playlist(self, spotify_id: str, playlist_id: str, snapshot_id: str | None, name: str,
                              found: int | None = None, total: int | None = None) -> None:
        with self.conn() as c:
            old = c.execute("SELECT found, total FROM spotify_playlists WHERE spotify_id = ?", (spotify_id,)).fetchone()
            if found is None and old:  # a rename only: keep the counts
                found, total = old["found"], old["total"]
            c.execute(
                "INSERT OR REPLACE INTO spotify_playlists (spotify_id, playlist_id, snapshot_id, name, synced_at, found, total)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (spotify_id, playlist_id, snapshot_id, name, time.time(), found, total),
            )

    def spotify_counts(self, playlist_id: str) -> tuple[int | None, int | None]:
        with self.conn() as c:
            r = c.execute("SELECT found, total FROM spotify_playlists WHERE playlist_id = ?", (playlist_id,)).fetchone()
            return (r["found"], r["total"]) if r else (None, None)

    def forget_unmatched(self) -> int:
        with self.conn() as c:
            n = c.execute("DELETE FROM spotify_matches WHERE track IS NULL").rowcount
            c.execute("UPDATE spotify_playlists SET snapshot_id = NULL")
            return n

    def forget_spotify_playlist(self, spotify_id: str) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM spotify_playlists WHERE spotify_id = ?", (spotify_id,))

    def spotify_likes(self) -> dict[str, str]:
        with self.conn() as c:
            return {r["spotify_key"]: r["track_id"] for r in c.execute("SELECT * FROM spotify_likes")}

    def set_spotify_like(self, key: str, track_id: str | None) -> None:
        with self.conn() as c:
            if track_id:
                c.execute("INSERT OR REPLACE INTO spotify_likes (spotify_key, track_id) VALUES (?, ?)", (key, track_id))
            else:
                c.execute("DELETE FROM spotify_likes WHERE spotify_key = ?", (key,))

    def clear_spotify(self) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM spotify_playlists")
            c.execute("DELETE FROM spotify_likes")

    def _rewrite_items(self, c: sqlite3.Connection, pid: str, rows: list[sqlite3.Row]) -> None:
        c.execute("DELETE FROM playlist_items WHERE playlist_id = ?", (pid,))
        c.executemany(
            "INSERT INTO playlist_items (playlist_id, pos, track_id, track, added_at) VALUES (?, ?, ?, ?, ?)",
            [(pid, i, r["track_id"], r["track"], r["added_at"]) for i, r in enumerate(rows)],
        )
        c.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (time.time(), pid))

    def remove_from_playlist(self, pid: str, index: int) -> None:
        with self.conn() as c:
            rows = c.execute("SELECT * FROM playlist_items WHERE playlist_id = ? ORDER BY pos", (pid,)).fetchall()
            if not 0 <= index < len(rows):
                raise IndexError("No song at that spot in the playlist")
            del rows[index]
            self._rewrite_items(c, pid, rows)

    def move_in_playlist(self, pid: str, src: int, dst: int) -> None:
        with self.conn() as c:
            rows = c.execute("SELECT * FROM playlist_items WHERE playlist_id = ? ORDER BY pos", (pid,)).fetchall()
            if not (0 <= src < len(rows) and 0 <= dst < len(rows)):
                raise IndexError("Playlist position out of range")
            rows.insert(dst, rows.pop(src))
            self._rewrite_items(c, pid, rows)

    # ---- downloads / cache --------------------------------------------------------
    def download_path(self, track_id: str) -> str | None:
        with self.conn() as c:
            r = c.execute("SELECT path FROM downloads WHERE id = ?", (track_id,)).fetchone()
            if r:
                c.execute("UPDATE downloads SET used_at = ? WHERE id = ?", (time.time(), track_id))
            return r["path"] if r else None

    def save_download(self, track: Track, path: str, size: int, pinned: bool) -> None:
        with self.conn() as c:
            c.execute(
                """INSERT INTO downloads (id, track, path, size, pinned, used_at) VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET track = excluded.track, path = excluded.path, size = excluded.size,
                     pinned = MAX(pinned, excluded.pinned), used_at = excluded.used_at""",
                (track.id, track.model_dump_json(), path, size, int(pinned), time.time()),
            )

    def pin_download(self, track_id: str, pinned: bool) -> bool:
        with self.conn() as c:
            return c.execute("UPDATE downloads SET pinned = ? WHERE id = ?", (int(pinned), track_id)).rowcount > 0

    def forget_download(self, track_id: str) -> str | None:
        with self.conn() as c:
            r = c.execute("SELECT path FROM downloads WHERE id = ?", (track_id,)).fetchone()
            c.execute("DELETE FROM downloads WHERE id = ?", (track_id,))
            return r["path"] if r else None

    def downloads(self) -> list[Track]:
        with self.conn() as c:
            rows = c.execute("SELECT track FROM downloads WHERE pinned = 1 ORDER BY used_at DESC").fetchall()
        return [Track.model_validate_json(r["track"]) for r in rows]

    def downloaded_ids(self) -> set[str]:
        with self.conn() as c:
            return {r["id"] for r in c.execute("SELECT id FROM downloads WHERE pinned = 1")}

    def evictable(self) -> tuple[int, list[tuple[str, str, int]]]:
        """Total size of temporary cache, and its files oldest first."""
        with self.conn() as c:
            rows = c.execute("SELECT id, path, size FROM downloads WHERE pinned = 0 ORDER BY used_at").fetchall()
        return sum(r["size"] for r in rows), [(r["id"], r["path"], r["size"]) for r in rows]


    # ---- lyrics ----------------------------------------------------------------------
    def get_lyrics(self, track_id: str) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM lyrics WHERE track_id = ?", (track_id,)).fetchone()
            return dict(r) if r else None

    def save_lyrics(self, track_id: str, source: str, synced: str | None, plain: str | None) -> None:
        with self.conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO lyrics (track_id, source, synced, plain, created_at) VALUES (?, ?, ?, ?, ?)",
                (track_id, source, synced, plain, time.time()),
            )

    def delete_lyrics(self, track_id: str) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM lyrics WHERE track_id = ?", (track_id,))


def _playlist_row(r: sqlite3.Row) -> dict:
    return {
        "id": r["id"], "name": r["name"], "description": r["description"],
        "origin": r["origin"], "origin_url": r["origin_url"],
        "created_at": r["created_at"], "updated_at": r["updated_at"],
    }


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
