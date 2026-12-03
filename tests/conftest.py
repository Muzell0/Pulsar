import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pulsar.app import create_app
from pulsar.config import Settings
from pulsar.models import Track
from pulsar.sources.youtube import ResolvedStream, SourceError


def yt_track(vid: str, title: str = "Song", artist: str = "Artist", duration: float = 200) -> Track:
    vid = (vid + "x" * 11)[:11]
    return Track(id=f"yt:{vid}", source="youtube", title=title, artists=[artist], duration=duration)


class FakeYouTube:
    """Stands in for YouTube so tests never touch the network."""

    def __init__(self):
        self.resolves = 0
        self.prefetched: list[str] = []
        self.forgotten: list[str] = []

    async def search(self, query, kind="songs", limit=20):
        if query == "nothing":
            return []
        if query == "boom":
            raise SourceError("search exploded")
        return [yt_track(f"s{i}", f"{query} {i}") for i in range(min(limit, 3))]

    async def radio(self, track_id, limit=25):
        return [yt_track(f"r{i}", f"Radio {i}") for i in range(3)]

    async def resolve(self, track_id, force=False):
        self.resolves += 1
        return ResolvedStream(
            url=f"https://upstream.test/{track_id}?n={self.resolves}",
            headers={"User-Agent": "test"},
            mime="audio/mp4",
            expires_at=time.time() + 3600,
        )

    def prefetch(self, track_id):
        self.prefetched.append(track_id)

    def forget(self, track_id):
        self.forgotten.append(track_id)


def make_tone(path: Path, title: str, artist: str, album: str, seconds: int = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
         "-metadata", f"title={title}", "-metadata", f"artist={artist}", "-metadata", f"album={album}", str(path)],
        check=True,
    )


@pytest.fixture
def music_dir(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg needed to generate test audio")
    d = tmp_path / "music"
    make_tone(d / "Artist A" / "one.mp3", "First Light", "Artist A", "Dawn")
    make_tone(d / "Artist B" / "two.flac", "Second Wind", "Artist B; Feat C", "Gust")
    (d / "notes.txt").write_text("not audio")
    return d


@pytest.fixture
def settings(tmp_path, music_dir):
    return Settings(music_dirs=[music_dir], data_dir=tmp_path / "data")


@pytest.fixture
def fake_yt():
    return FakeYouTube()


@pytest.fixture
def client(settings, fake_yt):
    app = create_app(settings, youtube=fake_yt, scan_on_start=False)
    with TestClient(app) as c:
        c.post("/api/library/rescan")
        yield c
