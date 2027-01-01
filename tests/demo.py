"""A made-up library for looking at Pulsar: songs with covers, playlists, likes and two years of plays.

Used by test_walk.py and measure.py. `python -m tests.demo` serves it at http://127.0.0.1:8899 to look around
yourself. Nothing here touches the internet or your real library.
"""
from __future__ import annotations

import math
import random
import socket
import sys
import tempfile
import threading
import time
import wave
from contextlib import contextmanager
from pathlib import Path

import uvicorn
from mutagen.flac import FLAC, Picture
from PIL import Image, ImageDraw

from pulsar.app import create_app
from pulsar.config import Settings
from tests.conftest import FakeSoundCloud, FakeYouTube

ALBUMS = [  # artist, album, colors, songs
    ("Nova Harbor", "Low Tide", ("#0e5f76", "#f2b56b"), ["Salt Lines", "Harbor Lights", "Undertow", "Glass Boats"]),
    ("Paper Comets", "Kites at Night", ("#3a1c71", "#ffaf7b"), ["Tail Wind", "Folding Stars", "Paper Comets", "A Very Long Song Title That Keeps Going Well Past the End of the Row"]),
    ("Mira Vale", "Orchard", ("#1f4d2b", "#e7e2a4"), ["Green Rooms", "Orchard", "First Frost"]),
    ("The Night Buses", "Route 9", ("#111827", "#ef4444"), ["Last Stop", "Window Seat", "Route 9", "Transfer"]),
    ("Kiko Sato", "夜の電車", ("#7c2d5a", "#f9c5d1"), ["夜の電車", "雨のあと", "Neon Umbrella"]),
    ("Cinder & Oak", "Slow Burn", ("#7c2d12", "#fdba74"), ["Kindling", "Slow Burn", "Ash Wednesday"]),
]


def _cover(path: Path, a: str, b: str, seed: int) -> None:
    rnd, im = random.Random(seed), Image.new("RGB", (480, 480), a)
    d = ImageDraw.Draw(im)
    for _ in range(7):
        x, y, r = rnd.randrange(480), rnd.randrange(480), rnd.randrange(40, 190)
        d.ellipse((x - r, y - r, x + r, y + r), fill=b if rnd.random() < .5 else None, outline=b, width=6)
    im.save(path, quality=88)


def _sound(path: Path, hz: float, seconds: int, cover: bytes, **tags) -> None:
    """A few soft notes as a FLAC, so the waveform and the visuals have something to follow."""
    import subprocess
    rate, wav = 8000, path.with_suffix(".wav")
    notes = [hz, hz * 1.25, hz * 1.5, hz * 1.25]
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(int(9000 * math.exp(-3 * ((i / rate) % .5)) * math.sin(2 * math.pi * notes[int(i / rate * 2) % 4] * i / rate)).to_bytes(2, "little", signed=True)
                               for i in range(rate * seconds)))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(wav), str(path)], check=True)
    wav.unlink()
    f = FLAC(path)
    for k, v in tags.items():
        f[k] = str(v)
    p = Picture()
    p.type, p.mime, p.data = 3, "image/jpeg", cover
    f.add_picture(p)
    f.save()


def make_music(folder: Path, seconds: int = 20) -> None:
    for n, (artist, album, (a, b), songs) in enumerate(ALBUMS):
        where = folder / artist / album
        where.mkdir(parents=True, exist_ok=True)
        _cover(where / "cover.jpg", a, b, n)
        pic = (where / "cover.jpg").read_bytes()
        for i, title in enumerate(songs):
            _sound(where / f"{i + 1}.flac", 196 * (1 + n / 9 + i / 17), seconds, pic, title=title, artist=artist, album=album, tracknumber=i + 1, date=1998 + n * 5)


def fill(client, app) -> None:
    """Playlists, likes, tags and plays spread over two years."""
    db, rnd, now = app.state.db, random.Random(7), time.time()
    songs = db.local_tracks()
    by = {}
    for t in songs:
        by.setdefault(t.artists[0], []).append(t)
    names = [("Gym", 9), ("Late drives", 12), ("Rainy Sunday", 6), ("A playlist with quite a long name to see where it cuts", 5), ("Empty one", 0)]
    ids = []
    for name, n in names:
        pid = db.create_playlist(name, "Made up, for looking at" if n else "")
        pid = pid["id"] if isinstance(pid, dict) else pid
        ids.append(pid)
        if n:
            db.add_to_playlist(pid, rnd.sample(songs, n))
    fid = db.create_folder("Seasons")
    db.move_playlist(ids[2], fid["id"] if isinstance(fid, dict) else fid)
    for i, t in enumerate(rnd.sample(songs, 11)):
        db.like(t, now - i * 86400 * 9)
    at, days = now - 1800, 0
    while days < 730:
        fav = by[ALBUMS[int(days / 125) % len(ALBUMS)][0]]
        for _ in range(rnd.randrange(0, 5)):
            t = rnd.choice(fav if rnd.random() < .6 else songs)
            db.add_history(t, {"href": f"#/playlist/{ids[0]}", "title": "Gym", "kind": "Playlist"} if rnd.random() < .4 else None, at=at)
            at -= rnd.randrange(200, 5000)
        days += 1
        at = min(at, now - days * 86400 + rnd.randrange(0, 40000))
    db.pin(f"playlist:{ids[0]}", True)
    app.state.demo = {"playlist": ids[0], "empty": ids[4], "folder": fid["id"] if isinstance(fid, dict) else fid, "song": songs[0].id}


@contextmanager
def serve(root: Path, port: int = 0, seconds: int = 20):
    """Pulsar with the made-up library, on this computer only. Gives (address, app)."""
    import httpx
    make_music(root / "music", seconds)
    app = create_app(Settings(music_dirs=[root / "music"], data_dir=root / "data", path=root / "pulsar.toml"),
                     youtube=FakeYouTube(), soundcloud=FakeSoundCloud(), scan_on_start=False)
    if not port:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    until = time.time() + 20
    while not srv.started:
        if time.time() > until or not thread.is_alive():
            raise RuntimeError("Pulsar didn't start")
        time.sleep(.05)
    base = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=base, timeout=60, trust_env=False) as c:
        c.post("/api/library/rescan").raise_for_status()
        fill(c, app)
    try:
        yield base, app
    finally:
        srv.should_exit = True
        thread.join(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, serve(Path(tmp), int(sys.argv[1]) if len(sys.argv) > 1 else 8899) as (url, _):
        print(f"Pulsar with a made-up library: {url}   (Ctrl+C to stop)")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
