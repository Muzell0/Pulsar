"""Read your playlist folders from the Spotify desktop app on this PC.

Spotify's Web API has no folders at all, but the desktop app keeps your whole
library tree (folders, and the playlists in them, in your order) in a LevelDB
cache on disk. This finds and reads it. Nothing is written, and only the
library list ("rootlist") is read.

Adapted from mikez/spotify-folders (https://github.com/mikez/spotify-folders),
MIT License, Copyright (c) 2017 Michael B. Rewritten into a small module with a
pure-Python snappy decompressor so nothing extra has to be installed.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote_plus

KEY_TEMPLATE = b"!pl#slc#{}#"


class FolderReadError(Exception):
    pass


def cache_dirs() -> list[Path]:
    """Where the Spotify app keeps its per-user cache, most likely first."""
    out: list[Path] = []
    if sys.platform == "win32":
        local = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        roaming = Path(os.getenv("APPDATA", Path.home() / "AppData" / "Roaming"))
        out += [local / "Packages" / "SpotifyAB.SpotifyMusic_zpdnekdrzrea0" / "LocalState" / "Spotify" / "Users",
                local / "Spotify" / "Users", roaming / "Spotify" / "Users"]
    elif sys.platform == "darwin":
        out.append(Path("~/Library/Application Support/Spotify/PersistentCache/Users").expanduser())
    else:
        out.append(Path(os.getenv("XDG_CACHE_HOME", "~/.cache")).expanduser() / "spotify" / "Users")
    return [p for p in out if p.is_dir()]


def read_folders(user_id: str, roots: list[Path] | None = None) -> list[dict] | None:
    """Your library tree, or None when the Spotify app isn't on this PC.

    Returns [{'type': 'folder', 'key', 'name', 'children': [...]}, {'type': 'playlist', 'id'}, ...]
    Raises FolderReadError when the app is there but its cache couldn't be read.
    """
    roots = cache_dirs() if roots is None else roots
    user_dirs = [r / f"{user_id}-user" for r in roots if (r / f"{user_id}-user").is_dir()]
    if not user_dirs:
        return None
    rootlist_id = f"spotify:user:{user_id}:rootlist".encode()
    key = KEY_TEMPLATE.replace(b"{}", _varint(len(rootlist_id)) + rootlist_id)
    blocked = False
    for d in user_dirs:
        files = sorted((p for p in d.rglob("*") if p.is_file()), key=_mtime, reverse=True)
        for suffix, finder in ((".log", _log_find), (".ldb", _table_find)):
            for f in files:
                if f.suffix != suffix:
                    continue
                try:
                    value = finder(key, f)
                except PermissionError:
                    blocked = True
                    continue
                except Exception:
                    continue  # a half-written or unfamiliar file; try the next one
                if value:
                    return parse_rootlist(value)
    if blocked:
        raise FolderReadError("Spotify has its cache locked. Close the Spotify app and sync again.")
    raise FolderReadError("Found the Spotify app, but not your folder list in it. Open Spotify once, then sync again.")


def parse_rootlist(data: bytes) -> list[dict]:
    """The rootlist is a flat list of playlist, start-group and end-group URIs."""
    top: dict = {"children": []}
    stack: list[dict] = []
    cur = top
    for row in re.split(rb"spotify:(?=[pse])", data):
        row = row.split(b"\x12", 1)[0]
        if row.startswith(b"playlist:"):
            pid = row[len(b"playlist:"):].decode("utf-8", "replace")
            m = re.match(r"[0-9A-Za-z]{22}", pid)
            if m:
                cur["children"].append({"type": "playlist", "id": m.group(0)})
        elif row.startswith(b"start-group:"):
            # start-group:<hex id>:<url-encoded name>, then protobuf bytes we don't need
            m = re.match(rb"start-group:([0-9a-fA-F]+):([A-Za-z0-9%+._~*-]*)", row)
            if not m:
                continue
            folder = {"type": "folder", "key": m.group(1).decode(),
                      "name": _clean(unquote_plus(m.group(2).decode())), "children": []}
            cur["children"].append(folder)
            stack.append(cur)
            cur = folder
        elif row.startswith(b"end-group:") and stack:
            cur = stack.pop()
    return top["children"]


def _clean(name: str) -> str:
    return "".join(ch for ch in name if ch.isprintable()).strip() or "Folder"


# ---------------------------------------------------------------------------------------
# Bare-bones LevelDB reading (log files and table files)

def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        b = buf[pos]
        pos += 1
        value |= (b & 0x7F) << shift
        if not b & 0x80:
            return value, pos
        shift += 7


def _log_find(key: bytes, path: Path) -> bytes | None:
    """Scan a LevelDB write-ahead log for the newest value of key."""
    data = path.read_bytes()
    found = None
    record = bytearray()
    for block_start in range(0, len(data), 32768):
        block = data[block_start:block_start + 32768]
        pos = 0
        while pos + 7 <= len(block):
            length = int.from_bytes(block[pos + 4:pos + 6], "little")
            kind = block[pos + 6]
            if kind == 0 and length == 0:
                break  # padding
            record += block[pos + 7:pos + 7 + length]
            pos += 7 + length
            if kind in (1, 4):  # full or last fragment: a whole batch
                value = _batch_find(bytes(record), key)
                if value is not None:
                    found = value
                record = bytearray()
            elif kind == 2:
                record = bytearray(block[pos - length:pos])
    return found


def _batch_find(batch: bytes, key: bytes) -> bytes | None:
    if len(batch) < 12:
        return None
    count = int.from_bytes(batch[8:12], "little")
    pos, found = 12, None
    for _ in range(count):
        kind = batch[pos]
        pos += 1
        n, pos = _read_varint(batch, pos)
        k = batch[pos:pos + n]
        pos += n
        if kind == 1:
            n, pos = _read_varint(batch, pos)
            if k == key:
                found = batch[pos:pos + n]
            pos += n
    return found


def _table_find(key: bytes, path: Path) -> bytes | None:
    """Look through every data block of an .ldb table for key (newest entry wins)."""
    data = path.read_bytes()
    if len(data) < 48 or int.from_bytes(data[-8:], "little") != 0xDB4775248B80FB57:
        return None
    footer = data[-48:]
    _, p = _read_varint(footer, 0)
    _, p = _read_varint(footer, p)  # metaindex handle, unused
    off, p = _read_varint(footer, p)
    size, p = _read_varint(footer, p)
    best: tuple[int, bytes] | None = None
    for _, handle in _block_entries(_block(data, off, size)):
        boff, bp = _read_varint(handle, 0)
        bsize, _ = _read_varint(handle, bp)
        for ikey, value in _block_entries(_block(data, boff, bsize)):
            if ikey[:-8] == key:
                seq = int.from_bytes(ikey[-8:], "little") >> 8
                if best is None or seq > best[0]:
                    best = (seq, value)
    return best[1] if best else None


def _block(data: bytes, off: int, size: int) -> bytes:
    raw = data[off:off + size]
    kind = data[off + size]
    if kind == 0:
        return raw
    if kind == 1:
        return snappy_decompress(raw)
    raise FolderReadError(f"Unknown compression {kind} in the Spotify cache")


def _block_entries(block: bytes):
    restarts = int.from_bytes(block[-4:], "little")
    end = len(block) - 4 * (restarts + 1)
    pos, last = 0, b""
    while pos < end:
        shared, pos = _read_varint(block, pos)
        unshared, pos = _read_varint(block, pos)
        vlen, pos = _read_varint(block, pos)
        k = last[:shared] + block[pos:pos + unshared]
        pos += unshared
        yield k, block[pos:pos + vlen]
        pos += vlen
        last = k


def snappy_decompress(src: bytes) -> bytes:
    """Raw (block format) snappy, the kind LevelDB uses."""
    length, pos = _read_varint(src, 0)
    out = bytearray()
    while pos < len(src):
        tag = src[pos]
        pos += 1
        kind = tag & 3
        if kind == 0:  # literal
            n = tag >> 2
            if n >= 60:
                extra = n - 59
                n = int.from_bytes(src[pos:pos + extra], "little")
                pos += extra
            n += 1
            out += src[pos:pos + n]
            pos += n
            continue
        if kind == 1:
            n = ((tag >> 2) & 7) + 4
            offset = ((tag >> 5) << 8) | src[pos]
            pos += 1
        elif kind == 2:
            n = (tag >> 2) + 1
            offset = int.from_bytes(src[pos:pos + 2], "little")
            pos += 2
        else:
            n = (tag >> 2) + 1
            offset = int.from_bytes(src[pos:pos + 4], "little")
            pos += 4
        if offset == 0 or offset > len(out):
            raise FolderReadError("Corrupt snappy data in the Spotify cache")
        start = len(out) - offset
        for i in range(n):  # copies may overlap themselves
            out.append(out[start + i])
    if len(out) != length:
        raise FolderReadError("Corrupt snappy data in the Spotify cache")
    return bytes(out)


