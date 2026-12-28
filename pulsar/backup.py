"""A dated copy of every profile's library, made each night and kept for two weeks (then one a month).

A backup is one .zip in data/backups: likes, playlists, plays, tags and everything else in the database.
Songs you downloaded aren't in it, only which ones they were. Putting one back first makes a copy of how
things are now, so that can be undone too.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
import sqlite3
import tempfile
import threading
import zipfile
from pathlib import Path

log = logging.getLogger("pulsar.backup")

DAILY, MONTHLY = 14, 6
NAME = re.compile(r"^(\d{4}-\d\d-\d\d)( before restoring \d{6}| by hand \d{6})?\.zip$")
HOUR = 3          # from 3 in the morning, or as soon as Pulsar is open that day


class Backups:
    def __init__(self, data_dir: Path, databases):
        """databases: () -> {profile id: Database}"""
        self.folder = Path(data_dir) / "backups"
        self.databases = databases
        self._lock = threading.Lock()
        self.on_made = None  # (path, day): copy it somewhere else (safe.py)

    def all(self) -> list[dict]:
        out = []
        for p in self.folder.glob("*.zip") if self.folder.is_dir() else []:
            if m := NAME.match(p.name):
                out.append({"name": p.name, "day": m[1], "size": p.stat().st_size, "at": p.stat().st_mtime,
                            "kind": "restore" if "before" in p.name else "hand" if "hand" in p.name else "night"})
        return sorted(out, key=lambda b: b["at"], reverse=True)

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
            tmp.replace(self.folder / name)
            self._tidy()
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
        """Puts the library back to how it was. Returns the copy of how it was just before."""
        path = self.path(name)
        if not path:
            raise FileNotFoundError(name)
        dbs = self.databases()
        with tempfile.TemporaryDirectory(dir=self.folder) as work:
            with zipfile.ZipFile(path) as z:
                found = {pid: z.extract(f"{pid}.db", work) for pid in dbs if f"{pid}.db" in z.namelist()}
            for f in found.values():  # all of them open and whole before anything is touched
                c = sqlite3.connect(f)
                try:
                    if c.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                        raise ValueError("That backup is damaged. Pick another one.")
                except sqlite3.DatabaseError:
                    raise ValueError("That backup is damaged. Pick another one.")
                finally:
                    c.close()
            if not found:
                raise ValueError("That backup has no library in it.")
            before = self.make("before restoring")
            for pid, f in found.items():
                src, dst = sqlite3.connect(f), sqlite3.connect(dbs[pid].path, timeout=30)
                try:
                    # Which songs are on this PC is about now, not about then.
                    has = lambda c: c.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'downloads'").fetchone()  # noqa: E731
                    if has(src) and has(dst):
                        cols = ", ".join(sorted({r[1] for r in src.execute("PRAGMA table_info(downloads)")} & {r[1] for r in dst.execute("PRAGMA table_info(downloads)")}))
                        now = dst.execute(f"SELECT {cols} FROM downloads").fetchall()
                        src.execute("DELETE FROM downloads")
                        src.executemany(f"INSERT INTO downloads ({cols}) VALUES ({', '.join('?' * len(cols.split(', ')))})", now)
                        src.commit()
                    src.backup(dst)
                finally:
                    src.close()
                    dst.close()
                dbs[pid].refresh()
        log.info("Put back the library from %s", name)
        return before

    def restore_bytes(self, data: bytes) -> dict:
        """A backup that came from somewhere else."""
        self.folder.mkdir(parents=True, exist_ok=True)
        name = f"{dt.datetime.now():%Y-%m-%d} by hand {dt.datetime.now():%H%M%S}.zip"
        (self.folder / name).write_bytes(data)
        try:
            return self.restore(name)
        except (ValueError, zipfile.BadZipFile):
            (self.folder / name).unlink(missing_ok=True)
            raise ValueError("That file doesn't have a library in it")

    async def background(self) -> None:
        while True:
            try:
                now = dt.datetime.now()
                if now.hour >= HOUR and not (self.folder / f"{now:%Y-%m-%d}.zip").exists():
                    await asyncio.to_thread(self.make)
            except Exception as e:
                log.warning("Tonight's backup didn't work: %s", e)
            await asyncio.sleep(1800)
