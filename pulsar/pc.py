"""Settings about this PC rather than a profile or a device: backups, hotkeys, Discord, helper updates."""
from __future__ import annotations

import json
import threading
from pathlib import Path

FILE = "pc.json"
_lock = threading.Lock()
_read: dict[Path, tuple[tuple[int, int], str]] = {}  # file -> (when it changed and its size, what it says)


def load(data_dir: Path) -> dict:
    """The lights and keys ask up to 12 times a second, so the file is only opened again after it changed."""
    path = Path(data_dir) / FILE
    try:
        s = path.stat()
        now, was = (s.st_mtime_ns, s.st_size), _read.get(path)
        if not was or was[0] != now:
            was = _read[path] = (now, path.read_text(encoding="utf-8"))
        d = json.loads(was[1])  # a fresh one each time: whoever asked may change it
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data_dir: Path, changes: dict) -> dict:
    with _lock:
        d = {**load(data_dir), **changes}
        path = Path(data_dir) / FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        tmp.replace(path)
        _read.pop(path, None)
        return d
