"""Music you buy and download (Bandcamp and other stores) lands in your library by itself.

Stores give an album as a .zip and a song as a bare file. With the switch on, Pulsar looks at new files in
your Downloads folder, and copies the music into its own folder: full quality, sorted by artist and album.
What you downloaded stays where it is. A .zip dropped on Pulsar goes the same way.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import shutil
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import Callable

from . import pc
from .sources import local

log = logging.getLogger("pulsar.incoming")

EVERY = 20
MOST_FILES, MOST_BYTES = 400, 8 * 1024 ** 3
PICTURES = {"cover.jpg", "cover.png", "folder.jpg", "folder.png"}


class NoMusic(Exception):
    pass


def safe(name: str, most: int = 100) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name or "")
    s = re.sub(r"\s+", " ", s).strip(" .")[:most].rstrip(" .")
    return f"{s}_" if re.fullmatch(r"(?i)con|prn|aux|nul|(com|lpt)\d", s) else s


def downloads_folder() -> Path:
    try:
        import winreg  # moved Downloads folders are written down here
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            import os
            return Path(os.path.expandvars(winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0]))
    except (ImportError, OSError):
        return Path.home() / "Downloads"


def _place(root: Path, row: dict, name: str) -> Path:
    return root / (safe((row["artists"] or ["Unknown artist"])[0]) or "Unknown artist") / (safe(row["album"] or "") or "Songs") / name


def _keep(src: Path, root: Path, name: str) -> Path | None:
    """Move a copied file to where it belongs. None when it isn't music."""
    try:
        row = local.read_tags(src, src.stat().st_mtime)
    except Exception:
        return None
    if not row["duration"]:
        return None
    to = _place(root, row, name)
    to.parent.mkdir(parents=True, exist_ok=True)
    if to.exists() and to.stat().st_size != src.stat().st_size:
        to = to.with_stem(f"{to.stem} {hashlib.sha1(src.read_bytes()).hexdigest()[:6]}")
    shutil.move(src, to)
    return to


def music_in(z: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    return [i for i in z.infolist() if not i.is_dir() and PurePosixPath(i.filename).suffix.lower() in local.AUDIO_EXTS and not PurePosixPath(i.filename).name.startswith("._")]


def unpack(path: Path, root: Path) -> list[Path]:
    """The songs in a .zip, each put where it belongs. Names inside are never used as folders."""
    work = root / f".{hashlib.sha1(str(path).encode()).hexdigest()[:12]}"
    out: list[Path] = []
    try:
        with zipfile.ZipFile(path) as z:
            found = music_in(z)
            if not found:
                raise NoMusic("There's no music in that zip")
            if len(found) > MOST_FILES or sum(i.file_size for i in found) > MOST_BYTES:
                raise NoMusic("That zip is too big")
            work.mkdir(parents=True, exist_ok=True)
            for n, info in enumerate(found):
                name = safe(PurePosixPath(info.filename.replace("\\", "/")).name, 150) or f"{n}.mp3"
                tmp, left = work / f"{n}{Path(name).suffix}", info.file_size
                with z.open(info) as a, open(tmp, "wb") as b:
                    while chunk := a.read(1024 * 1024):
                        left -= len(chunk)
                        if left < 0:
                            raise NoMusic("That zip is damaged")
                        b.write(chunk)
                if kept := _keep(tmp, root, name):
                    out.append(kept)
            for info in z.infolist():
                pic = PurePosixPath(info.filename.replace("\\", "/")).name.lower()
                if pic in PICTURES and info.file_size < 30 * 1024 * 1024:
                    for folder in {p.parent for p in out}:
                        if folder.name != "Songs" and not (folder / pic).exists():
                            (folder / pic).write_bytes(z.read(info))
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError) as e:
        raise NoMusic("That zip can't be opened") from e
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not out:
        raise NoMusic("Nothing in that zip could be read as music")
    return out


class Incoming:
    def __init__(self, data_dir: Path, db: Callable, on_new: Callable[[list, str], None], folder: Callable[[], Path] = downloads_folder):
        self.data_dir, self.db, self.on_new, self.folder = Path(data_dir), db, on_new, folder
        self.root = self.data_dir / "dropped"
        self._sizes: dict[str, tuple[int, float]] = {}

    def settings(self) -> dict:
        s = pc.load(self.data_dir).get("incoming") or {}
        return {"on": bool(s.get("on")), "folder": str(self.folder())}

    def turn(self, on: bool) -> dict:
        s = pc.load(self.data_dir).get("incoming") or {}
        pc.save(self.data_dir, {"incoming": {**s, "on": on, "since": time.time() if on else s.get("since", 0)}})
        return self.settings()

    def add(self, paths: list[Path]) -> list:
        """Put files in the library. Returns the songs."""
        rows = [local.read_tags(p, p.stat().st_mtime) for p in paths]
        self.db().upsert_local(rows)
        return [self.db().local_track(r["id"]) for r in rows]

    def zip(self, path: Path) -> list:
        return self.add(unpack(path, self.root))

    def look(self) -> None:
        """New music in Downloads since the switch went on. A file still being written waits a round."""
        s = pc.load(self.data_dir).get("incoming") or {}
        if not s.get("on"):
            return
        seen, folder = set(s.get("seen") or []), self.folder()
        try:
            files = [p for p in folder.iterdir() if p.suffix.lower() in (".zip", *local.AUDIO_EXTS) and p.is_file()]
        except OSError:
            return
        sizes, new = {}, []
        for p in files:
            try:
                st = p.stat()
            except OSError:
                continue
            key = f"{p.name}|{st.st_size}"
            if max(st.st_mtime, st.st_ctime) < s.get("since", 0) or key in seen or not st.st_size:
                continue
            sizes[str(p)] = (st.st_size, st.st_mtime)
            if self._sizes.get(str(p)) == sizes[str(p)]:
                new.append((p, key))
        self._sizes = sizes
        for p, key in new:
            tracks = []
            try:
                if p.suffix.lower() == ".zip":
                    tracks = self.zip(p)
                else:
                    self.root.mkdir(parents=True, exist_ok=True)
                    tmp = self.root / f".{hashlib.sha1(key.encode()).hexdigest()[:12]}{p.suffix.lower()}"
                    shutil.copyfile(p, tmp)
                    kept = _keep(tmp, self.root, safe(p.name, 150))
                    tmp.unlink(missing_ok=True)
                    tracks = self.add([kept]) if kept else []
            except NoMusic:
                pass  # just some other zip
            except OSError as e:
                log.info("Couldn't read %s: %s", p.name, e)
                continue  # try again next time
            seen.add(key)
            pc.save(self.data_dir, {"incoming": {**(pc.load(self.data_dir).get("incoming") or {}), "seen": sorted(seen)[-2000:]}})
            if tracks:
                self.on_new(tracks, p.name)

    async def background(self) -> None:
        while True:
            await asyncio.sleep(EVERY)
            try:
                await asyncio.to_thread(self.look)
            except Exception:
                log.exception("Looking in Downloads failed")
