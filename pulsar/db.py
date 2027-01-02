"""SQLite storage: the local library index, liked songs and play history.

One connection per call keeps this safe to use from threads (the library scan
runs in a worker thread) without any locking gymnastics.
"""
from __future__ import annotations

import bisect
import json
import re
import sqlite3
import unicodedata
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from . import books, brain, keep, places, podcasts, sound, together, translate, vocab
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

-- Your own files that aren't where they were (relink.py)
CREATE TABLE IF NOT EXISTS old_files (
    id       TEXT PRIMARY KEY,
    path     TEXT NOT NULL,
    title    TEXT NOT NULL,
    artists  TEXT NOT NULL,
    album    TEXT,
    duration REAL
);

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
    updated_at  REAL NOT NULL,
    image       TEXT,                              -- cover picture (Spotify's), else a mosaic of songs
    owner       TEXT,                              -- who made it, when it isn't you
    folder_id   TEXT,
    folder_manual INTEGER NOT NULL DEFAULT 0,      -- you moved it here; Spotify sync leaves it be
    lib_pos     INTEGER,                           -- place in Spotify's custom order
    collaborative INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS playlist_items (
    playlist_id TEXT NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    pos         INTEGER NOT NULL,
    track_id    TEXT NOT NULL,
    track       TEXT NOT NULL,                    -- JSON Track
    added_at    REAL NOT NULL,
    added_by    TEXT,                             -- Spotify user id, for collaborative playlists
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

-- Playlists kept downloaded (offline.py): 'liked' or 'playlist:<id>'. Each PC has its own.
CREATE TABLE IF NOT EXISTS offline_lists (
    key      TEXT PRIMARY KEY,
    added_at REAL NOT NULL
);
-- Songs you picked to download that aren't here yet
CREATE TABLE IF NOT EXISTS offline_picks (
    id       TEXT PRIMARY KEY,
    track    TEXT NOT NULL,                        -- JSON Track
    added_at REAL NOT NULL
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
    total       INTEGER,                           -- songs in the Spotify playlist
    loaded      INTEGER NOT NULL DEFAULT 1         -- 0: someone else's playlist, songs load when opened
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

-- Playlist folders, like Spotify's. origin 'spotify' ones mirror the Spotify app's folders.
CREATE TABLE IF NOT EXISTS folders (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    parent_id   TEXT REFERENCES folders(id) ON DELETE SET NULL,
    origin      TEXT NOT NULL DEFAULT 'pulsar',    -- pulsar | spotify
    spotify_key TEXT UNIQUE,                       -- Spotify's folder id
    lib_pos     INTEGER,                           -- place in Spotify's custom order
    created_at  REAL NOT NULL
);

-- Pins and "recently opened" for anything in Your Library:
-- 'playlist:<id>', 'folder:<id>', 'liked', 'downloads', 'local'
CREATE TABLE IF NOT EXISTS library_meta (
    item       TEXT PRIMARY KEY,
    pinned_at  REAL,
    touched_at REAL
);

-- Things deleted here, so syncing with another Pulsar deletes them there too (sync.py).
CREATE TABLE IF NOT EXISTS sync_gone (
    kind TEXT NOT NULL,      -- like | playlist | folder | theme
    id   TEXT NOT NULL,
    at   REAL NOT NULL,
    PRIMARY KEY (kind, id)
);
-- Likes that came back after being deleted (an undo, a restored backup): older deletions of them don't count anymore.
CREATE TABLE IF NOT EXISTS sync_back (
    kind TEXT NOT NULL,
    id   TEXT NOT NULL,
    at   REAL NOT NULL,
    PRIMARY KEY (kind, id)
);

CREATE TABLE IF NOT EXISTS loudness (
    track_id    TEXT PRIMARY KEY,
    lufs        REAL,          -- NULL: couldn't be measured (tried again later)
    peak        REAL,
    measured_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS followed_artists (
    artist_id    TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    cover        TEXT,
    followed_at  REAL NOT NULL,
    checked_at   REAL
);

CREATE TABLE IF NOT EXISTS releases (
    browse_id  TEXT PRIMARY KEY,
    artist_id  TEXT NOT NULL,
    artist     TEXT NOT NULL,
    title      TEXT NOT NULL,
    kind       TEXT,
    year       TEXT,
    cover      TEXT,
    found_at   REAL NOT NULL,
    is_new     INTEGER NOT NULL DEFAULT 0,  -- came out after you followed (not just already there)
    seen       INTEGER NOT NULL DEFAULT 0
);

-- The shape of a song (loudness.py), for the waveforms in the SoundCloud design.
CREATE TABLE IF NOT EXISTS waveforms (
    track_id  TEXT PRIMARY KEY,
    peaks     BLOB,             -- one byte per bar, 0 to 100; NULL = couldn't be read
    made_at   REAL NOT NULL
);

-- What you added to a song yourself (songs.py): where it starts and ends, stars, a note, its tidy title.
CREATE TABLE IF NOT EXISTS song_extras (
    track_id   TEXT PRIMARY KEY,
    track      TEXT NOT NULL,       -- JSON Track
    start_at   REAL,
    end_at     REAL,
    stars      REAL,                -- 0.5 to 5
    note       TEXT,
    noted_at   REAL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS song_tags (
    tag      TEXT NOT NULL COLLATE NOCASE,
    track_id TEXT NOT NULL,
    track    TEXT NOT NULL,         -- JSON Track
    added_at REAL NOT NULL,
    PRIMARY KEY (tag, track_id)
);

CREATE TABLE IF NOT EXISTS radio_hidden (
    kind     TEXT NOT NULL,   -- 'song' or 'artist'
    key      TEXT NOT NULL,   -- track id, or the artist's folded name
    label    TEXT NOT NULL,
    added_at REAL NOT NULL,
    PRIMARY KEY (kind, key)
);

CREATE TABLE IF NOT EXISTS resume_points (
    track_id   TEXT PRIMARY KEY,
    position   REAL NOT NULL,
    updated_at REAL NOT NULL
);

-- Concerts near you by artists you like (concerts.py)
CREATE TABLE IF NOT EXISTS concerts (
    id       TEXT PRIMARY KEY,
    artist   TEXT NOT NULL,
    day      TEXT NOT NULL,           -- YYYY-MM-DD, where the show is
    data     TEXT NOT NULL,           -- JSON: name, time, venue, city, url
    found_at REAL NOT NULL,
    seen     INTEGER NOT NULL DEFAULT 0
);

-- Friends (friends.py). The id is their public key.
CREATE TABLE IF NOT EXISTS friends (
    id       TEXT PRIMARY KEY,
    name     TEXT NOT NULL,
    state    TEXT NOT NULL,           -- asked (by you) | wants (to be yours) | friend | no
    inbox    TEXT,                    -- where to ask them, until they say yes
    feed_key TEXT,                    -- opens what they share with friends
    feed     TEXT,                    -- the last of it, JSON
    feed_at  REAL,
    added_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id        TEXT PRIMARY KEY,
    friend_id TEXT NOT NULL REFERENCES friends(id) ON DELETE CASCADE,
    mine      INTEGER NOT NULL,
    text      TEXT NOT NULL DEFAULT '',
    track     TEXT,                   -- JSON Track
    at        REAL NOT NULL,
    state     TEXT NOT NULL DEFAULT 'new'  -- mine: sending | sent | delivered | failed. Theirs: new | read
);
CREATE INDEX IF NOT EXISTS idx_messages ON messages(friend_id, at);
-- What friends haven't confirmed yet: sent again until they do.
CREATE TABLE IF NOT EXISTS outbox (
    id        TEXT PRIMARY KEY,
    friend_id TEXT NOT NULL,
    body      TEXT NOT NULL,
    first_at  REAL NOT NULL,
    next_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS history (
    rowid     INTEGER PRIMARY KEY AUTOINCREMENT,
    id        TEXT NOT NULL,
    track     TEXT NOT NULL,
    played_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS history_at ON history(played_at);
"""


# These belong to the PC, not to a person: every profile uses the first profile's (profiles.py).
SHARED = ("local_tracks", "old_files", "downloads", "spotify_matches", "lyrics", "loudness", "waveforms", "sounds", "translations", *books.SHARED)


class Database:
    def __init__(self, path: Path, shared: Path | None = None):
        """shared: another Pulsar database to use for the SHARED tables (a second profile)."""
        self.path = path
        self.shared: Path | None = None
        self._liked_cache: tuple[set[str], set[str]] | None = None
        self.on_moved = self.forget_kept  # your own files were found somewhere else, and have new ids
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.conn() as c:
            c.executescript(SCHEMA)
            c.executescript(keep.SCHEMA + sound.SCHEMA + translate.SCHEMA + places.SCHEMA + together.SCHEMA + podcasts.SCHEMA + books.SCHEMA + vocab.SCHEMA + brain.SCHEMA)
            self._migrate(c)
            if shared:  # without its own, a table's name means the one in the attached database
                for table in SHARED:
                    c.execute(f"DROP TABLE IF EXISTS {table}")
        self.shared = shared

    def forget_kept(self) -> None:
        """The library changed from outside: nothing read before counts."""
        self._liked_cache = None

    def refresh(self) -> None:
        """The whole file was just replaced (a restored backup): bring it up to date and forget what was known."""
        with self.conn() as c:
            c.executescript(SCHEMA)
            c.executescript(keep.SCHEMA + sound.SCHEMA + translate.SCHEMA + places.SCHEMA + together.SCHEMA + podcasts.SCHEMA + books.SCHEMA + vocab.SCHEMA + brain.SCHEMA)
            self._migrate(c)
            if self.shared:
                for table in SHARED:
                    c.execute(f"DROP TABLE IF EXISTS main.{table}")
        self._liked_cache = None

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
        if version < 3:
            # 0.6: Spotify covers and owners, folders, Spotify's library order.
            for col, kind in (("image", "TEXT"), ("owner", "TEXT"), ("folder_id", "TEXT"),
                              ("folder_manual", "INTEGER NOT NULL DEFAULT 0"), ("lib_pos", "INTEGER"),
                              ("collaborative", "INTEGER NOT NULL DEFAULT 0")):
                try:
                    c.execute(f"ALTER TABLE playlists ADD COLUMN {col} {kind}")
                except sqlite3.OperationalError:
                    pass
            for table, col, kind in (("playlist_items", "added_by", "TEXT"),
                                     ("spotify_playlists", "loaded", "INTEGER NOT NULL DEFAULT 1")):
                try:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
                except sqlite3.OperationalError:
                    pass
            # Spotify pins Liked Songs for everyone; start the same way.
            c.execute("INSERT OR IGNORE INTO library_meta (item, pinned_at) VALUES ('liked', ?)", (time.time(),))
            c.execute("UPDATE spotify_playlists SET snapshot_id = NULL")  # fetch covers and owners once
            c.execute("PRAGMA user_version = 3")
        if version < 4:
            # 0.9.2: matching used to accept remixes, live and sped-up versions. Forget those
            # matches so they get searched again, and refresh the playlists that held them.
            from .importers import VERSION_WORDS
            bad = []
            for r in c.execute("SELECT spotify_key, json_extract(track, '$.title') AS title, json_extract(track, '$.id') AS tid"
                               " FROM spotify_matches WHERE track IS NOT NULL"):
                if r["title"] and VERSION_WORDS.search(r["title"]):
                    bad.append((r["spotify_key"], r["tid"]))
            for key, _ in bad:
                c.execute("DELETE FROM spotify_matches WHERE spotify_key = ?", (key,))
            ids = list({tid for _, tid in bad if tid})
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                c.execute(f"UPDATE spotify_playlists SET snapshot_id = NULL WHERE playlist_id IN"
                          f" (SELECT DISTINCT playlist_id FROM playlist_items WHERE track_id IN ({','.join('?' * len(chunk))}))", chunk)
            c.execute("PRAGMA user_version = 4")
        if version < 5:
            # 0.13: folders remember when they changed, so a rename syncs to your other PCs.
            try:
                c.execute("ALTER TABLE folders ADD COLUMN updated_at REAL")
            except sqlite3.OperationalError:
                pass
            c.execute("PRAGMA user_version = 5")
        if version < 6:
            # 0.15: 1 = only downloaded because a downloaded playlist has it, so it goes when that does.
            try:
                c.execute("ALTER TABLE downloads ADD COLUMN by_list INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            c.execute("PRAGMA user_version = 6")
        if version < 7:
            # 0.16: what each song was played from (a playlist, an album...), as JSON, for Recents.
            try:
                c.execute("ALTER TABLE history ADD COLUMN source TEXT")
            except sqlite3.OperationalError:
                pass
            c.execute("PRAGMA user_version = 7")
        if version < 8:
            # 0.17: when a playlist was made in the app it came from, and which songs an import has seen.
            try:
                c.execute("ALTER TABLE playlists ADD COLUMN made_at REAL")
            except sqlite3.OperationalError:
                pass
            c.execute("CREATE TABLE IF NOT EXISTS import_seen (url TEXT PRIMARY KEY, ids TEXT NOT NULL)")
            c.execute("PRAGMA user_version = 8")
        if version < 9:
            # 0.18: where the sound of a song starts and stops (Skip silence).
            for col in ("sound_from", "sound_to"):
                try:
                    c.execute(f"ALTER TABLE waveforms ADD COLUMN {col} REAL")
                except sqlite3.OperationalError:
                    pass
            try:
                c.execute("ALTER TABLE playlists ADD COLUMN cover TEXT")  # one you picked: beats the app's own
            except sqlite3.OperationalError:
                pass
            c.execute("PRAGMA user_version = 9")
        if version < 10:
            # When a playlist's songs last changed (updated_at also moves for a new name or cover), which
            # deleted playlists went into a time capsule, and the genre your own files say (NULL: not read yet).
            for table, col, kind in (("playlists", "songs_at", "REAL"), ("sync_gone", "sealed", "INTEGER NOT NULL DEFAULT 0"), ("local_tracks", "genre", "TEXT")):
                try:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
                except sqlite3.OperationalError:
                    pass
            c.execute("UPDATE playlists SET songs_at = updated_at WHERE songs_at IS NULL")
            c.execute("PRAGMA user_version = 10")

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys = ON")
            if self.shared:
                c.execute("ATTACH DATABASE ? AS shared", (str(self.shared),))
            yield c
            c.commit()
        finally:
            c.close()

    # ---- local library -------------------------------------------------
    def local_mtimes(self) -> dict[str, float]:
        """{path: when the file changed, 0 when it has to be read again}"""
        with self.conn() as c:
            return {r["path"]: r["mtime"] for r in c.execute("SELECT path, CASE WHEN genre IS NULL THEN 0 ELSE mtime END AS mtime FROM local_tracks")}

    def local_genres(self) -> list[tuple[Track, str]]:
        """Your own songs that say their genre, and what they say."""
        with self.conn() as c:
            return [(_row_to_track(r), r["genre"]) for r in c.execute(f"SELECT *, 0 AS book FROM local_tracks WHERE genre != '' AND NOT {books.IS_BOOK}")]

    def upsert_local(self, rows: list[dict]) -> None:
        if not rows:
            return
        with self.conn() as c:
            c.executemany(
                """INSERT INTO local_tracks (id, path, mtime, title, artists, album, duration, has_cover, genre)
                   VALUES (:id, :path, :mtime, :title, :artists, :album, :duration, :has_cover, :genre)
                   ON CONFLICT(path) DO UPDATE SET
                     mtime=excluded.mtime, title=excluded.title, artists=excluded.artists,
                     album=excluded.album, duration=excluded.duration, has_cover=excluded.has_cover, genre=excluded.genre""",
                [{"genre": None, **r, "artists": json.dumps(r["artists"])} for r in rows],
            )

    def delete_local_paths(self, paths: list[str]) -> None:
        if not paths:
            return
        with self.conn() as c:
            c.executemany("INSERT OR REPLACE INTO old_files SELECT id, path, title, artists, album, duration FROM local_tracks WHERE path = ?", [(p,) for p in paths])
            c.executemany("DELETE FROM local_tracks WHERE path = ?", [(p,) for p in paths])

    def local_path(self, track_id: str) -> str | None:
        with self.conn() as c:
            r = c.execute("SELECT path FROM local_tracks WHERE id = ?", (track_id,)).fetchone()
            return r["path"] if r else None

    def local_track(self, track_id: str) -> Track | None:
        with self.conn() as c:
            r = c.execute(f"SELECT *, {books.IS_BOOK} AS book FROM local_tracks WHERE id = ?", (track_id,)).fetchone()
            return _row_to_track(r) if r else None

    def local_tracks(self, query: str = "", limit: int = 500, offset: int = 0) -> list[Track]:
        """Your own songs. Audiobooks are separate (books.py)."""
        sql = f"SELECT *, 0 AS book FROM local_tracks WHERE NOT {books.IS_BOOK}"
        args: list = []
        if query:
            like = f"%{query}%"
            sql += " AND (title LIKE ? OR artists LIKE ? OR album LIKE ?)"
            args += [like, like, like]
        sql += " ORDER BY artists COLLATE NOCASE, album COLLATE NOCASE, title COLLATE NOCASE LIMIT ? OFFSET ?"
        args += [limit, offset]
        with self.conn() as c:
            return [_row_to_track(r) for r in c.execute(sql, args)]

    def local_albums(self) -> list[list[tuple[str, Track]]]:
        """Your own albums of two songs or more, each as its files and their songs. The same folder (or its
        CD 1, CD 2) and the same album name: a compilation has a different artist on every song."""
        found: dict[tuple, list[tuple[str, Track]]] = {}
        with self.conn() as c:
            for r in c.execute(f"SELECT *, 0 AS book FROM local_tracks WHERE NOT {books.IS_BOOK} AND COALESCE(album, '') != '' ORDER BY path"):
                home = re.sub(r"/(cd|dis[ck])[ _-]?\d+$", "", books.folder_of(r["path"]), flags=re.I)
                found.setdefault((home, r["album"].casefold()), []).append((r["path"], _row_to_track(r)))
        return [x for x in found.values() if len(x) > 1]

    def local_count(self) -> int:
        with self.conn() as c:
            return c.execute(f"SELECT COUNT(*) FROM local_tracks WHERE NOT {books.IS_BOOK}").fetchone()[0]

    # ---- likes -----------------------------------------------------------
    def like(self, track: Track, liked_at: float | None = None) -> None:
        with self.conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO likes (id, track, liked_at) VALUES (?, ?, ?)",
                (track.id, track.model_dump_json(), liked_at or time.time()),
            )
            self._not_gone(c, [track.id])
        self._liked_cache = None

    @staticmethod
    def _not_gone(c: sqlite3.Connection, ids: list[str]) -> None:
        """These likes are back, maybe with their old date: your other PC shouldn't go by when they were deleted."""
        for i in ids:
            if c.execute("DELETE FROM sync_gone WHERE kind = 'like' AND id = ?", (i,)).rowcount:
                c.execute("INSERT OR REPLACE INTO sync_back (kind, id, at) VALUES ('like', ?, ?)", (i, time.time()))

    def liked_since(self, track_id: str, at: float) -> None:
        """The same like from another app: the earliest date is when you really found the song."""
        with self.conn() as c:
            c.execute("UPDATE likes SET liked_at = ? WHERE id = ? AND liked_at > ?", (at, track_id, at))

    def import_seen(self, url: str) -> set[str] | None:
        """Songs already offered by this imported playlist; None: never imported."""
        with self.conn() as c:
            r = c.execute("SELECT ids FROM import_seen WHERE url = ?", (url,)).fetchone()
        return set(json.loads(r["ids"])) if r else None

    def save_import_seen(self, url: str, ids: list[str]) -> None:
        with self.conn() as c:
            c.execute("INSERT OR REPLACE INTO import_seen (url, ids) VALUES (?, ?)", (url, json.dumps(list(dict.fromkeys(ids)))))

    def song_dates(self, track_id: str) -> dict:
        """Everything Pulsar knows about when: liked, first and last played, and each playlist."""
        with self.conn() as c:
            liked = c.execute("SELECT liked_at FROM likes WHERE id = ?", (track_id,)).fetchone()
            at = [r["played_at"] for r in c.execute("SELECT track, played_at, (SELECT MIN(n.played_at) FROM history n WHERE n.played_at > h.played_at) AS next"
                                                    " FROM history h WHERE id = ? ORDER BY played_at", (track_id,)) if not skipped(r["track"], r["played_at"], r["next"])]
            lists = c.execute("SELECT p.id, p.name, p.origin, i.added_at FROM playlist_items i JOIN playlists p ON p.id = i.playlist_id"
                              " WHERE i.track_id = ? ORDER BY i.added_at", (track_id,)).fetchall()
        return {"liked": liked["liked_at"] if liked else None, "plays": len(at), "first": at[0] if at else None, "last": at[-1] if at else None,
                "playlists": [{"id": r["id"], "name": r["name"], "origin": r["origin"], "added": r["added_at"] or None} for r in lists]}

    def timeline(self) -> list[dict]:
        """Every song in your library on the earliest date any app has for it, oldest first."""
        songs: dict[str, dict] = {}
        with self.conn() as c:
            rows = c.execute("SELECT id, track, liked_at AS at, '' AS origin, NULL AS pid FROM likes UNION ALL"
                             " SELECT i.track_id, i.track, i.added_at, p.origin, p.id FROM playlist_items i"
                             " JOIN playlists p ON p.id = i.playlist_id"
                             " WHERE NOT (p.origin = 'spotify-sync' AND p.owner IS NOT NULL AND p.collaborative = 0)")
            for r in rows:
                if not r["at"]:
                    continue
                s = songs.get(r["id"])
                if not s or r["at"] < s["at"]:
                    songs[r["id"]] = {"at": r["at"], "track": r["track"], "origin": r["origin"]}
        return sorted(songs.values(), key=lambda s: s["at"])

    def liked_matcher(self) -> tuple[set[str], set[str]]:
        """(liked song ids, liked 'title|artist' keys): a song counts as liked when this exact
        copy is liked, or another copy of the same song is (YouTube has many of each)."""
        if self._liked_cache is None:
            ids, keys = set(), set()
            with self.conn() as c:
                for r in c.execute("SELECT id, track FROM likes"):
                    ids.add(r["id"])
                    try:
                        keys.add(song_key(Track.model_validate_json(r["track"])))
                    except ValueError:
                        pass
            keys.discard("||")
            self._liked_cache = (ids, keys)
        return self._liked_cache

    def is_liked(self, track: Track | dict) -> bool:
        ids, keys = self.liked_matcher()
        tid = track["id"] if isinstance(track, dict) else track.id
        return tid in ids or song_key(track) in keys

    def unlike(self, track_id: str, same_song: Track | None = None) -> list[tuple[str, str, float]]:
        """Remove a like; with same_song, also the likes of other copies of that song.
        Returns the removed rows (id, track JSON, liked_at) so restore_likes() can undo it."""
        removed: list[tuple[str, str, float]] = []
        with self.conn() as c:
            r = c.execute("SELECT id, track, liked_at FROM likes WHERE id = ?", (track_id,)).fetchone()
            if r:
                removed.append((r["id"], r["track"], r["liked_at"]))
            c.execute("DELETE FROM likes WHERE id = ?", (track_id,))
            if same_song is not None:
                key = song_key(same_song)
                for r in c.execute("SELECT id, track, liked_at FROM likes").fetchall():
                    if song_key(Track.model_validate_json(r["track"])) == key:
                        removed.append((r["id"], r["track"], r["liked_at"]))
                        c.execute("DELETE FROM likes WHERE id = ?", (r["id"],))
            now = time.time()
            c.executemany("INSERT OR REPLACE INTO sync_gone (kind, id, at) VALUES ('like', ?, ?)",
                          [(r[0], now) for r in removed])
        self._liked_cache = None
        return removed

    def restore_likes(self, rows: list[tuple[str, str, float]]) -> None:
        """Undo unlike(): the same likes come back with their original dates."""
        with self.conn() as c:
            c.executemany("INSERT OR IGNORE INTO likes (id, track, liked_at) VALUES (?, ?, ?)", rows)
            self._not_gone(c, [r[0] for r in rows])
        self._liked_cache = None

    def likes(self) -> list[Track]:
        with self.conn() as c:
            rows = c.execute("SELECT track FROM likes ORDER BY liked_at DESC").fetchall()
        return [Track.model_validate_json(r["track"]) for r in rows]

    def liked_dates(self) -> dict[str, float]:
        with self.conn() as c:
            return {r["id"]: r["liked_at"] for r in c.execute("SELECT id, liked_at FROM likes")}

    def liked_ids(self) -> set[str]:
        with self.conn() as c:
            return {r["id"] for r in c.execute("SELECT id FROM likes")}

    # ---- history -----------------------------------------------------------
    def add_history(self, track: Track, source: dict | None = None, at: float | None = None) -> None:
        """source: the playlist, album... it was played from ({"href", "title", "kind"}). at: when, if not now."""
        with self.conn() as c:
            c.execute(
                "INSERT INTO history (id, track, played_at, source) VALUES (?, ?, ?, ?)",
                (track.id, track.model_dump_json(), at or time.time(), json.dumps(source) if source else None),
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


    def _heard(self, since: float, until: float) -> list[sqlite3.Row]:
        """The plays in this stretch, oldest first, without the songs you skipped right away."""
        with self.conn() as c:
            rows = c.execute("SELECT id, track, played_at FROM history WHERE played_at >= ? AND played_at < ? ORDER BY played_at, rowid", (since, until)).fetchall()
            after = c.execute("SELECT MIN(played_at) FROM history WHERE played_at >= ?", (until,)).fetchone()[0]
        return heard(rows, after)

    def percents(self) -> dict[str, int]:
        """{song id: how much you like it, 0 to 100}: your stars if you gave any, or else how often you let it play
        instead of skipping it. A like counts as three plays. Songs without any of these aren't in it."""
        with self.conn() as c:
            plays = c.execute(
                """SELECT id, COUNT(*) AS n, SUM(gap < ? AND gap < 0.4 * length) AS skips FROM (
                       SELECT id, COALESCE(NULLIF(json_extract(track, '$.duration'), 0), 200) AS length,
                              COALESCE(LEAD(played_at) OVER (ORDER BY played_at, rowid) - played_at, 1e9) AS gap FROM history)
                   GROUP BY id""", (COUNTS,)).fetchall()
            liked = {r["id"] for r in c.execute("SELECT id FROM likes")}
            stars = c.execute("SELECT track_id, stars FROM song_extras WHERE stars IS NOT NULL").fetchall()
        out = {r["id"]: (r["n"] - r["skips"], r["skips"]) for r in plays}
        for i in liked:
            n, skips = out.get(i, (0, 0))
            out[i] = (n + 3, skips)
        # it starts in the middle, so one play isn't 100% and one skip isn't 0%
        return {**{i: round(100 * (n + 1) / (n + skips + 2)) for i, (n, skips) in out.items()},
                **{r["track_id"]: round(r["stars"] * 20) for r in stars}}

    def history(self, before: float | None = None, limit: int = 100) -> list[tuple[float, Track, dict | None]]:
        """One page of what you've played, newest first, every play listed with what it was played from."""
        with self.conn() as c:
            rows = c.execute("SELECT track, played_at, source FROM history WHERE played_at < ? ORDER BY played_at DESC LIMIT ?",
                             (before if before is not None else 1e12, limit)).fetchall()
        return [(r["played_at"], Track.model_validate_json(r["track"]), json.loads(r["source"]) if r["source"] else None)
                for r in rows]

    def minutes_between(self, times: list[float]) -> list[int]:
        """Minutes listened in each stretch between these times (counted like listening_stats)."""
        seconds = [0.0] * (len(times) - 1)
        for r in self._heard(times[0], times[-1]):
            seconds[bisect.bisect_right(times, r["played_at"]) - 1] += min(json.loads(r["track"]).get("duration") or 0, 900)
        return [round(s / 60) for s in seconds]

    def listening_stats(self, since: float = 0, top: int = 25, until: float = 1e12) -> dict:
        """What you played since `since` (a Unix time, 0 for always): totals, top songs, top artists.

        History notes when a song starts, not how long it played, so minutes count each play as
        the whole song (capped at 15 minutes, so an hour-long mix left on once doesn't take over).
        Songs you skipped right away aren't in it.
        """
        rows = self._heard(since, until)
        plays: dict[str, int] = {}
        tracks: dict[str, Track] = {}
        seconds = 0.0
        artist_plays: dict[str, int] = {}
        artist_info: dict[str, dict] = {}
        for r in rows:
            t = Track.model_validate_json(r["track"])
            tracks[r["id"]] = t  # newest copy wins: freshest cover and title
            plays[r["id"]] = plays.get(r["id"], 0) + 1
            seconds += min(t.duration or 0, 900)
            for i, name in enumerate(t.artists[:3]):
                key = name.strip().lower()
                if not key:
                    continue
                artist_plays[key] = artist_plays.get(key, 0) + 1
                info = artist_info.setdefault(key, {"name": name.strip(), "artist_id": None, "cover": None})
                if i == 0 and t.artist_id:
                    info["artist_id"] = t.artist_id
                if not info["cover"] and t.cover:
                    info["cover"] = t.cover
        last_seen = {tid: n for n, tid in enumerate(tracks)}  # ties: played more recently first
        top_ids = sorted(plays, key=lambda tid: (-plays[tid], -last_seen[tid]))[:top]
        top_artists = sorted(artist_plays, key=lambda k: (-artist_plays[k], artist_info[k]["name"].lower()))[:top]
        return {
            "plays": len(rows),
            "songs": len(plays),
            "artists": len(artist_plays),
            "minutes": round(seconds / 60),
            "top_tracks": [{**tracks[tid].model_dump(), "plays": plays[tid]} for tid in top_ids],
            "top_artists": [{**artist_info[k], "plays": artist_plays[k]} for k in top_artists],
        }


    # ---- playlists -----------------------------------------------------------
    def create_playlist(self, name: str, description: str = "", origin: str = "pulsar",
                        origin_url: str | None = None, tracks: list[Track] | None = None, made_at: float | None = None) -> str:
        pid = uuid.uuid4().hex[:12]
        now = time.time()
        with self.conn() as c:
            c.execute(
                "INSERT INTO playlists (id, name, description, origin, origin_url, created_at, updated_at, made_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (pid, name.strip() or "New playlist", description, origin, origin_url, now, now, made_at),
            )
        if tracks:
            self.add_to_playlist(pid, tracks)
        return pid

    def playlists(self) -> list[dict]:
        with self.conn() as c:
            rows = c.execute(
                """SELECT p.*, COUNT(i.pos) AS count, MIN(NULLIF(i.added_at, 0)) AS first_added, MAX(i.added_at) AS last_added,
                          SUM(CASE WHEN d.id IS NOT NULL THEN 1 ELSE 0 END) AS downloaded
                   FROM playlists p LEFT JOIN playlist_items i ON i.playlist_id = p.id
                   LEFT JOIN downloads d ON d.id = i.track_id AND d.pinned = 1
                   GROUP BY p.id ORDER BY p.updated_at DESC"""
            ).fetchall()
            out = []
            for r in rows:
                d = _playlist_row(r)
                d["count"] = r["count"]
                d["first_added"], d["last_added"] = r["first_added"], r["last_added"] or None
                d["downloaded"] = r["downloaded"] or 0  # songs you chose to download
                d["covers"] = self._covers(c, r["id"])
                out.append(d)
            return out

    def playlist(self, pid: str) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM playlists WHERE id = ?", (pid,)).fetchone()
            if not r:
                return None
            items = c.execute(
                "SELECT track, added_at, added_by FROM playlist_items WHERE playlist_id = ? ORDER BY pos", (pid,)
            ).fetchall()
            d = _playlist_row(r)
            d["tracks"] = [Track.model_validate_json(i["track"]) for i in items]
            d["added"] = [[i["added_at"], i["added_by"]] for i in items]
            known = [i["added_at"] for i in items if i["added_at"]]
            d["first_added"], d["last_added"] = (min(known), max(known)) if known else (None, None)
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
            keep.bin_playlist(c, pid)
            c.execute("DELETE FROM library_meta WHERE item = ?", (f"playlist:{pid}",))
            gone = c.execute("DELETE FROM playlists WHERE id = ?", (pid,)).rowcount > 0
            if gone:
                c.execute("INSERT OR REPLACE INTO sync_gone (kind, id, at) VALUES ('playlist', ?, ?)", (pid, time.time()))
            return gone

    def set_playlist_looks(self, pid: str, image: str | None, owner: str | None, lib_pos: int | None,
                           collaborative: bool = False, description: str | None = None) -> None:
        with self.conn() as c:
            c.execute("UPDATE playlists SET image = ?, owner = ?, lib_pos = ?, collaborative = ?,"
                      " description = COALESCE(?, description) WHERE id = ?",
                      (image, owner, lib_pos, int(collaborative), description, pid))

    # ---- folders ----------------------------------------------------------------------
    def folders(self) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM folders ORDER BY name COLLATE NOCASE")]

    def folder(self, fid: str) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM folders WHERE id = ?", (fid,)).fetchone()
            return dict(r) if r else None

    def create_folder(self, name: str, parent_id: str | None = None, origin: str = "pulsar",
                      spotify_key: str | None = None) -> str:
        fid = uuid.uuid4().hex[:12]
        with self.conn() as c:
            if parent_id and not c.execute("SELECT 1 FROM folders WHERE id = ?", (parent_id,)).fetchone():
                raise KeyError("Folder not found")
            c.execute("INSERT INTO folders (id, name, parent_id, origin, spotify_key, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                      (fid, name.strip() or "New folder", parent_id, origin, spotify_key, time.time()))
        return fid

    def _descendants(self, c: sqlite3.Connection, fid: str) -> set[str]:
        out, todo = set(), [fid]
        while todo:
            cur = todo.pop()
            for r in c.execute("SELECT id FROM folders WHERE parent_id = ?", (cur,)):
                if r["id"] not in out:
                    out.add(r["id"]); todo.append(r["id"])
        return out

    def update_folder(self, fid: str, name: str | None = None, parent_id: str | None | bool = False) -> None:
        """parent_id=False leaves the parent alone; None moves it to the top level."""
        with self.conn() as c:
            if not c.execute("SELECT 1 FROM folders WHERE id = ?", (fid,)).fetchone():
                raise KeyError("Folder not found")
            if name is not None:
                c.execute("UPDATE folders SET name = ? WHERE id = ?", (name.strip() or "Untitled folder", fid))
            if parent_id is not False:
                if parent_id is not None:
                    if not c.execute("SELECT 1 FROM folders WHERE id = ?", (parent_id,)).fetchone():
                        raise KeyError("Folder not found")
                    if parent_id == fid or parent_id in self._descendants(c, fid):
                        raise ValueError("A folder can't go inside itself.")
                c.execute("UPDATE folders SET parent_id = ? WHERE id = ?", (parent_id, fid))
            c.execute("UPDATE folders SET updated_at = ? WHERE id = ?", (time.time(), fid))

    def delete_folder(self, fid: str) -> bool:
        """Delete a folder; what was inside moves up one level (Spotify deletes the contents, we don't)."""
        with self.conn() as c:
            r = c.execute("SELECT parent_id FROM folders WHERE id = ?", (fid,)).fetchone()
            if not r:
                return False
            c.execute("UPDATE playlists SET folder_id = ? WHERE folder_id = ?", (r["parent_id"], fid))
            c.execute("UPDATE folders SET parent_id = ? WHERE parent_id = ?", (r["parent_id"], fid))
            c.execute("DELETE FROM library_meta WHERE item = ?", (f"folder:{fid}",))
            c.execute("DELETE FROM folders WHERE id = ?", (fid,))
            c.execute("INSERT OR REPLACE INTO sync_gone (kind, id, at) VALUES ('folder', ?, ?)", (fid, time.time()))
            return True

    def move_playlist(self, pid: str, folder_id: str | None, manual: bool = True) -> None:
        with self.conn() as c:
            if folder_id and not c.execute("SELECT 1 FROM folders WHERE id = ?", (folder_id,)).fetchone():
                raise KeyError("Folder not found")
            if c.execute("UPDATE playlists SET folder_id = ?, folder_manual = ?, updated_at = ? WHERE id = ?",
                         (folder_id, int(manual), time.time(), pid)).rowcount == 0:
                raise KeyError("Playlist not found")

    def sync_spotify_folders(self, tree: list[dict], mirrors: dict[str, str]) -> int:
        """Make Pulsar's Spotify folders match the Spotify app.
        tree: [{'type': 'folder', 'key', 'name', 'children': [...]}, {'type': 'playlist', 'id'}...]
        mirrors: Spotify playlist id -> Pulsar playlist id. Returns how many folders there are."""
        with self.conn() as c:
            existing = {r["spotify_key"]: r["id"] for r in c.execute("SELECT id, spotify_key FROM folders WHERE origin = 'spotify'")}
            seen: set[str] = set()
            pos = 0

            def walk(nodes: list[dict], parent: str | None) -> None:
                nonlocal pos
                for n in nodes:
                    pos += 1
                    if n["type"] == "folder":
                        fid = existing.get(n["key"])
                        if fid:
                            c.execute("UPDATE folders SET name = ?, parent_id = ?, lib_pos = ? WHERE id = ?",
                                      (n["name"], parent, pos, fid))
                        else:
                            fid = existing[n["key"]] = uuid.uuid4().hex[:12]
                            c.execute("INSERT INTO folders (id, name, parent_id, origin, spotify_key, lib_pos, created_at)"
                                      " VALUES (?, ?, ?, 'spotify', ?, ?, ?)", (fid, n["name"], parent, n["key"], pos, time.time()))
                        seen.add(n["key"])
                        walk(n.get("children", []), fid)
                    elif n.get("id") in mirrors:
                        c.execute("UPDATE playlists SET lib_pos = ?, folder_id = CASE WHEN folder_manual THEN folder_id ELSE ? END"
                                  " WHERE id = ?", (pos, parent, mirrors[n["id"]]))

            walk(tree, None)
            for key, fid in existing.items():
                if key not in seen:  # gone from the Spotify app
                    parent = c.execute("SELECT parent_id FROM folders WHERE id = ?", (fid,)).fetchone()
                    up = parent["parent_id"] if parent else None
                    c.execute("UPDATE playlists SET folder_id = ? WHERE folder_id = ?", (up, fid))
                    c.execute("UPDATE folders SET parent_id = ? WHERE parent_id = ?", (up, fid))
                    c.execute("DELETE FROM folders WHERE id = ?", (fid,))
            return len(seen)

    # ---- pins and recents -------------------------------------------------------------
    def library_meta(self) -> dict[str, dict]:
        with self.conn() as c:
            return {r["item"]: {"pinned_at": r["pinned_at"], "touched_at": r["touched_at"]}
                    for r in c.execute("SELECT * FROM library_meta")}

    def pin(self, item: str, pinned: bool) -> None:
        with self.conn() as c:
            c.execute("INSERT INTO library_meta (item, pinned_at) VALUES (?, ?)"
                      " ON CONFLICT(item) DO UPDATE SET pinned_at = excluded.pinned_at",
                      (item, time.time() if pinned else None))

    def set_pin_order(self, items: list[str]) -> None:
        """Pins, top first. Anything not listed is unpinned; listed items get pinned."""
        now = time.time()
        with self.conn() as c:
            c.execute("UPDATE library_meta SET pinned_at = NULL WHERE pinned_at IS NOT NULL")
            for i, item in enumerate(items):
                c.execute("INSERT INTO library_meta (item, pinned_at) VALUES (?, ?)"
                          " ON CONFLICT(item) DO UPDATE SET pinned_at = excluded.pinned_at", (item, now - i))

    def touch(self, item: str) -> None:
        with self.conn() as c:
            c.execute("INSERT INTO library_meta (item, touched_at) VALUES (?, ?)"
                      " ON CONFLICT(item) DO UPDATE SET touched_at = excluded.touched_at", (item, time.time()))

    def add_to_playlist(self, pid: str, tracks: list[Track], dates: list[float | None] | None = None) -> int:
        """dates: when each went in, for songs from another app (None: that app doesn't say)."""
        with self.conn() as c:
            if not c.execute("SELECT 1 FROM playlists WHERE id = ?", (pid,)).fetchone():
                raise KeyError("Playlist not found")
            keep.remember(c, pid)
            start = c.execute("SELECT COALESCE(MAX(pos) + 1, 0) FROM playlist_items WHERE playlist_id = ?", (pid,)).fetchone()[0]
            now = time.time()
            c.executemany(
                "INSERT INTO playlist_items (playlist_id, pos, track_id, track, added_at) VALUES (?, ?, ?, ?, ?)",
                [(pid, start + i, t.id, t.model_dump_json(), (dates[i] or 0) if dates else now) for i, t in enumerate(tracks)],
            )
            c.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (now, pid))
        return len(tracks)

    def replace_playlist_items(self, pid: str, tracks: list[Track],
                               added: list[tuple[float | None, str | None]] | None = None) -> None:
        """Set a playlist's songs to exactly this list (used by Spotify sync).
        added: (date added, added by) for each song, when known."""
        now = time.time()
        added = added or [(None, None)] * len(tracks)
        with self.conn() as c:
            keep.remember(c, pid)
            before = {r["track_id"]: r["added_at"] for r in c.execute("SELECT track_id, added_at FROM playlist_items WHERE playlist_id = ?", (pid,))}
            c.execute("DELETE FROM playlist_items WHERE playlist_id = ?", (pid,))
            c.executemany(
                "INSERT INTO playlist_items (playlist_id, pos, track_id, track, added_at, added_by) VALUES (?, ?, ?, ?, ?, ?)",
                [(pid, i, t.id, t.model_dump_json(), a[0] or before.get(t.id, now if a[0] is None else 0), a[1]) for i, (t, a) in enumerate(zip(tracks, added))],
            )
            c.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (now, pid))

    def playlist_by_origin_url(self, url: str) -> str | None:
        """The playlist that was imported from this link, if there is one."""
        with self.conn() as c:
            r = c.execute("SELECT id FROM playlists WHERE origin_url = ? ORDER BY created_at LIMIT 1", (url,)).fetchone()
            return r["id"] if r else None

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
                              found: int | None = None, total: int | None = None, loaded: bool | None = None) -> None:
        with self.conn() as c:
            old = c.execute("SELECT found, total, loaded FROM spotify_playlists WHERE spotify_id = ?", (spotify_id,)).fetchone()
            if found is None and old:  # a rename only: keep the counts
                found, total = old["found"], old["total"]
            if loaded is None:
                loaded = bool(old["loaded"]) if old else True
            c.execute(
                "INSERT OR REPLACE INTO spotify_playlists (spotify_id, playlist_id, snapshot_id, name, synced_at, found, total, loaded)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (spotify_id, playlist_id, snapshot_id, name, time.time(), found, total, int(loaded)),
            )

    def spotify_id_for(self, playlist_id: str) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM spotify_playlists WHERE playlist_id = ?", (playlist_id,)).fetchone()
            return dict(r) if r else None

    def spotify_counts(self, playlist_id: str) -> tuple[int | None, int | None]:
        with self.conn() as c:
            r = c.execute("SELECT found, total FROM spotify_playlists WHERE playlist_id = ?", (playlist_id,)).fetchone()
            return (r["found"], r["total"]) if r else (None, None)

    def spotify_track_ids(self) -> dict[str, str]:
        """Pulsar song id -> Spotify track id, for every song matched from Spotify."""
        out: dict[str, str] = {}
        with self.conn() as c:
            for r in c.execute("SELECT spotify_key, json_extract(track, '$.id') AS tid FROM spotify_matches"
                               " WHERE track IS NOT NULL"):
                key = r["spotify_key"]
                if r["tid"] and len(key) == 22 and key.isalnum():  # a real Spotify id, not a name|artist key
                    out.setdefault(r["tid"], key)
        return out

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

    def _rewrite_items(self, c: sqlite3.Connection, pid: str, rows: list) -> None:
        keep.remember(c, pid)
        c.execute("DELETE FROM playlist_items WHERE playlist_id = ?", (pid,))
        c.executemany(
            "INSERT INTO playlist_items (playlist_id, pos, track_id, track, added_at, added_by) VALUES (?, ?, ?, ?, ?, ?)",
            [(pid, i, r["track_id"], r["track"], r["added_at"], r["added_by"]) for i, r in enumerate(rows)],
        )
        c.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (time.time(), pid))

    def remove_from_playlist(self, pid: str, index: int) -> dict:
        """Take one song out. Returns the removed row so restore_to_playlist() can undo it."""
        with self.conn() as c:
            rows = c.execute("SELECT * FROM playlist_items WHERE playlist_id = ? ORDER BY pos", (pid,)).fetchall()
            if not 0 <= index < len(rows):
                raise IndexError("No song at that spot in the playlist")
            gone = dict(rows[index])
            del rows[index]
            self._rewrite_items(c, pid, rows)
        return {"index": index, "track_id": gone["track_id"], "track": gone["track"],
                "added_at": gone["added_at"], "added_by": gone["added_by"]}

    def restore_to_playlist(self, pid: str, removed: dict) -> None:
        """Undo remove_from_playlist(): the song goes back in its old spot, same date added."""
        with self.conn() as c:
            if not c.execute("SELECT 1 FROM playlists WHERE id = ?", (pid,)).fetchone():
                raise KeyError("That playlist doesn't exist anymore")
            rows = [dict(r) for r in c.execute("SELECT * FROM playlist_items WHERE playlist_id = ? ORDER BY pos", (pid,))]
            at = max(0, min(int(removed["index"]), len(rows)))
            rows.insert(at, removed)
            self._rewrite_items(c, pid, rows)

    def move_in_playlist(self, pid: str, src: int, dst: int) -> None:
        with self.conn() as c:
            rows = c.execute("SELECT * FROM playlist_items WHERE playlist_id = ? ORDER BY pos", (pid,)).fetchall()
            if not (0 <= src < len(rows) and 0 <= dst < len(rows)):
                raise IndexError("Playlist position out of range")
            rows.insert(dst, rows.pop(src))
            self._rewrite_items(c, pid, rows)

    # ---- searching your own library -------------------------------------------------
    def search_library(self, query: str, limit: int = 20) -> list[dict]:
        """Songs you already have that match `query`: liked songs, your music files,
        downloads and songs in your playlists. Best matches first, each song once.
        Returns [{"track": Track, "where": "Liked Songs" | "Local files" | "Downloads" | <playlist>}]."""
        words = _fold(query).split()
        if not words:
            return []

        def hay(col: str) -> str:
            return (f"(coalesce(json_extract({col}, '$.title'), '') || ' ' || "
                    f"coalesce(json_extract({col}, '$.artists'), '') || ' ' || coalesce(json_extract({col}, '$.album'), ''))")

        def matching(text: str, folded: str | None = None, needs_fold: str | None = None) -> tuple[str, list[str]]:
            """Every word somewhere in `text`. Plain-English rows are compared by SQLite itself
            (fast); only rows with accents go through pulsar_fold, so "cafe" still finds "Café"."""
            folded = folded or f"pulsar_fold({text})"
            needs_fold = needs_fold or f"{text} GLOB '*[^ -~]*'"  # anything outside plain ASCII
            esc = [w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") for w in words]
            fast = " AND ".join(f"{text} LIKE ? ESCAPE '\\'" for _ in words)
            slow = " AND ".join(f"{folded} LIKE ? ESCAPE '\\'" for _ in words)
            pats = [f"%{w}%" for w in esc]
            return f"(({fast}) OR (({needs_fold}) AND {slow}))", pats + pats

        found: list[tuple[Track, str, int]] = []  # (song, where, source rank)
        cap = max(limit * 10, 200)  # enough candidates to rank; big libraries stay quick
        with self.conn() as c:
            c.create_function("pulsar_fold", 1, _fold, deterministic=True)
            c.create_function("pulsar_names", 1, _names, deterministic=True)
            cond, args = matching(hay("track"))
            for r in c.execute(f"SELECT track FROM likes WHERE {cond} ORDER BY liked_at DESC LIMIT ?", (*args, cap)):
                found.append((Track.model_validate_json(r["track"]), "Liked Songs", 0))
            local_text = "(title || ' ' || artists || ' ' || coalesce(album, ''))"  # artists: JSON, \\u-escaped
            cond_l, args_l = matching(
                local_text, folded="pulsar_fold(title || ' ' || pulsar_names(artists) || ' ' || coalesce(album, ''))",
                needs_fold=f"{local_text} GLOB '*[^ -~]*' OR instr(artists, '\\u') > 0")
            for r in c.execute(f"SELECT *, {books.IS_BOOK} AS book FROM local_tracks WHERE {cond_l} LIMIT ?", (*args_l, cap)):
                found.append((_row_to_track(r), "Local files", 1))
            for r in c.execute(f"SELECT track FROM downloads WHERE pinned = 1 AND {cond} ORDER BY used_at DESC LIMIT ?", (*args, cap)):
                found.append((Track.model_validate_json(r["track"]), "Downloads", 2))
            cond_p, args_p = matching(hay("i.track"))
            for r in c.execute(
                f"""SELECT i.track, p.name FROM playlist_items i JOIN playlists p ON p.id = i.playlist_id
                    WHERE {cond_p} ORDER BY p.updated_at DESC, i.pos LIMIT ?""", (*args_p, cap)):
                found.append((Track.model_validate_json(r["track"]), r["name"], 3))

        q = " ".join(words)

        def score(t: Track) -> int | None:
            title, people = _fold(t.title), _fold(" ".join(t.artists))
            hay = f"{title} {people} {_fold(t.album or '')}"
            if not all(w in hay for w in words):
                return None  # matched only across JSON quoting (e.g. two artists' names)
            if title == q:
                return 0
            if title.startswith(q):
                return 1
            if all(w in title for w in words):
                return 2
            if all(w in f"{title} {people}" for w in words):
                return 3
            return 4

        ranked = []
        for n, (t, where, src) in enumerate(found):
            sc = score(t)
            if sc is not None:
                ranked.append((sc, src, n, t, where))
        ranked.sort(key=lambda x: x[:3])
        out, seen_ids, seen_songs = [], set(), set()
        for _, _, _, t, where in ranked:
            song = (_fold(t.title), _fold(t.artists[0]) if t.artists else "")
            if t.id in seen_ids or song in seen_songs:
                continue  # each song once, from the best place it lives
            seen_ids.add(t.id)
            seen_songs.add(song)
            out.append({"track": t, "where": where})
            if len(out) >= limit:
                break
        return out

    # ---- downloads / cache --------------------------------------------------------
    def download_path(self, track_id: str) -> str | None:
        with self.conn() as c:
            r = c.execute("SELECT path FROM downloads WHERE id = ?", (track_id,)).fetchone()
            if r:
                c.execute("UPDATE downloads SET used_at = ? WHERE id = ?", (time.time(), track_id))
            return r["path"] if r else None

    def save_download(self, track: Track, path: str, size: int, pinned: bool, by_list: bool = False) -> None:
        """by_list: a downloaded playlist wants it. A song you picked yourself stays yours."""
        with self.conn() as c:
            c.execute(
                """INSERT INTO downloads (id, track, path, size, pinned, used_at, by_list) VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET track = excluded.track, path = excluded.path, size = excluded.size,
                     by_list = CASE WHEN excluded.pinned = 0 THEN by_list WHEN pinned = 0 THEN excluded.by_list
                                    ELSE MIN(by_list, excluded.by_list) END,
                     pinned = MAX(pinned, excluded.pinned), used_at = excluded.used_at""",
                (track.id, track.model_dump_json(), path, size, int(pinned), time.time(), int(by_list)),
            )

    def pin_download(self, track_id: str, pinned: bool) -> bool:
        with self.conn() as c:
            return c.execute("UPDATE downloads SET pinned = ?, by_list = 0 WHERE id = ?", (int(pinned), track_id)).rowcount > 0

    # ---- playlists kept downloaded (offline.py) ----
    # Every song the downloaded playlists have. Local files are on the PC already.
    _WANTED = """(SELECT id, track, 0 AS list_at, -liked_at AS place FROM likes
                    WHERE id NOT LIKE 'local:%' AND EXISTS (SELECT 1 FROM offline_lists WHERE key = 'liked')
                  UNION ALL
                  SELECT i.track_id, i.track, o.added_at, i.pos FROM playlist_items i
                    JOIN playlist_tree w ON w.id = i.playlist_id
                    JOIN offline_lists o ON o.key = 'playlist:' || w.root WHERE i.track_id NOT LIKE 'local:%')"""

    def add_offline_list(self, key: str) -> None:
        with self.conn() as c:
            c.execute("INSERT OR IGNORE INTO offline_lists (key, added_at) VALUES (?, ?)", (key, time.time()))

    def remove_offline_list(self, key: str) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM offline_lists WHERE key = ?", (key,))

    def clear_offline(self) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM offline_lists")
            c.execute("DELETE FROM offline_picks")

    def offline_pick(self, tracks: list[Track]) -> None:
        now = time.time()
        with self.conn() as c:
            c.executemany("INSERT OR IGNORE INTO offline_picks (id, track, added_at) VALUES (?, ?, ?)",
                          [(t.id, t.model_dump_json(), now + n / 1000) for n, t in enumerate(tracks)])

    def offline_unpick(self, track_id: str) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM offline_picks WHERE id = ?", (track_id,))

    def offline_idle(self) -> bool:
        """Nothing is kept downloaded and nothing is waiting."""
        with self.conn() as c:
            return not c.execute("""SELECT EXISTS (SELECT 1 FROM offline_lists) OR EXISTS (SELECT 1 FROM offline_picks)
                                    OR EXISTS (SELECT 1 FROM downloads WHERE by_list = 1)""").fetchone()[0]

    def offline_next(self, skip: set[str]) -> tuple[Track, bool] | None:
        """The next song to get, and whether you picked it yourself (those go first)."""
        with self.conn() as c:
            for r in c.execute("SELECT id, track FROM offline_picks ORDER BY added_at"):
                if r["id"] not in skip:
                    return Track.model_validate_json(r["track"]), True
            for r in c.execute(f"""SELECT w.id, w.track FROM {self._WANTED} w LEFT JOIN downloads d ON d.id = w.id AND d.pinned = 1
                                   WHERE d.id IS NULL ORDER BY w.list_at, w.place"""):
                if r["id"] not in skip:
                    return Track.model_validate_json(r["track"]), False
        return None

    def offline_left(self) -> int:
        with self.conn() as c:
            return c.execute(f"""SELECT COUNT(*) FROM (SELECT id FROM offline_picks UNION SELECT w.id FROM {self._WANTED} w
                                 LEFT JOIN downloads d ON d.id = w.id AND d.pinned = 1 WHERE d.id IS NULL)""").fetchone()[0]

    def offline_unwanted(self) -> list[tuple[str, int]]:
        with self.conn() as c:
            return [(r["id"], r["size"]) for r in c.execute(
                f"SELECT id, size FROM downloads WHERE by_list = 1 AND id NOT IN (SELECT id FROM {self._WANTED})")]

    def offline_wanted(self) -> set[str]:
        """Songs this profile's downloaded playlists (and picks) need."""
        with self.conn() as c:
            return {r[0] for r in c.execute(f"SELECT id FROM {self._WANTED} UNION SELECT id FROM offline_picks")}

    def offline_progress(self) -> dict[str, dict]:
        """Each downloaded playlist: how many different songs it has, and how many are here."""
        out = {}
        with self.conn() as c:
            for r in c.execute("SELECT key FROM offline_lists").fetchall():
                rows, args = self._list_rows(r["key"])
                n = c.execute(f"""SELECT COUNT(*) AS total, COUNT(d.id) AS done FROM (SELECT DISTINCT id FROM {rows}) s
                                  LEFT JOIN downloads d ON d.id = s.id AND d.pinned = 1""", args).fetchone()
                out[r["key"]] = {"total": n["total"], "done": n["done"]}
        return out

    @staticmethod
    def _list_rows(key: str) -> tuple[str, tuple]:
        if key == "liked":
            return "(SELECT id, track FROM likes WHERE id NOT LIKE 'local:%')", ()
        return ("(SELECT track_id AS id, track FROM playlist_items WHERE playlist_id IN (SELECT id FROM playlist_tree WHERE root = ?) AND track_id NOT LIKE 'local:%')",
                (key.split(":", 1)[1],))

    def offline_missing_size(self, key: str) -> tuple[int, float, int]:
        """What's left to get for a playlist: songs, their seconds, and how many have no known length."""
        rows, args = self._list_rows(key)
        with self.conn() as c:
            r = c.execute(f"""SELECT COUNT(*) AS n, SUM(secs) AS secs, SUM(secs IS NULL) AS unknown FROM
                              (SELECT s.id, MAX(json_extract(s.track, '$.duration')) AS secs FROM {rows} s
                               LEFT JOIN downloads d ON d.id = s.id AND d.pinned = 1 WHERE d.id IS NULL GROUP BY s.id)""", args).fetchone()
        return r["n"], r["secs"] or 0.0, r["unknown"] or 0

    def offline_kept(self, key: str) -> int:
        """Songs of a playlist that are still downloaded."""
        rows, args = self._list_rows(key)
        with self.conn() as c:
            return c.execute(f"SELECT COUNT(DISTINCT s.id) FROM {rows} s JOIN downloads d ON d.id = s.id AND d.pinned = 1", args).fetchone()[0]

    def offline_lists_with(self, track_id: str) -> list[str]:
        """Names of the downloaded playlists that have this song."""
        with self.conn() as c:
            names = [r["name"] for r in c.execute("""SELECT DISTINCT p.name FROM playlists p JOIN offline_lists o ON o.key = 'playlist:' || p.id
                                                     JOIN playlist_tree w ON w.root = p.id JOIN playlist_items i ON i.playlist_id = w.id WHERE i.track_id = ?""", (track_id,))]
            liked = c.execute("""SELECT 1 FROM likes WHERE id = ? AND EXISTS (SELECT 1 FROM offline_lists WHERE key = 'liked')""", (track_id,)).fetchone()
        return (["Liked Songs"] if liked else []) + names

    def leave_download_to_lists(self, track_id: str) -> None:
        with self.conn() as c:
            c.execute("UPDATE downloads SET by_list = 1 WHERE id = ? AND pinned = 1", (track_id,))

    def downloads_size(self) -> int:
        with self.conn() as c:
            return c.execute("SELECT COALESCE(SUM(size), 0) FROM downloads WHERE pinned = 1").fetchone()[0]

    def download_files(self) -> set[str]:
        with self.conn() as c:
            return {re.split(r"[\\/]", r["path"])[-1] for r in c.execute("SELECT path FROM downloads")}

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


    # ---- loudness ------------------------------------------------------------------
    def get_loudness(self, track_id: str) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT lufs, peak, measured_at FROM loudness WHERE track_id = ?", (track_id,)).fetchone()
        return dict(r) if r else None

    def save_loudness(self, track_id: str, lufs: float | None, peak: float | None) -> None:
        with self.conn() as c:
            c.execute("INSERT OR REPLACE INTO loudness (track_id, lufs, peak, measured_at) VALUES (?, ?, ?, ?)",
                      (track_id, lufs, peak, time.time()))

    def waveform(self, track_id: str) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT peaks, made_at, sound_from, sound_to FROM waveforms WHERE track_id = ?", (track_id,)).fetchone()
        return {"peaks": list(r["peaks"]) if r["peaks"] else None, "made_at": r["made_at"],
                "edges": None if r["sound_from"] is None else (r["sound_from"], r["sound_to"])} if r else None

    def waveforms(self, track_ids: list[str]) -> dict[str, list[int]]:
        if not track_ids:
            return {}
        marks = ",".join("?" * len(track_ids))
        with self.conn() as c:
            rows = c.execute(f"SELECT track_id, peaks FROM waveforms WHERE peaks IS NOT NULL AND track_id IN ({marks})", track_ids)
            return {r["track_id"]: list(r["peaks"]) for r in rows}

    def save_waveform(self, track_id: str, peaks: list[int] | None, edges: tuple[float, float] | None = None) -> None:
        with self.conn() as c:
            c.execute("INSERT OR REPLACE INTO waveforms (track_id, peaks, made_at, sound_from, sound_to) VALUES (?, ?, ?, ?, ?)",
                      (track_id, bytes(peaks) if peaks else None, time.time(), *(edges or (None, None))))

    def loudness_count(self) -> int:
        with self.conn() as c:
            return c.execute("SELECT COUNT(*) FROM loudness WHERE lufs IS NOT NULL").fetchone()[0]

    # ---- followed artists and their new releases --------------------------------------
    def follow_artist(self, artist_id: str, name: str, cover: str | None) -> None:
        with self.conn() as c:
            c.execute("INSERT INTO followed_artists (artist_id, name, cover, followed_at) VALUES (?, ?, ?, ?)"
                      " ON CONFLICT(artist_id) DO UPDATE SET name = excluded.name, cover = COALESCE(excluded.cover, cover)",
                      (artist_id, name, cover, time.time()))

    def unfollow_artist(self, artist_id: str) -> bool:
        with self.conn() as c:
            gone = c.execute("DELETE FROM followed_artists WHERE artist_id = ?", (artist_id,)).rowcount
            c.execute("DELETE FROM releases WHERE artist_id = ?", (artist_id,))
        return bool(gone)

    def followed_artists(self) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM followed_artists ORDER BY name COLLATE NOCASE")]

    def is_following(self, artist_id: str) -> bool:
        with self.conn() as c:
            return c.execute("SELECT 1 FROM followed_artists WHERE artist_id = ?", (artist_id,)).fetchone() is not None

    def mark_artist_checked(self, artist_id: str) -> None:
        with self.conn() as c:
            c.execute("UPDATE followed_artists SET checked_at = ? WHERE artist_id = ?", (time.time(), artist_id))

    def known_releases(self, artist_id: str) -> set[str]:
        with self.conn() as c:
            return {r[0] for r in c.execute("SELECT browse_id FROM releases WHERE artist_id = ?", (artist_id,))}

    def add_releases(self, rows: list[dict]) -> None:
        now = time.time()
        with self.conn() as c:
            c.executemany(
                "INSERT OR IGNORE INTO releases (browse_id, artist_id, artist, title, kind, year, cover, found_at, is_new, seen)"
                " VALUES (:browse_id, :artist_id, :artist, :title, :kind, :year, :cover, :found_at, :is_new, :seen)",
                [{"found_at": now, "seen": 0, **r} for r in rows])

    def releases(self, limit: int = 100) -> list[dict]:
        """Newest first: what came out since you followed, then this year's from before. What a label you
        follow put out is left out when the artist's own row for it is there too."""
        with self.conn() as c:
            rows = [dict(r) for r in c.execute(
                "SELECT * FROM releases WHERE is_new = 1 OR year = ? ORDER BY is_new DESC, found_at DESC, year DESC LIMIT ?",
                (time.strftime("%Y"), limit))]
        name = lambda r: (_fold(r["title"]), _fold(r["artist"]))  # noqa: E731
        own = {name(r) for r in rows if not r["browse_id"].startswith("mb:")}
        return [r for r in rows if not r["browse_id"].startswith("mb:") or name(r) not in own]

    def unseen_releases(self) -> int:
        with self.conn() as c:
            return c.execute("SELECT COUNT(*) FROM releases WHERE is_new = 1 AND seen = 0").fetchone()[0]

    def release(self, browse_id: str) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM releases WHERE browse_id = ?", (browse_id,)).fetchone()
        return dict(r) if r else None

    def mark_releases_seen(self) -> None:
        with self.conn() as c:
            c.execute("UPDATE releases SET seen = 1 WHERE seen = 0")

    # ---- concerts ----------------------------------------------------------------------
    def save_concerts(self, rows: list[dict], artists: list[str]) -> list[dict]:
        """What's on now for these artists. Shows that are gone from the list go. Returns the new ones."""
        new, now = [], time.time()
        with self.conn() as c:
            have = {r["id"]: r["artist"] for r in c.execute("SELECT id, artist FROM concerts")}
            ids = {r["id"] for r in rows}
            c.executemany("DELETE FROM concerts WHERE id = ?", [(i,) for i, a in have.items() if a in artists and i not in ids])
            for r in rows:
                if r["id"] not in have:
                    new.append(r)
                c.execute("INSERT INTO concerts (id, artist, day, data, found_at) VALUES (?, ?, ?, ?, ?)"
                          " ON CONFLICT(id) DO UPDATE SET day = excluded.day, data = excluded.data",
                          (r["id"], r["artist"], r["day"], json.dumps(r), now))
        return new

    def concerts(self, artist: str | None = None) -> list[dict]:
        sql, args = "SELECT data, found_at, seen FROM concerts WHERE day >= ?", [time.strftime("%Y-%m-%d")]
        if artist:
            sql, args = sql + " AND artist = ?", [*args, artist]
        with self.conn() as c:
            return [{**json.loads(r["data"]), "found_at": r["found_at"], "seen": bool(r["seen"])}
                    for r in c.execute(sql + " ORDER BY day, id", args)]

    def unseen_concerts(self) -> int:
        with self.conn() as c:
            return c.execute("SELECT COUNT(*) FROM concerts WHERE seen = 0 AND day >= ?", (time.strftime("%Y-%m-%d"),)).fetchone()[0]

    def mark_concerts_seen(self) -> None:
        with self.conn() as c:
            c.execute("UPDATE concerts SET seen = 1 WHERE seen = 0")

    def clear_concerts(self) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM concerts")

    # ---- songs and artists kept out of radio ------------------------------------------
    def hide_from_radio(self, kind: str, key: str, label: str) -> None:
        with self.conn() as c:
            c.execute("INSERT OR REPLACE INTO radio_hidden (kind, key, label, added_at) VALUES (?, ?, ?, ?)",
                      (kind, _fold(key) if kind == "artist" else key, label, time.time()))

    def unhide_from_radio(self, kind: str, key: str) -> bool:
        with self.conn() as c:
            return bool(c.execute("DELETE FROM radio_hidden WHERE kind = ? AND key = ?",
                                  (kind, _fold(key) if kind == "artist" else key)).rowcount)

    def radio_hidden(self) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT kind, key, label, added_at FROM radio_hidden ORDER BY added_at DESC")]

    def radio_filter(self, tracks: list[Track]) -> list[Track]:
        """Radio without the songs and artists you said not to play there."""
        with self.conn() as c:
            r = c.execute("SELECT value FROM keep_kv WHERE key = 'rest'").fetchone()
        resting = {i for i, x in json.loads(r["value"]).items() if x["until"] > time.time()} if r else ()  # sift.Rest
        if resting:
            tracks = [t for t in tracks if t.id not in resting]
        hidden = self.radio_hidden()
        if not hidden:
            return tracks
        songs = {h["key"] for h in hidden if h["kind"] == "song"}
        names = {h["key"] for h in hidden if h["kind"] == "artist"}
        return [t for t in tracks if t.id not in songs and not any(_fold(a) in names for a in t.artists)]

    # ---- where you left off in long tracks (mixes, podcasts, DJ sets) -----------------
    def resume_point(self, track_id: str) -> float | None:
        with self.conn() as c:
            r = c.execute("SELECT position FROM resume_points WHERE track_id = ?", (track_id,)).fetchone()
        return r[0] if r else None

    def save_resume_point(self, track_id: str, position: float | None) -> None:
        with self.conn() as c:
            if position is None:
                c.execute("DELETE FROM resume_points WHERE track_id = ?", (track_id,))
            else:
                c.execute("INSERT OR REPLACE INTO resume_points (track_id, position, updated_at) VALUES (?, ?, ?)",
                          (track_id, position, time.time()))
                c.execute("DELETE FROM resume_points WHERE track_id NOT IN"
                          " (SELECT track_id FROM resume_points ORDER BY updated_at DESC LIMIT 200)")


def _fold(s: str) -> str:
    """Lowercase, no accents, single spaces: how library search compares words."""
    s = unicodedata.normalize("NFKD", s or "").lower()
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s).strip()


def _names(artists_json: str | None) -> str:
    """A stored JSON list of artists as plain words (the JSON can hold \\u escapes)."""
    try:
        names = json.loads(artists_json or "[]")
        return " ".join(str(n) for n in names) if isinstance(names, list) else str(names)
    except ValueError:
        return artists_json or ""


def song_key(t) -> str:
    """'title|first artist', loosely written, for spotting the same song across copies."""
    from .importers import _norm, _version_words
    title = (t["title"] if isinstance(t, dict) else t.title) or ""
    artists = (t.get("artists") if isinstance(t, dict) else t.artists) or [""]
    version = ",".join(sorted(_version_words(title) - {"remaster", "remastered"}))  # a remix isn't the song
    return f"{_norm(title)}|{_norm(artists[0] or '')}|{version}"


COUNTS = 30  # seconds: a song you left sooner than this was a skip, not a play


def skipped(track: str, started: float, next_start: float | None) -> bool:
    """History notes a song when it starts, so one with the next song right behind it wasn't listened to."""
    gap = COUNTS if next_start is None else next_start - started
    return gap < COUNTS and gap < 0.4 * (json.loads(track).get("duration") or 200)  # a 20 second intro counts sooner


def heard(rows: list, after: float | None = None) -> list:
    """The ones of these starts (oldest first) that count as plays. after: when the song after the last one started."""
    return [r for r, b in zip(rows, [*(r["played_at"] for r in rows[1:]), after]) if not skipped(r["track"], r["played_at"], b)]


def _playlist_row(r: sqlite3.Row) -> dict:
    return {
        "id": r["id"], "name": r["name"], "description": r["description"],
        "origin": r["origin"], "origin_url": r["origin_url"],
        "created_at": r["created_at"], "updated_at": r["updated_at"], "made_at": r["made_at"],
        "image": r["cover"] or r["image"], "cover": r["cover"], "owner": r["owner"], "folder_id": r["folder_id"], "lib_pos": r["lib_pos"],
        "collaborative": bool(r["collaborative"]), "folder_manual": bool(r["folder_manual"]),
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
        spoken=True if r["book"] else None,
    )
