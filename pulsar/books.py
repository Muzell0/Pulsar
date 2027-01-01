"""Audiobooks from your own files, and bookmarks and chapters for anything long.

A file is part of an audiobook when it's an .m4b, when a folder above it is called Audiobooks, or when you
said so (a song's ••• menu). Files with the same album in the same folder are one book, in file name order.
Books stay out of Local files, your stats and mixes. Each remembers where you stopped, on every device.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
import uuid

from .models import Track

SCHEMA = """
CREATE TABLE IF NOT EXISTS book_folders (folder TEXT PRIMARY KEY, yes INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS chapters (track_id TEXT PRIMARY KEY, mtime REAL NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS book_spots (book TEXT PRIMARY KEY, track_id TEXT NOT NULL, position REAL NOT NULL, at REAL NOT NULL, done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS bookmarks (id TEXT PRIMARY KEY, track_id TEXT NOT NULL, position REAL NOT NULL, note TEXT NOT NULL DEFAULT '', at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_bookmarks ON bookmarks(track_id, position);
"""
SHARED = ("book_folders", "chapters")
_P = "replace(path, '\\', '/')"
# Is this row of local_tracks part of a book? What you said about its folder counts most.
IS_BOOK = (f"COALESCE((SELECT yes FROM book_folders WHERE instr({_P}, folder || '/') = 1 ORDER BY length(folder) DESC LIMIT 1),"
           f" lower(path) LIKE '%.m4b' OR lower({_P}) LIKE '%/audiobooks/%' OR lower({_P}) LIKE '%/audiobook/%' OR lower({_P}) LIKE '%/audio books/%')")


def folder_of(path: str) -> str:
    return path.replace("\\", "/").rpartition("/")[0]


def _natural(s: str) -> list:
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"(\d+)", s.lower()) if x]


def read_chapters(text: str) -> list[dict]:
    """[{start, end, title}] from what ffmpeg writes as metadata."""
    out = []
    for block in re.split(r"(?m)^\[CHAPTER\]\s*$", text)[1:]:
        d = dict(re.findall(r"(?m)^(TIMEBASE|START|END|title)=(.*)$", block))
        try:
            a, b = (int(x) for x in d.get("TIMEBASE", "1/1000").split("/"))
            start, end = int(d["START"]) * a / b, int(d["END"]) * a / b
        except (KeyError, ValueError, ZeroDivisionError):
            continue
        title = re.sub(r"\\(.)", r"\1", d.get("title", "")).strip()[:200]
        out.append({"start": round(start, 2), "end": round(end, 2), "title": title or f"Chapter {len(out) + 1}"})
    return out if len(out) > 1 else []


def add_marks(db, track_id: str, marks: list[tuple[float, str]], most: int = 100) -> int:
    """A friend's flags next to yours: not where you have one already."""
    with db.conn() as c:
        have = [r["position"] for r in c.execute("SELECT position FROM bookmarks WHERE track_id = ?", (track_id,))]
        new = []
        for at, note in marks:
            if len(have) < most and all(abs(at - x) > 2 for x in have):
                have.append(at)
                new.append((uuid.uuid4().hex[:12], track_id, at, note, time.time()))
        c.executemany("INSERT INTO bookmarks (id, track_id, position, note, at) VALUES (?, ?, ?, ?, ?)", new)
    return len(new)


class Books:
    def __init__(self, db):
        self.db = db  # () -> the profile's Database

    # ---- the shelf ----
    def _files(self) -> list[dict]:
        with self.db().conn() as c:
            return [dict(r) for r in c.execute(f"SELECT * FROM local_tracks WHERE {IS_BOOK}")]

    def _groups(self) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for r in self._files():
            single = r["path"].lower().endswith(".m4b") and not r["album"]
            key = r["path"] if single else f"{folder_of(r['path'])}\n{(r['album'] or '').lower()}"
            out.setdefault(hashlib.sha1(key.encode()).hexdigest()[:12], []).append(r)
        for rows in out.values():
            rows.sort(key=lambda r: _natural(os.path.basename(r["path"].replace("\\", "/"))))
        return out

    def _spots(self) -> dict[str, dict]:
        with self.db().conn() as c:
            return {r["book"]: dict(r) for r in c.execute("SELECT * FROM book_spots")}

    @staticmethod
    def _track(r: dict, title: str = "") -> Track:
        return Track(id=r["id"], source="local", title=title or r["title"], artists=json.loads(r["artists"]), album=r["album"], duration=r["duration"],
                     cover=f"/api/cover/{r['id']}" if r["has_cover"] else None, spoken=True)

    def _about(self, bid: str, rows: list[dict], spot: dict | None) -> dict:
        total = sum(r["duration"] or 0 for r in rows)
        i = next((i for i, r in enumerate(rows) if spot and r["id"] == spot["track_id"]), None)
        past = sum(r["duration"] or 0 for r in rows[:i]) + spot["position"] if i is not None else 0
        done = bool(spot and spot["done"])
        cover = next((r["id"] for r in rows if r["has_cover"]), None)
        name = rows[0]["album"] or (rows[0]["title"] if len(rows) == 1 else folder_of(rows[0]["path"]).rpartition("/")[2]) or "Untitled book"
        return {"id": bid, "title": name, "authors": json.loads(rows[0]["artists"]), "cover": f"/api/cover/{cover}" if cover else None, "duration": total, "files": len(rows),
                "heard": total if done else past, "done": done, "at": spot["at"] if spot else None,
                "on": {"i": i, "position": spot["position"]} if i is not None and not done else None}

    def all(self) -> list[dict]:
        spots = self._spots()
        out = [self._about(k, rows, spots.get(k)) for k, rows in self._groups().items()]
        return sorted(out, key=lambda b: (-(b["at"] or 0), b["title"].lower()))

    def count(self) -> int:
        with self.db().conn() as c:
            return c.execute(f"SELECT 1 FROM local_tracks WHERE {IS_BOOK} LIMIT 1").fetchone() is not None and len(self._groups())

    def book(self, bid: str) -> dict | None:
        rows = self._groups().get(bid)
        if not rows:
            return None
        parts = []  # what's on the page: one row a chapter, or a file when it has none
        for i, r in enumerate(rows):
            chapters = self.chapters(r["id"]) if len(rows) == 1 else []
            parts += [{"i": i, "start": c["start"], "duration": c["end"] - c["start"], "title": c["title"]} for c in chapters] or [{"i": i, "start": 0, "duration": r["duration"], "title": r["title"]}]
        return {**self._about(bid, rows, self._spots().get(bid)), "tracks": [self._track(r).model_dump() for r in rows], "parts": parts,
                "marks": [{**m, "i": next(i for i, r in enumerate(rows) if r["id"] == m["track_id"])} for m in self.marks([r["id"] for r in rows])]}

    def of(self, track_id: str) -> str | None:
        return next((k for k, rows in self._groups().items() if any(r["id"] == track_id for r in rows)), None)

    def set_folder(self, track_id: str, yes: bool) -> None:
        """This song's folder is (or isn't) an audiobook."""
        path = self.db().local_path(track_id)
        if not path:
            raise KeyError("That file isn't in your library")
        with self.db().conn() as c:
            c.execute("INSERT OR REPLACE INTO book_folders (folder, yes) VALUES (?, ?)", (folder_of(path), int(yes)))

    # ---- where you are ----
    def reached(self, track: Track, position: float | None, finished: bool) -> None:
        """Called while a book plays, and when a file of it ends."""
        if track.source != "local":
            return
        for bid, rows in self._groups().items():
            i = next((i for i, r in enumerate(rows) if r["id"] == track.id), None)
            if i is None:
                continue
            last = finished and i == len(rows) - 1
            if finished and not last:
                i, position = i + 1, 0
            with self.db().conn() as c:
                c.execute("INSERT OR REPLACE INTO book_spots (book, track_id, position, at, done) VALUES (?, ?, ?, ?, ?)", (bid, rows[i]["id"], position or 0, time.time(), int(last)))
            return

    def start_over(self, bid: str) -> None:
        with self.db().conn() as c:
            c.execute("DELETE FROM book_spots WHERE book = ?", (bid,))
            c.executemany("DELETE FROM resume_points WHERE track_id = ?", [(r["id"],) for r in self._groups().get(bid, [])])

    # ---- chapters ----
    def chapters(self, track_id: str) -> list[dict]:
        from .sources.tools import ffmpeg_path
        path = self.db().local_path(track_id)
        try:
            mtime = os.path.getmtime(path) if path else 0
        except OSError:
            mtime = 0
        if not mtime or not (ff := ffmpeg_path()):
            return []
        with self.db().conn() as c:
            r = c.execute("SELECT data FROM chapters WHERE track_id = ? AND mtime = ?", (track_id, mtime)).fetchone()
        if r:
            return json.loads(r["data"])
        try:
            p = subprocess.run([ff, "-nostdin", "-v", "error", "-i", path, "-f", "ffmetadata", "-"], capture_output=True, timeout=60,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            found = read_chapters(p.stdout.decode("utf-8", "replace")) if p.returncode == 0 else []
        except (OSError, subprocess.TimeoutExpired):
            return []
        with self.db().conn() as c:
            c.execute("INSERT OR REPLACE INTO chapters (track_id, mtime, data) VALUES (?, ?, ?)", (track_id, mtime, json.dumps(found)))
        return found

    # ---- bookmarks ----
    def marks(self, track_ids: list[str]) -> list[dict]:
        out = []
        with self.db().conn() as c:
            for tid in track_ids:
                out += [dict(r) for r in c.execute("SELECT * FROM bookmarks WHERE track_id = ? ORDER BY position", (tid,))]
        return out

    def mark(self, track_id: str, position: float, note: str = "") -> dict:
        m = {"id": uuid.uuid4().hex[:12], "track_id": track_id, "position": round(position, 1), "note": note.strip()[:200], "at": time.time()}
        with self.db().conn() as c:
            c.execute("INSERT INTO bookmarks (id, track_id, position, note, at) VALUES (:id, :track_id, :position, :note, :at)", m)
        return m

    def unmark(self, mid: str) -> None:
        with self.db().conn() as c:
            c.execute("DELETE FROM bookmarks WHERE id = ?", (mid,))
