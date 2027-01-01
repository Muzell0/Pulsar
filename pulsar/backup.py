"""A dated copy of every profile's library, made each night and kept for two weeks (then one a month).

A backup is one .zip in data/backups: likes, playlists, plays, tags and everything else in the database.
Songs you downloaded aren't in it, only which ones they were. The profiles themselves (names, colors,
limits) are in it too, so a fresh PC gets everyone back. Putting one back first makes a copy of how
things are now, so that can be undone too.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import errno
import json
import logging
import re
import sqlite3
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from . import pc
from .db import Database

log = logging.getLogger("pulsar.backup")

DAILY, MONTHLY = 14, 6
NAME = re.compile(r"^(\d{4}-\d\d-\d\d)( before restoring \d{6}| by hand \d{6})?\.zip$")
PROFILE = re.compile(r"^(me|[0-9a-f]{12})\.db$")
HOUR = 3          # from 3 in the morning, or as soon as Pulsar is open that day


class Damaged(ValueError):
    pass


def _whole(path: str) -> bool:
    c = sqlite3.connect(path)
    try:
        return c.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    except sqlite3.DatabaseError:
        return False
    finally:
        c.close()


def _table(c: sqlite3.Connection, name: str) -> bool:
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone())


def _keep_for_sync(then: sqlite3.Connection, now: sqlite3.Connection) -> None:
    """Your other PC still knows what was deleted or changed since the backup. What comes back counts as
    new, so syncing brings it back there instead of taking it away here again."""
    at = time.time()
    liked = {r[0] for r in now.execute("SELECT id FROM likes")}
    back = [r[0] for r in then.execute("SELECT id FROM likes") if r[0] not in liked]
    for kind, table, when in (("playlist", "playlists", "updated_at"), ("folder", "folders", "COALESCE(updated_at, created_at)")):
        here = dict(now.execute(f"SELECT id, {when} FROM {table}"))
        new = [r[0] for r in then.execute(f"SELECT id, {when}, origin FROM {table}") if r[0] not in here or (here[r[0]] != r[1] and r[2] != "spotify-sync")]
        then.executemany(f"UPDATE {table} SET updated_at = ? WHERE id = ?", [(at, i) for i in new])
        then.executemany("DELETE FROM sync_gone WHERE kind = ? AND id = ?", [(kind, i) for i in new])
    has = {("like", r[0]) for r in then.execute("SELECT id FROM likes")} | {("playlist", r[0]) for r in then.execute("SELECT id FROM playlists")} | {("folder", r[0]) for r in then.execute("SELECT id FROM folders")}
    then.executemany("INSERT OR REPLACE INTO sync_gone (kind, id, at, sealed) VALUES (?, ?, ?, ?)", [r for r in now.execute("SELECT kind, id, at, sealed FROM sync_gone") if (r[0], r[1]) not in has])
    then.executemany("INSERT OR REPLACE INTO sync_back (kind, id, at) VALUES (?, ?, ?)", [*now.execute("SELECT kind, id, at FROM sync_back"), *(("like", i, at) for i in back)])
    then.executemany("DELETE FROM sync_gone WHERE kind = 'like' AND id = ?", [(i,) for i in back])


def _this_pc(then: sqlite3.Connection, now: sqlite3.Connection) -> None:
    """Which songs are on this PC is about now, not about then. Files of yours that aren't where the backup
    knows them are looked for the next time your music folders are read (relink.py)."""
    if _table(now, "local_tracks"):
        then.execute("INSERT OR REPLACE INTO old_files SELECT id, path, title, artists, album, duration FROM local_tracks")
        then.execute("DELETE FROM local_tracks")
        cols = ", ".join(sorted({r[1] for r in then.execute("PRAGMA table_info(local_tracks)")} & {r[1] for r in now.execute("PRAGMA table_info(local_tracks)")}))
        then.executemany(f"INSERT INTO local_tracks ({cols}) VALUES ({', '.join('?' * (cols.count(',') + 1))})", now.execute(f"SELECT {cols} FROM local_tracks").fetchall())
        then.execute("DELETE FROM old_files WHERE id IN (SELECT id FROM local_tracks)")
    if _table(then, "downloads") and _table(now, "downloads"):
        cols = sorted({r[1] for r in then.execute("PRAGMA table_info(downloads)")} & {r[1] for r in now.execute("PRAGMA table_info(downloads)")})
        rows = now.execute(f"SELECT {', '.join(cols)} FROM downloads").fetchall()
        then.execute("DELETE FROM downloads")
        then.executemany(f"INSERT INTO downloads ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", rows)


class Backups:
    def __init__(self, data_dir: Path, databases, profiles=None, adopt=None):
        """databases: () -> {profile id: Database}. profiles: () -> what profiles.json holds.
        adopt: (profiles.json of the backup, profile ids in it) -> names of the profiles it made again"""
        self.folder = Path(data_dir) / "backups"
        self.covers = Path(data_dir) / "covers"
        self.databases = databases
        self.profiles, self.adopt = profiles or (lambda: {}), adopt or (lambda profiles, ids: [])
        self._lock = threading.Lock()
        self._unwritten = None  # an error that couldn't even be written down
        self.on_made = None  # (path, day): copy it somewhere else (safe.py)
        self.catch_up = None  # (): a copy that couldn't be made then, tried again
        self.on_trouble = lambda: None  # it stopped or started working

    def all(self) -> list[dict]:
        out = []
        for p in self.folder.glob("*.zip") if self.folder.is_dir() else []:
            if m := NAME.match(p.name):
                out.append({"name": p.name, "day": m[1], "size": p.stat().st_size, "at": p.stat().st_mtime,
                            "kind": "restore" if "before" in p.name else "hand" if "hand" in p.name else "night"})
        return sorted(out, key=lambda b: b["at"], reverse=True)

    @property
    def error(self) -> dict | None:
        """{"at", "text"} when the last try didn't work."""
        return self._unwritten or pc.load(self.folder.parent).get("backup_error")

    def _say(self, e: Exception | None) -> None:
        was = self.error
        if e is None and not was:
            return
        text = e and ("The disk is full. Free up some space and Pulsar tries again." if getattr(e, "errno", None) == errno.ENOSPC or "disk is full" in str(e) else
                      "Another program is using the backup folder, or Pulsar isn't allowed to write there." if isinstance(e, PermissionError) else f"It stopped with: {str(e)[:200]}")
        now = {"at": time.time(), "text": text} if e else None
        self._unwritten = None
        try:
            pc.save(self.folder.parent, {"backup_error": now})
        except OSError:
            self._unwritten = now
        if bool(was) != bool(e):
            self.on_trouble()

    def try_make(self, why: str = "") -> dict | None:
        """A backup, or what went wrong written down for Settings and the light at the top."""
        try:
            return self.make(why)
        except (OSError, sqlite3.Error) as e:
            log.warning("The backup didn't work: %s", e)
            self._say(e)
            return None

    def make(self, why: str = "", now: dt.datetime | None = None) -> dict:
        now = now or dt.datetime.now()
        name = f"{now:%Y-%m-%d}{f' {why} {now:%H%M%S}' if why else ''}.zip"
        with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.folder / "making.tmp"
            with tempfile.TemporaryDirectory(dir=self.folder) as work, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                for pid, db in self.databases().items():
                    copy = Path(work) / f"{pid}.db"
                    src, dst = sqlite3.connect(db.path), sqlite3.connect(copy)
                    try:
                        src.backup(dst)  # a whole copy, even while something is being saved
                    finally:
                        src.close()
                        dst.close()
                    z.write(copy, f"{pid}.db")
                z.writestr("profiles.json", json.dumps(self.profiles()))
            tmp.replace(self.folder / name)
            self._tidy()
        self._say(None)
        if self.on_made and "before" not in why:
            self.on_made(self.folder / name, f"{now:%Y-%m-%d}")
        return next(b for b in self.all() if b["name"] == name)

    def _tidy(self) -> None:
        """Two weeks of nights, then the first of each month. Ones made by hand stay for a month's worth."""
        months: set[str] = set()
        nights = [b for b in self.all() if b["kind"] == "night"]
        for b in nights[DAILY:][::-1]:  # oldest first, so each month keeps its first
            if b["day"][:7] not in months and len({x["day"][:7] for x in nights if x["day"][:7] >= b["day"][:7]}) <= MONTHLY:
                months.add(b["day"][:7])
                continue
            (self.folder / b["name"]).unlink(missing_ok=True)
        for b in [b for b in self.all() if b["kind"] != "night"][10:]:
            (self.folder / b["name"]).unlink(missing_ok=True)

    def path(self, name: str) -> Path | None:
        p = self.folder / name
        return p if NAME.match(name) and p.is_file() else None

    def restore(self, name: str) -> dict:
        """Puts the library back to how it was. Returns the copy of how it was just before, and in
        "profiles" the names of the ones that weren't here anymore."""
        path = self.path(name)
        if not path:
            raise FileNotFoundError(name)
        with tempfile.TemporaryDirectory(dir=self.folder) as work:
            with zipfile.ZipFile(path) as z:
                found = {m[1]: z.extract(n, work) for n in z.namelist() if (m := PROFILE.match(n))}
                try:
                    people = json.loads(z.read("profiles.json"))
                except (KeyError, ValueError):  # from before backups had it
                    people = {}
                pictures = {n.rsplit("/")[-1]: z.read(n) for n in z.namelist() if re.fullmatch(r"covers/[0-9a-f]{16}\.(jpg|png|webp|gif)", n)}
            if not found:
                raise Damaged("That backup has no library in it.")
            if not all(map(_whole, found.values())):  # all of them open and whole before anything is touched
                raise Damaged("That backup is damaged. Pick another one.")
            before = self.make("before restoring")
            before["profiles"] = self.adopt(people if isinstance(people, dict) else {}, list(found))
            dbs = self.databases()
            for pid, f in found.items():
                Database(Path(f))  # an older backup gets what this version added first
                then, now = sqlite3.connect(f), sqlite3.connect(dbs[pid].path, timeout=30)
                try:
                    _this_pc(then, now)
                    _keep_for_sync(then, now)
                    then.commit()
                    then.backup(now)
                finally:
                    then.close()
                    now.close()
                dbs[pid].refresh()
            for n, data in pictures.items():
                if not (self.covers / n).exists():
                    self.covers.mkdir(exist_ok=True)
                    (self.covers / n).write_bytes(data)
        log.info("Put back the library from %s", name)
        return before

    def restore_bytes(self, data: bytes) -> dict:
        """A backup that came from somewhere else."""
        self.folder.mkdir(parents=True, exist_ok=True)
        name = f"{dt.datetime.now():%Y-%m-%d} by hand {dt.datetime.now():%H%M%S}.zip"
        (self.folder / name).write_bytes(data)
        try:
            return self.restore(name)
        except (ValueError, zipfile.BadZipFile) as e:
            (self.folder / name).unlink(missing_ok=True)
            raise ValueError(str(e) if isinstance(e, Damaged) else "That file doesn't have a library in it")

    async def background(self) -> None:
        while True:
            try:
                now = dt.datetime.now()
                if now.hour >= HOUR and not (self.folder / f"{now:%Y-%m-%d}.zip").exists():
                    await asyncio.to_thread(self.try_make)
                if self.catch_up:
                    await asyncio.to_thread(self.catch_up)
            except Exception as e:
                log.warning("Backups: %s", e)
            await asyncio.sleep(1800)
