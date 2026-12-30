"""Pulsar's keys on an Elgato Stream Deck, and the button for your browser: the files for both, made on the spot so
they already know this Pulsar's address (and, for the Stream Deck, the key that lets it in)."""
from __future__ import annotations

import io
import json
import secrets
import zipfile
from pathlib import Path

from . import __version__, pc

WEB = Path(__file__).parent / "web"


def key(data_dir) -> str:
    k = pc.load(data_dir).get("deck_key")
    if not isinstance(k, str) or len(k) < 20:
        k = secrets.token_urlsafe(24)
        pc.save(data_dir, {"deck_key": k})
    return k


def _zip(folder: Path, inside: str, extra: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                name = f.relative_to(folder).as_posix()
                raw = f.read_bytes()
                if name == "manifest.json":
                    raw = json.dumps({**json.loads(raw), "Version" if inside.endswith(".sdPlugin") else "version": __version__}, indent=2).encode()
                z.writestr(f"{inside}/{name}" if inside else name, raw)
        for name, text in extra.items():
            z.writestr(f"{inside}/{name}" if inside else name, text)
    return out.getvalue()


def stream_deck(data_dir, port: int) -> bytes:
    return _zip(WEB / "deck", "com.pulsar.music.sdPlugin", {"config.js": f"const PULSAR = {json.dumps({'at': f'http://127.0.0.1:{port}', 'key': key(data_dir)})};\n"})


def browser_button(port: int) -> bytes:
    return _zip(WEB / "addon", "send-to-pulsar", {"config.js": f"const PULSAR = {json.dumps({'at': f'http://127.0.0.1:{port}'})};\n"})
