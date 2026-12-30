"""Copying a CD: reads the disc itself on Windows, asks MusicBrainz what it is, and saves FLAC files with names and the cover."""
from __future__ import annotations

import base64
import ctypes
import hashlib
import logging
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from .sources.tools import ffmpeg_path

log = logging.getLogger("pulsar.disc")
SECTOR = 2352           # bytes of sound in one sector; 75 sectors a second
AT_ONCE = 20            # sectors in one read (Windows takes up to 64 KB)
GAP = 11400             # between the music and the data part of an enhanced CD


class DiscError(Exception):
    pass


# ---- the disc ----
def read_toc(raw: bytes) -> dict:
    """The table of contents as Windows hands it over: {"tracks": [{"n", "start", "count"}], "end"}, in sectors from the start."""
    first, last = raw[2], raw[3]
    rows = []
    for i in range(last - first + 2):  # one more: where the disc ends
        x = raw[4 + i * 8:12 + i * 8]
        if len(x) < 8:
            raise DiscError("Couldn't read what's on that disc. Is it clean?")
        rows.append((x[2], bool(x[1] & 4), (x[5] * 60 + x[6]) * 75 + x[7] - 150))
    music, tracks = [r for r in rows[:-1] if not r[1]], []
    for (n, _, start), (_, data, end) in zip(rows, rows[1:]):
        if any(m[0] == n and m[2] == start for m in music):
            tracks.append({"n": n, "start": start, "count": max(0, (end - GAP if data and end != rows[-1][2] else end) - start)})
    if not tracks:
        raise DiscError("There's no music on that disc")
    return {"tracks": tracks, "end": tracks[-1]["start"] + tracks[-1]["count"]}


def disc_id(toc: dict) -> str:
    """The name MusicBrainz knows this disc by."""
    spots = {t["n"]: t["start"] + 150 for t in toc["tracks"]}
    text = f"{min(spots):02X}{max(spots):02X}{toc['end'] + 150:08X}" + "".join(f"{spots.get(n, 0):08X}" for n in range(1, 100))
    return base64.b64encode(hashlib.sha1(text.encode()).digest(), b"._").decode().replace("=", "-")


class _Drive:
    """A CD drive on Windows. IOCTL numbers are from ntddcdrm.h."""
    TOC, RAW = 0x24000, 0x2403E

    def __init__(self, letter: str):
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k.CreateFileW.restype = ctypes.c_void_p
        self.h = self.k.CreateFileW(f"\\\\.\\{letter}:", 0x80000000, 3, None, 3, 0, None)
        if self.h in (None, ctypes.c_void_p(-1).value):
            raise DiscError(f"Couldn't open drive {letter}. Is something else using it?")

    def _ask(self, code: int, given: bytes, size: int) -> bytes | None:
        out, got = ctypes.create_string_buffer(size), ctypes.c_ulong(0)
        ok = self.k.DeviceIoControl(ctypes.c_void_p(self.h), code, given or None, len(given), out, size, ctypes.byref(got), None)
        return out.raw[:got.value] if ok else None

    def toc(self) -> dict:
        if not (raw := self._ask(self.TOC, b"", 804)):
            raise DiscError("There's no disc in the drive, or it's still spinning up")
        return read_toc(raw)

    def read(self, start: int, count: int) -> bytes | None:
        # where (always counted in 2048), how many, and 2 for sound
        return self._ask(self.RAW, (start * 2048).to_bytes(8, "little") + count.to_bytes(4, "little") + (2).to_bytes(4, "little"), count * SECTOR)

    def close(self) -> None:
        self.k.CloseHandle(ctypes.c_void_p(self.h))


def drives() -> list[str]:
    """Letters of the CD drives in this PC."""
    if sys.platform != "win32":
        return []
    k = ctypes.WinDLL("kernel32")
    return [c for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ") if k.GetLogicalDrives() >> i & 1 and k.GetDriveTypeW(f"{c}:\\") == 5]


# ---- names ----
def names_from(r: dict, did: str) -> dict | None:
    """What MusicBrainz says about a disc: {"title", "artist", "year", "id", "tracks": [{"title", "artist"}]}"""
    for rel in r.get("releases") or []:
        media = rel.get("media") or []
        m = next((m for m in media if any(d.get("id") == did for d in m.get("discs") or [])), media[0] if len(media) == 1 else None)
        if not m or not m.get("tracks"):
            continue
        by = lambda x: "".join(f"{c.get('name', '')}{c.get('joinphrase', '')}" for c in x or [] if isinstance(c, dict))
        artist = by(rel.get("artist-credit"))
        return {"id": rel["id"], "title": rel.get("title") or "", "artist": artist, "year": (rel.get("date") or "")[:4], "disc": m.get("position") or 1, "discs": len(media),
                "tracks": [{"title": t.get("title") or "", "artist": by(t.get("artist-credit")) or artist} for t in m["tracks"]]}
    return None


def safe(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")[:90] or "Unknown"
    return f"{name}_" if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", name) else name


def write_tags(path: Path, info: dict, i: int, cover: bytes | None) -> None:
    from mutagen.flac import FLAC, Picture
    f, t = FLAC(path), info["tracks"][i]
    for k, v in {"title": t["title"], "artist": t["artist"] or info["artist"], "albumartist": info["artist"], "album": info["title"], "date": info.get("year"),
                 "tracknumber": str(i + 1), "tracktotal": str(len(info["tracks"])), "discnumber": str(info.get("disc") or 1)}.items():
        if v:
            f[k] = v
    if cover:
        p = Picture()
        p.type, p.data = 3, cover
        p.mime = "image/png" if cover[:4] == b"\x89PNG" else "image/jpeg"
        f.add_picture(p)
    f.save()


# ---- the copy ----
class Rip:
    """One copy at a time, in its own thread. `done` hears about it when it's finished."""
    def __init__(self, open_drive=_Drive):
        self.open = open_drive
        self.on: dict | None = None
        self._stop = threading.Event()

    def look(self, letter: str) -> dict:
        d = self.open(letter)
        try:
            return d.toc()
        finally:
            d.close()

    def start(self, letter: str, info: dict, folder: Path, cover: bytes | None, done) -> dict:
        if self.on and self.on["status"] == "running":
            raise DiscError("A disc is already being copied")
        if not (ff := ffmpeg_path()):
            raise DiscError("Pulsar needs ffmpeg for this, and it isn't here")
        toc = self.look(letter)
        if len(info["tracks"]) != len(toc["tracks"]):
            raise DiscError("That's a different disc from the one you looked at. Look again.")
        self._stop.clear()
        self.on = {"status": "running", "title": info["title"], "track": 0, "of": len(toc["tracks"]), "part": 0.0, "skipped": 0, "error": None}
        threading.Thread(target=self._run, args=(letter, toc, info, folder, cover, ff, done), daemon=True, name="cd").start()
        return self.on

    def stop(self) -> None:
        self._stop.set()

    def _run(self, letter, toc, info, folder: Path, cover, ff, done) -> None:
        on, made, d = self.on, [], None
        try:
            place = folder / safe(info["artist"]) / safe(info["title"])
            place.mkdir(parents=True, exist_ok=True)
            d = self.open(letter)
            total = sum(t["count"] for t in toc["tracks"])
            read = 0
            for i, t in enumerate(toc["tracks"]):
                on["track"] = i + 1
                lead = f"{info['disc']}-" if (info.get("discs") or 1) > 1 else ""
                path = place / f"{lead}{i + 1:02d} {safe(info['tracks'][i]['title'])}.flac"
                part = path.with_suffix(".part")
                p = subprocess.Popen([ff, "-y", "-loglevel", "error", "-f", "s16le", "-ar", "44100", "-ac", "2", "-i", "-", "-f", "flac", str(part)],
                                     stdin=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                try:
                    for at in range(t["start"], t["start"] + t["count"], AT_ONCE):
                        if self._stop.is_set():
                            raise DiscError("Stopped")
                        n = min(AT_ONCE, t["start"] + t["count"] - at)
                        p.stdin.write(self._read(d, at, n))
                        read += n
                        on["part"] = round(read / total, 4)
                    p.stdin.close()
                    if p.wait(60):
                        raise DiscError("ffmpeg couldn't save that song. Is the disk full?")
                except BaseException:
                    p.kill()
                    p.wait()
                    part.unlink(missing_ok=True)
                    raise
                write_tags(part, info, i, cover)
                part.replace(path)
                made.append(path)
            on["status"] = "done"
        except (DiscError, OSError) as e:
            log.warning("Copying a CD: %s", e)
            on.update(status="stopped" if self._stop.is_set() else "failed", error=str(e) if isinstance(e, DiscError) else "Couldn't save the files. Is the disk full?")
        except Exception as e:
            log.exception("Copying a CD")
            on.update(status="failed", error=f"Something went wrong: {e}")
        finally:
            if d:
                d.close()
            done(made, on)

    def _read(self, d, at: int, n: int) -> bytes:
        """These sectors. A scratch gets three more tries, then one sector at a time, and only what can't be read turns into silence."""
        for wait in (0, .1, .5, 1):
            time.sleep(wait)
            if (got := d.read(at, n)) and len(got) == n * SECTOR:
                return got
        if n == 1:
            self.on["skipped"] += 1
            return bytes(SECTOR)
        out = b""
        for k in range(n):
            one = d.read(at + k, 1) or d.read(at + k, 1)
            if not one or len(one) != SECTOR:
                self.on["skipped"] += 1
                one = bytes(SECTOR)
            out += one
        return out
