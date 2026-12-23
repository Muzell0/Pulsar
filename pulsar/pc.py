"""Settings about this PC rather than a profile or a device: backups, hotkeys, Discord, helper updates."""
from __future__ import annotations

import json
import threading
from pathlib import Path

FILE = "pc.json"
_lock = threading.Lock()


def load(data_dir: Path) -> dict:
    try:
        d = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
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
        return d
