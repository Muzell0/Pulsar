"""Small copies of your own files' covers. The picture inside a song is often 1,000 pixels wide or more, and a list shows it at 40.

Each picture is made smaller once and kept, the same one for every song of an album. Without Pillow (it comes with the
PC app) the picture goes out as it is."""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import os
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .sources import local

log = logging.getLogger("pulsar.covers")

SIZES = (120, 300, 600)
MOST = 80 * 1024 * 1024  # bytes kept: about 10,000 small ones
KNOWN = 20_000           # songs whose picture is remembered, so a file isn't opened again for one that's made already


class Covers:
    def __init__(self, folder: Path, most: int = MOST):
        self.folder, self.most = folder, most
        self._of: OrderedDict[tuple[str, float], str | None] = OrderedDict()  # (file, its time) -> its picture's fingerprint
        self._size: int | None = None  # bytes in the folder, once counted
        self._pool = ThreadPoolExecutor(2, thread_name_prefix="covers")  # two at a time: a long list never gets in the way of music

    async def get(self, path: Path, size: int) -> tuple[bytes, str] | None:
        return await asyncio.get_running_loop().run_in_executor(self._pool, self.small, path, size)

    def small(self, path: Path, size: int) -> tuple[bytes, str] | None:
        """A song's picture, at most `size` pixels wide. None: it has none."""
        try:
            key = (str(path), path.stat().st_mtime)
        except OSError:
            return None
        if mark := self._of.get(key):
            try:
                return self._file(mark, size).read_bytes(), "image/jpeg"
            except OSError:
                pass  # not made in this size yet, or cleared away
        found = local.find_cover(path)
        if not found:
            return None
        mark = hashlib.sha1(found[0]).hexdigest()
        self._of[key] = mark
        while len(self._of) > KNOWN:
            self._of.popitem(last=False)
        file = self._file(mark, size)
        try:
            return file.read_bytes(), "image/jpeg"
        except OSError:
            pass
        made = shrink(found[0], size)
        if not made:
            return found
        self._keep(file, made)
        return made, "image/jpeg"

    def _file(self, mark: str, size: int) -> Path:
        return self.folder / f"{mark}-{size}.jpg"

    def _keep(self, file: Path, data: bytes) -> None:
        tmp = file.with_suffix(f".{os.urandom(4).hex()}.tmp")
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(data)
            os.replace(tmp, file)
            if self._size is None:
                self._size = sum(f.stat().st_size for f in self.folder.iterdir())
            else:
                self._size += len(data)
            if self._size > self.most:
                self._clear()
        except OSError:
            log.debug("Couldn't keep a small cover", exc_info=True)
            tmp.unlink(missing_ok=True)

    def _clear(self) -> None:
        """The oldest go until a fifth is free. They're made again when they're needed."""
        files = sorted(((s.st_mtime, s.st_size, f) for f in self.folder.iterdir() for s in (f.stat(),)), key=lambda x: x[0])
        left = sum(size for _, size, _ in files)
        for _, size, f in files:
            if left <= self.most * 0.8:
                break
            f.unlink(missing_ok=True)
            left -= size
        self._size = left


def shrink(data: bytes, size: int) -> bytes | None:
    """A smaller JPEG of a picture, or None when it's small already or can't be read."""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            if max(im.size) <= size:
                return None
            im.draft("RGB", (size, size))  # a JPEG is read at a fraction of its size right away
            im = im.convert("RGB")
            im.thumbnail((size, size), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            im.save(out, "JPEG", quality=84)
            return out.getvalue()
    except Exception:  # no Pillow here, or a picture it doesn't know
        return None
