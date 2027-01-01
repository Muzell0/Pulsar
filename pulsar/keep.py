"""Nothing you make gets lost: a playlist's older days, the trash, and covers you picked.

A playlist's list is kept just before the first change of a new day, so there's one copy for each
day it changed: how it was when that day ended.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
import zlib
from datetime import date, datetime
from pathlib import Path

from . import circles, gigs

KEEP_DAYS = 30        # how long the trash keeps a playlist
KEEP_VERSIONS = 60    # how many days of a playlist's past are kept
COVER_NAME = re.compile(r"[0-9a-f]{16}\.(jpg|png|webp|gif)")
MAX_COVER = 8 * 1024 * 1024
ITEM = ("track_id", "track", "added_at", "added_by")

SCHEMA = """
CREATE TABLE IF NOT EXISTS playlist_days (
    playlist_id TEXT NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    day TEXT NOT NULL,          -- 2026-12-23, on this PC's clock
    count INTEGER NOT NULL,
    items BLOB NOT NULL,        -- the songs, zipped JSON
    PRIMARY KEY (playlist_id, day)
);
CREATE TABLE IF NOT EXISTS trash (
    id TEXT PRIMARY KEY,        -- the playlist's own id: it comes back as itself
    name TEXT NOT NULL,
    count INTEGER NOT NULL,
    data BLOB NOT NULL,
    deleted_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS old_plays (
    app TEXT NOT NULL,
    at INTEGER NOT NULL,
    key TEXT NOT NULL,          -- song_key: the same song in any app
    title TEXT NOT NULL,
    artist TEXT NOT NULL,
    album TEXT,
    seconds INTEGER,            -- how long it really played, when the app says
    yt TEXT,                    -- its YouTube id, when the app says
    PRIMARY KEY (at, key, app)
);
CREATE INDEX IF NOT EXISTS old_plays_key ON old_plays(key);
CREATE TABLE IF NOT EXISTS dead_songs (
    track_id TEXT PRIMARY KEY,
    track TEXT NOT NULL,
    why TEXT NOT NULL,
    at REAL NOT NULL,
    kept INTEGER NOT NULL DEFAULT 0   -- you said to leave it alone
);
CREATE TABLE IF NOT EXISTS smart_lists (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    rules TEXT NOT NULL,       -- {"all": true, "rules": [[field, op, value]], "sort": "plays", "limit": 100}
    made_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS keep_kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- A playlist inside another (shape.py). Whoever reads "all of a playlist" goes through playlist_tree.
CREATE TABLE IF NOT EXISTS playlist_inside (
    parent TEXT NOT NULL,
    child TEXT NOT NULL,
    pos INTEGER NOT NULL,
    PRIMARY KEY (parent, child)
);
CREATE VIEW IF NOT EXISTS playlist_tree AS
    WITH RECURSIVE t(root, id) AS (SELECT id, id FROM playlists UNION SELECT t.root, n.child FROM playlist_inside n JOIN t ON n.parent = t.id JOIN playlists p ON p.id = n.child)
    SELECT root, id FROM t;
""" + circles.SCHEMA + gigs.SCHEMA

pack = lambda v: zlib.compress(json.dumps(v, separators=(",", ":")).encode())  # noqa: E731
unpack = lambda b: json.loads(zlib.decompress(b))  # noqa: E731
day_of = lambda at: datetime.fromtimestamp(at).date().isoformat()  # noqa: E731


def _items(c: sqlite3.Connection, pid: str) -> list[dict]:
    return [{k: r[k] for k in ITEM} for r in c.execute(
        "SELECT track_id, track, added_at, added_by FROM playlist_items WHERE playlist_id = ? ORDER BY pos", (pid,))]


def _put_items(c: sqlite3.Connection, pid: str, rows: list[dict]) -> None:
    c.execute("DELETE FROM playlist_items WHERE playlist_id = ?", (pid,))
    c.executemany("INSERT INTO playlist_items (playlist_id, pos, track_id, track, added_at, added_by) VALUES (?, ?, ?, ?, ?, ?)",
                  [(pid, i, *(r[k] for k in ITEM)) for i, r in enumerate(rows)])


# ---- a playlist's past -------------------------------------------------------------
def remember(c: sqlite3.Connection, pid: str) -> None:
    """Call before a playlist's songs change."""
    r = c.execute("SELECT COALESCE(songs_at, updated_at) AS at FROM playlists WHERE id = ?", (pid,)).fetchone()
    if not r:
        return
    c.execute("UPDATE playlists SET songs_at = ? WHERE id = ?", (time.time(), pid))
    if day_of(r["at"]) >= date.today().isoformat():
        return
    items = _items(c, pid)
    if not items:
        return
    c.execute("INSERT OR REPLACE INTO playlist_days (playlist_id, day, count, items) VALUES (?, ?, ?, ?)",
              (pid, day_of(r["at"]), len(items), pack(items)))
    c.execute("DELETE FROM playlist_days WHERE playlist_id = ? AND day NOT IN"
              " (SELECT day FROM playlist_days WHERE playlist_id = ? ORDER BY day DESC LIMIT ?)", (pid, pid, KEEP_VERSIONS))


def _diff(old: list[dict], new: list[dict]) -> dict:
    a, b = {i["track_id"] for i in old}, {i["track_id"] for i in new}
    title = lambda i: (lambda t: f"{t.get('title')}, {', '.join(t.get('artists') or [])}".strip(", "))(json.loads(i["track"]))  # noqa: E731
    added, removed = [i for i in new if i["track_id"] not in a], [i for i in old if i["track_id"] not in b]
    return {"added": len(added), "removed": len(removed), "added_names": [title(i) for i in added[:8]],
            "removed_names": [title(i) for i in removed[:8]], "moved": not added and not removed and [i["track_id"] for i in old] != [i["track_id"] for i in new]}


def history(db, pid: str) -> list[dict]:
    """Newest first: [{"day", "count", "now", ...what changed since the day before it}]."""
    with db.conn() as c:
        r = c.execute("SELECT COALESCE(songs_at, updated_at) AS at FROM playlists WHERE id = ?", (pid,)).fetchone()
        if not r:
            raise KeyError(pid)
        days = [(d["day"], unpack(d["items"])) for d in c.execute("SELECT day, items FROM playlist_days WHERE playlist_id = ? ORDER BY day", (pid,))]
        today = _items(c, pid)
    days = [d for d in days if d[0] < day_of(r["at"])] + [(day_of(r["at"]), today)]
    out, before = [], None
    for i, (day, items) in enumerate(days):
        change = _diff(before, items) if before is not None else None
        last = i == len(days) - 1
        if change is None or last or change["added"] or change["removed"] or change["moved"]:
            out.append({"day": day, "count": len(items), "now": last, "change": change})
            before = items
    return out[::-1]


def day_tracks(db, pid: str, day: str) -> list[dict]:
    with db.conn() as c:
        r = c.execute("SELECT items FROM playlist_days WHERE playlist_id = ? AND day = ?", (pid, day)).fetchone()
        if not r:
            raise KeyError(day)
        return [json.loads(i["track"]) for i in unpack(r["items"])]


def bring_back(db, pid: str, day: str):
    """The playlist as it was that day. Returns a way to undo it."""
    with db.conn() as c:
        r = c.execute("SELECT items FROM playlist_days WHERE playlist_id = ? AND day = ?", (pid, day)).fetchone()
        if not r:
            raise KeyError(day)
        now = _items(c, pid)
        remember(c, pid)
        _set(c, pid, unpack(r["items"]))

    def undo():
        with db.conn() as c:
            _set(c, pid, now)
    return undo


def _set(c: sqlite3.Connection, pid: str, rows: list[dict]) -> None:
    _put_items(c, pid, rows)
    c.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (time.time(), pid))


# ---- the trash ---------------------------------------------------------------------
def whole(c: sqlite3.Connection, pid: str) -> dict | None:
    """Everything about a playlist: what it's called and looks like, its songs, its older days and its pin."""
    r = c.execute("SELECT * FROM playlists WHERE id = ?", (pid,)).fetchone()
    if not r:
        return None
    pin = c.execute("SELECT pinned_at FROM library_meta WHERE item = ?", (f"playlist:{pid}",)).fetchone()
    return {"playlist": dict(r), "items": _items(c, pid), "pinned_at": pin and pin["pinned_at"],
            "days": [[d["day"], unpack(d["items"])] for d in c.execute("SELECT day, items FROM playlist_days WHERE playlist_id = ?", (pid,))]}


def put_whole(c: sqlite3.Connection, d: dict) -> str:
    """A playlist from whole() is back as itself, and not deleted anymore for your other PC either."""
    cols = {x["name"] for x in c.execute("PRAGMA table_info(playlists)")}
    was = d["playlist"]
    p = {k: v for k, v in {**was, "songs_at": was.get("songs_at") or was.get("updated_at"), "updated_at": time.time()}.items() if k in cols}
    pid = p["id"]
    if p.get("folder_id") and not c.execute("SELECT 1 FROM folders WHERE id = ?", (p["folder_id"],)).fetchone():
        p["folder_id"] = None
    c.execute(f"INSERT OR REPLACE INTO playlists ({', '.join(p)}) VALUES ({', '.join('?' * len(p))})", list(p.values()))
    _put_items(c, pid, d["items"])
    c.executemany("INSERT OR REPLACE INTO playlist_days (playlist_id, day, count, items) VALUES (?, ?, ?, ?)",
                  [(pid, day, len(items), pack(items)) for day, items in d.get("days") or []])
    if d.get("pinned_at"):
        c.execute("INSERT OR REPLACE INTO library_meta (item, pinned_at) VALUES (?, ?)", (f"playlist:{pid}", d["pinned_at"]))
    c.execute("DELETE FROM sync_gone WHERE kind = 'playlist' AND id = ?", (pid,))
    return p["name"]


def bin_playlist(c: sqlite3.Connection, pid: str) -> None:
    """Call before a playlist is deleted. Playlists that only mirror Spotify come back by themselves."""
    d = whole(c, pid)
    if not d or d["playlist"]["origin"] == "spotify-sync":
        return
    c.execute("INSERT OR REPLACE INTO trash (id, name, count, data, deleted_at) VALUES (?, ?, ?, ?, ?)",
              (pid, d["playlist"]["name"], len(d["items"]), pack(d), time.time()))


def trash(db) -> list[dict]:
    with db.conn() as c:
        c.execute("DELETE FROM trash WHERE deleted_at < ?", (time.time() - KEEP_DAYS * 86400,))
        return [{"id": r["id"], "name": r["name"], "count": r["count"], "deleted_at": r["deleted_at"],
                 "days_left": max(1, KEEP_DAYS - int((time.time() - r["deleted_at"]) // 86400))}
                for r in c.execute("SELECT id, name, count, deleted_at FROM trash ORDER BY deleted_at DESC")]


def put_back(db, pid: str) -> str:
    with db.conn() as c:
        r = c.execute("SELECT data FROM trash WHERE id = ?", (pid,)).fetchone()
        if not r:
            raise KeyError(pid)
        name = put_whole(c, unpack(r["data"]))
        c.execute("DELETE FROM trash WHERE id = ?", (pid,))
        return name


def empty(db, pid: str | None = None) -> None:
    with db.conn() as c:
        c.execute("DELETE FROM trash" + (" WHERE id = ?" if pid else ""), (pid,) if pid else ())


# ---- covers you picked -------------------------------------------------------------
def picture_kind(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return "gif" if data[:6] in (b"GIF87a", b"GIF89a") else None


def save_cover(folder: Path, data: bytes) -> str:
    """Keeps a picture and returns the address to show it from."""
    kind = picture_kind(data)
    if not kind:
        raise ValueError("That isn't a picture Pulsar can use. Pick a JPG, PNG, WebP or GIF.")
    if len(data) > MAX_COVER:
        raise ValueError("That picture is too big. Pick one under 8 MB.")
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex[:16]}.{kind}"
    (folder / name).write_bytes(data)
    return f"/api/playlist-cover/{name}"


def set_cover(db, pid: str, url: str | None) -> bool:
    with db.conn() as c:
        return c.execute("UPDATE playlists SET cover = ?, updated_at = ? WHERE id = ?", (url, time.time(), pid)).rowcount > 0

