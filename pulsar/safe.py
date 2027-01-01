"""Keeping your Pulsar safe: backups copied somewhere else (locked with a password), everything in one
file to move to a new PC, and what takes up space.

A locked file is: PULSAR1, 16 bytes of salt, 12 of nonce, then AES-256-GCM. The key comes from your
password with scrypt. For the nightly copy only that key is kept on this PC, never the password.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import platform
import re
import secrets
import shutil
import sqlite3
import string
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from . import __version__, keep, pc
from .config import Settings, load_settings, save_settings, settings_text
from .sync import instance_id
from .updater import newer

log = logging.getLogger("pulsar.safe")

MAGIC = b"PULSAR1"
KEEP_COPIES = 14
COPY = re.compile(r"^Pulsar backup \d{4}-\d\d-\d\d(?: .{1,24} ([0-9a-f]{4}))?\.pulsar$")  # without a PC's name: from before 0.21
MOST_COVERS = 100_000_000  # bytes of covers you picked that go along with a copy
ARRIVING = "arriving"
# What moves to a new PC besides the libraries. Caches, downloads and this PC's own things stay, and so does
# your Claude key: where you type it, Pulsar says it never leaves this PC.
FILES = ("themes.json", "themes-gone.json", "claude.json", "mixes.json", "plugins.json", "profiles.json", "push.json", "alarm.json", "player.json", "pc.json",
         "friends.json", "platforms.json", "concerts.json", "spotify_token.json", "tidal_token.json", "sync.json", "youtube-cookies.txt", "queue.json", "queue_at.json")
FOLDERS = ("covers", "gigs", "plugins")
NOT_HERE = ("music_dirs", "data_dir", "port")  # settings that are about the old PC
MAX_MOVE = 4_000_000_000
MOST_ADDED = 1_500_000_000  # bytes of songs you added that fit in the file: it's locked in one piece


class SafeError(ValueError):
    pass


# ---- locking ----
def key_of(password: str, salt: bytes) -> bytes:
    if len(password) < 6:
        raise SafeError("Use a password of at least 6 characters")
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password.encode())


def lock(data: bytes, key: bytes, salt: bytes) -> bytes:
    nonce = secrets.token_bytes(12)
    return MAGIC + salt + nonce + AESGCM(key).encrypt(nonce, data, MAGIC)


def unlock(blob: bytes, password: str) -> bytes:
    if blob[:7] != MAGIC:
        raise SafeError("That isn't a file Pulsar made")
    try:
        return AESGCM(key_of(password, blob[7:23])).decrypt(blob[23:35], blob[35:], MAGIC)
    except InvalidTag:
        raise SafeError("That password doesn't open this file")


# ---- copies somewhere else ----
def places() -> list[dict]:
    """Folders on this PC that end up somewhere else: cloud drives, and USB sticks."""
    home, out = Path.home(), []
    for name, paths in (("OneDrive", [os.environ.get("OneDrive"), home / "OneDrive"]), ("Google Drive", [home / "Google Drive", home / "My Drive", "G:/My Drive"]),
                        ("Dropbox", [home / "Dropbox"]), ("iCloud Drive", [home / "iCloudDrive", home / "Library/Mobile Documents/com~apple~CloudDocs"])):
        if found := next((Path(p) for p in paths if p and Path(p).is_dir()), None):
            out.append({"name": name, "path": str(found / "Pulsar")})
    if sys.platform == "win32":
        import ctypes
        for letter in string.ascii_uppercase[3:]:
            if ctypes.windll.kernel32.GetDriveTypeW(f"{letter}:\\") == 2 and Path(f"{letter}:\\").exists():  # 2: removable
                out.append({"name": f"USB stick ({letter}:)", "path": f"{letter}:\\Pulsar"})
    elif (media := Path("/media") / home.name).is_dir():
        out += [{"name": f"USB stick ({d.name})", "path": str(d / "Pulsar")} for d in media.iterdir() if d.is_dir()]
    return out


class Copies:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)

    @property
    def set(self) -> dict:
        return pc.load(self.data_dir).get("copies") or {}

    def status(self) -> dict:
        s = self.set
        return {"on": bool(s.get("folder")), "folder": s.get("folder"), "last": s.get("last"), "error": s.get("error"), "places": places()}

    def turn_on(self, folder: str, password: str) -> None:
        f = Path(folder.strip().strip('"')).expanduser()
        if not f.is_absolute():
            raise SafeError("Type the whole path of the folder")
        if not (f.exists() or f.parent.exists()):
            raise SafeError("That folder doesn't exist")
        salt = secrets.token_bytes(16)
        key = key_of(password, salt)
        try:
            f.mkdir(exist_ok=True)
            (f / ".pulsar-test").write_bytes(b"1")
            (f / ".pulsar-test").unlink()
        except OSError:
            raise SafeError("Pulsar can't write in that folder")
        pc.save(self.data_dir, {"copies": {"folder": str(f), "salt": base64.b64encode(salt).decode(), "key": base64.b64encode(key).decode()}})

    def turn_off(self) -> None:
        pc.save(self.data_dir, {"copies": {}})

    def send(self, backup: Path, day: str) -> None:
        """Locks a backup and puts it in the other folder. Trouble there never stops the backup itself."""
        s = self.set
        if not s.get("folder"):
            return
        me = instance_id(self.data_dir)[:4]  # two PCs may share the folder: each has its own files
        name = re.sub(r"[^\w-]+", "-", platform.node())[:24].strip("-") or "PC"
        try:
            f = Path(s["folder"])
            f.mkdir(exist_ok=True)
            tmp = f / f".pulsar-making-{me}"
            tmp.write_bytes(lock(self._with_covers(backup), base64.b64decode(s["key"]), base64.b64decode(s["salt"])))
            tmp.replace(f / f"Pulsar backup {day} {name} {me}.pulsar")
            for old in sorted((p for p in f.iterdir() if (m := COPY.match(p.name)) and m[1] == me), key=lambda p: p.name[:24])[:-KEEP_COPIES]:
                old.unlink()
            pc.save(self.data_dir, {"copies": {**s, "last": time.time(), "error": None}})
        except OSError as e:
            log.warning("Couldn't copy the backup to the other folder: %s", e)
            pc.save(self.data_dir, {"copies": {**s, "error": "Pulsar couldn't reach that folder last time. Is the drive plugged in?"}})


    def _with_covers(self, backup: Path) -> bytes:
        """The backup and the covers you picked: on another PC those wouldn't be there."""
        with tempfile.TemporaryDirectory() as work:
            all_ = Path(shutil.copy(backup, work))
            room = MOST_COVERS
            covers = sorted((self.data_dir / "covers").glob("*.*"), key=lambda p: -p.stat().st_mtime) if (self.data_dir / "covers").is_dir() else []
            with zipfile.ZipFile(all_, "a") as z:
                for p in covers:
                    room -= p.stat().st_size
                    if room < 0:
                        break
                    z.write(p, f"covers/{p.name}")
            return all_.read_bytes()

    def catch_up(self, backups: list[dict], folder: Path) -> None:
        """The drive wasn't there when the newest backup was made: now it may be."""
        s = self.set
        newest = next((b for b in backups if b["kind"] != "restore"), None)
        if s.get("folder") and newest and newest["at"] > (s.get("last") or 0):
            self.send(folder / newest["name"], newest["day"])


# ---- moving to a new PC ----
def pack(data_dir: Path, databases: dict, config: Path | None, looks: dict, password: str, added: bool = False) -> bytes:
    """Everything that makes this Pulsar yours, as one locked file. Songs aren't in it: which ones you had is.
    added: songs you dropped into Pulsar and albums you bought go along."""
    if added and size_of(Path(data_dir) / "dropped") > MOST_ADDED:
        raise SafeError("The songs you added are too big for one file. Leave them out, and copy their folder yourself.")
    data_dir, salt = Path(data_dir), secrets.token_bytes(16)
    key = key_of(password, salt)
    with tempfile.TemporaryDirectory() as work:
        out = Path(work) / "all.zip"
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("about.json", json.dumps({"version": __version__, "at": time.time(), "looks": looks}))
            for pid, db in databases.items():
                copy = Path(work) / f"{pid}.db"
                src, dst = sqlite3.connect(db.path), sqlite3.connect(copy)
                try:
                    src.backup(dst)
                    if dst.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='downloads'").fetchone():
                        # Files that are on the old PC. Songs you picked to download come again, and your own
                        # files are found again wherever they are on the new one (relink.py).
                        dst.execute("INSERT OR IGNORE INTO offline_picks (id, track, added_at) SELECT id, track, used_at FROM downloads WHERE pinned = 1 AND by_list = 0 AND (id LIKE 'yt:%' OR id LIKE 'sc:%')")
                        dst.execute("INSERT OR REPLACE INTO old_files SELECT id, path, title, artists, album, duration FROM local_tracks")
                        dst.execute("DELETE FROM downloads")
                        dst.execute("DELETE FROM local_tracks")
                    dst.commit()
                finally:
                    src.close()
                    dst.close()
                z.write(copy, "data/" + db.path.relative_to(data_dir).as_posix())
            for base in [data_dir, *(d for d in (data_dir / "profiles").glob("*") if d.is_dir())]:
                for f in base.glob("*"):
                    if f.is_file() and f.name in FILES:
                        z.write(f, "data/" + f.relative_to(data_dir).as_posix())
            for name in (*FOLDERS, *(("dropped",) if added else ())):
                for f in (data_dir / name).rglob("*") if (data_dir / name).is_dir() else []:
                    if f.is_file() and (name == "dropped" or f.stat().st_size < 50_000_000):
                        z.write(f, "data/" + f.relative_to(data_dir).as_posix())
            if config and config.is_file():
                z.writestr("pulsar.toml", settings_text(load_settings(config), NOT_HERE))
        return lock(out.read_bytes(), key, salt)


def unpack(blob: bytes, password: str, data_dir: Path) -> dict:
    """Checks a file from the old PC and sets it ready. It moves in when Pulsar starts again (arrive)."""
    import io
    plain, to = unlock(blob, password), Path(data_dir) / ARRIVING
    shutil.rmtree(to, ignore_errors=True)
    try:
        with zipfile.ZipFile(io.BytesIO(plain)) as z:
            names = z.namelist()
            if "about.json" not in names or "data/pulsar.db" not in names:
                raise SafeError("There's no library in that file")
            if any(Path(n).is_absolute() or ".." in Path(n).parts or not (n in ("about.json", "pulsar.toml") or n.startswith("data/")) for n in names) or sum(i.file_size for i in z.infolist()) > MAX_MOVE:
                raise SafeError("That file isn't one Pulsar made")
            about = json.loads(z.read("about.json"))
            if newer(str(about.get("version") or "0"), __version__):
                raise SafeError(f"That file is from Pulsar {about['version']}, and this PC has {__version__}. Update Pulsar here first.")
            z.extractall(to)
        off = _plugins_off(to / "data" / "plugins.json")
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError):
        shutil.rmtree(to, ignore_errors=True)
        raise SafeError("That file is damaged")
    except SafeError:
        shutil.rmtree(to, ignore_errors=True)
        raise
    c = sqlite3.connect(to / "data" / "pulsar.db")
    try:
        ok = c.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        n = [c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("likes", "playlists")]
    except sqlite3.DatabaseError:
        ok = False
    finally:
        c.close()
    if not ok:
        shutil.rmtree(to, ignore_errors=True)
        raise SafeError("The library in that file is damaged")
    (to / "ready").write_text("1")
    return {"version": about.get("version"), "at": about.get("at"), "liked": n[0], "playlists": n[1], "plugins_off": off}


def _plugins_off(file: Path) -> int:
    """A plugin is a program: one that comes in with a file waits until you turn it on here yourself."""
    try:
        on = json.loads(file.read_text(encoding="utf-8"))["on"]
    except (OSError, ValueError, KeyError, TypeError):
        on = []
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({"on": []}), encoding="utf-8")
    return len(on) if isinstance(on, list) else 0


def arrive(data_dir: Path, config: Path | None) -> bool:
    """At the start, before anything is open: what came from the old PC takes its place. What was here goes to data/before-move."""
    data_dir = Path(data_dir)
    here = data_dir / ARRIVING
    if not (here / "ready").exists():
        return False
    was = data_dir / f"before-move-{time.strftime('%Y%m%d-%H%M%S')}"
    try:
        for f in [p for p in (here / "data").rglob("*") if p.is_file()]:
            to = data_dir / f.relative_to(here / "data")
            for old in (to, *((to.with_name(to.name + s) for s in ("-wal", "-shm")) if to.suffix == ".db" else ())):
                if old.exists():
                    keep = was / old.relative_to(data_dir)
                    keep.parent.mkdir(parents=True, exist_ok=True)
                    old.replace(keep)
            to.parent.mkdir(parents=True, exist_ok=True)
            f.replace(to)
        if config and (here / "pulsar.toml").is_file():
            new = load_settings(here / "pulsar.toml")
            if config.is_file():
                was.mkdir(parents=True, exist_ok=True)
                shutil.copy(config, was / "pulsar.toml")
            mine = load_settings(config) if config.is_file() else Settings()
            new.music_dirs, new.port, new.data_dir, new.path = mine.music_dirs, mine.port, data_dir, config
            save_settings(new)
        (data_dir / "looks.json").write_text(json.dumps(json.loads((here / "about.json").read_text(encoding="utf-8")).get("looks") or {}), encoding="utf-8")
        shutil.rmtree(here, ignore_errors=True)
        log.info("Moved in from the other PC. What was here before is in %s", was)
        return True
    except OSError as e:
        log.error("Moving in from the other PC stopped: %s", e)
        return False


# ---- what takes up space ----
def size_of(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    total = 0
    for root, _, files in os.walk(p):
        for f in files:
            try:
                total += os.stat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


# key: (name, what it is, files or folders, may it be cleaned)
SPACE = {
    "played": ("Songs you played", "Kept for a while so they start right away. Pulsar gets them again when it needs to.", (), True),
    "downloads": ("Downloads", "Songs and playlists you keep on this PC.", (), False),
    "library": ("Your library", "Likes, playlists, plays, lyrics, waveforms and everything Pulsar knows about your songs.", ("pulsar.db", "profiles"), False),
    "dropped": ("Files you added", "Songs you dropped into Pulsar and albums you bought.", ("dropped",), False),
    "models": ("The lyrics maker", "Writes lyrics by listening. It downloads again if you use it.", ("models",), True),
    "pictures": ("Pictures", "Covers you picked and your concert photos.", ("covers", "gigs"), True),
    "backups": ("Backups", "Two weeks of nights, then one a month.", ("backups",), True),
    "versions": ("Older versions of Pulsar", "So you can go back when an update breaks something.", ("versions/Pulsar-Setup-*",), True),
    "moved": ("From before you moved", "What was on this PC before the other one's library came in.", ("before-move-*",), True),
    "helpers": ("YouTube helpers", "What gets songs from YouTube.", ("helpers",), False),
    "window": ("The app's window", "What a browser keeps: pictures it has shown, and your look.", ("webview",), False),
    "traces": ("Logs", "What Pulsar writes down to find problems.", ("debug", "pulsar.log*"), True),
    "scraps": ("Leftovers", "Half-finished files and lists that can be fetched again.", ("tmp", "cache"), True),
}


KEEP_BACKUPS = 3


def unused_covers(data_dir: Path, databases) -> list[Path]:
    """Covers you picked once that nothing shows anymore: no song or playlist of any profile, nothing in the
    trash or a time capsule. One from today may still be on its way into a playlist."""
    have = [p for p in (data_dir / "covers").glob("*.*") if keep.COVER_NAME.fullmatch(p.name) and p.stat().st_mtime < time.time() - 86400]
    if not have:
        return []
    texts = [f.read_text(encoding="utf-8", errors="replace") for f in (*data_dir.glob("*.json"), *data_dir.glob("profiles/*/*.json"))]
    for db in databases:
        with db.conn() as c:
            for (table,) in c.execute("SELECT name FROM main.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
                for col in [r[1] for r in c.execute(f"PRAGMA main.table_info({table})") if r[2] == "TEXT"]:
                    texts += [r[0] for r in c.execute(f'SELECT "{col}" FROM main.{table} WHERE "{col}" LIKE \'%/playlist-cover/%\'')]
            texts += [json.dumps(keep.unpack(r[0])) for q in ("SELECT data FROM trash", "SELECT items FROM playlist_days") for r in c.execute(q)]
            r = c.execute("SELECT value FROM keep_kv WHERE key = 'capsules'").fetchone()
            texts += [json.dumps(keep.unpack(base64.b64decode(k["whole"]))) for k in (json.loads(r[0]) if r else {}).values() if k.get("whole")]
    used = {m[1] for t in texts for m in re.finditer(r"/playlist-cover/([0-9a-f]{16}\.\w+)", t)}
    for z in (data_dir / "backups").glob("*.zip"):  # a backup may still bring their playlist back
        try:
            with zipfile.ZipFile(z) as f:
                for name in f.namelist():
                    used |= {m[1].decode() for m in re.finditer(rb"/playlist-cover/([0-9a-f]{16}\.\w+)", f.read(name))}
        except (OSError, zipfile.BadZipFile):
            continue
    return [p for p in have if p.name not in used]


def space(data_dir: Path, db, databases=(), backups=()) -> list[dict]:
    data_dir, out = Path(data_dir), []
    temp, _ = db.evictable()
    for key, (name, what, parts, clean) in SPACE.items():
        n = temp if key == "played" else max(0, db.downloads_size()) if key == "downloads" else sum(size_of(p) for part in parts for p in data_dir.glob(part))
        ok = clean and n > 0
        if key == "pictures":
            ok = bool(unused_covers(data_dir, databases))
        elif key == "backups":
            ok = len(backups) > KEEP_BACKUPS
        out.append({"key": key, "name": name, "what": what, "size": n, "clean": ok})
    return sorted(out, key=lambda r: -r["size"])


def clean(data_dir: Path, key: str, state) -> None:
    if key not in SPACE or not SPACE[key][3]:
        raise SafeError("That can't be cleaned")
    if key == "played":
        now = {t.id for t in state.player.queue[max(state.player.index, 0):state.player.index + 3]}
        for tid, *_ in state.db.evictable()[1]:
            if tid not in now:
                state.downloads.remove(tid)
        return
    if key == "versions":
        return state.updater.forget_setups()
    if key == "backups":
        for b in state.backups.all()[KEEP_BACKUPS:]:
            (state.backups.folder / b["name"]).unlink(missing_ok=True)
        return
    if key == "pictures":
        for p in unused_covers(Path(data_dir), [p.db for p in state.people.all.values()]):
            p.unlink(missing_ok=True)
        return
    if key == "traces":
        return state.trace.clear()  # the log itself is in use; it keeps itself small
    for part in SPACE[key][2]:
        for p in Path(data_dir).glob(part):
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
