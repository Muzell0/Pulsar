import asyncio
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
        self.searches = 0
        self.resolves = 0
        self.prefetched: list[str] = []
        self.forgotten: list[str] = []

    async def search(self, query, kind="songs", limit=20):
        self.searches += 1
        if query == "nothing":
            return []
        if query == "boom":
            raise SourceError("search exploded")
        if query.endswith(" Artist"):  # import matching: "<title> <artist>" finds that song
            title = query[: -len(" Artist")]
            return [yt_track("m" + title.replace(" ", ""), title, "Artist", duration=200),
                    yt_track("c" + title.replace(" ", ""), f"{title} (Karaoke)", "Covers Inc", duration=300)]
        if query.startswith("Unfindable"):
            return [yt_track("zz", "Something else entirely", "Random")]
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
        asyncio.get_running_loop()  # like the real one: must be called on the event loop
        self.prefetched.append(track_id)

    def forget(self, track_id):
        self.forgotten.append(track_id)

    async def song(self, vid):
        return yt_track(vid, "Pasted video")

    async def playlist(self, pid, limit=300):
        return {"id": pid, "name": "Gym mix", "author": "me", "description": "", "cover": None,
                "tracks": [yt_track(f"p{i}", f"Gym {i}").model_dump() for i in range(4)]}

    async def home(self, limit=8):
        return [{"title": "Quick picks", "items": [{"type": "song", "title": "Hit", "subtitle": "A", "cover": None,
                                                     "track": yt_track("h1", "Hit").model_dump()}]}]

    async def genres(self):
        return [{"title": "Genres", "items": [{"title": "Rock", "id": "rock1"}, {"title": "Jazz", "id": "jazz1"}]}]

    async def genre(self, params):
        return [{"type": "playlist", "id": "PLrock", "title": "Rock hits", "subtitle": "Loud", "cover": None}]

    async def artist(self, cid):
        return {"id": cid, "name": "Artist", "description": "", "cover": None,
                "songs": [yt_track("a1", "Top song").model_dump()], "albums": [], "singles": [], "related": []}

    async def album(self, bid):
        return {"id": bid, "name": "LP", "kind": "Album", "year": "2024", "artists": ["A"], "artist_id": None,
                "cover": None, "tracks": [yt_track("b1", "Track 1").model_dump()]}


class FakeSoundCloud:
    async def search(self, query, limit=20):
        return [Track(id=f"sc:{100 + i}", source="soundcloud", title=f"{query} sc {i}", artists=["dj"]) for i in range(2)]

    async def from_url(self, url):
        tracks = [Track(id=f"sc:{200 + i}", source="soundcloud", title=f"Set song {i}", artists=["dj"]) for i in range(3)]
        return ("Late night set", tracks) if "/sets/" in url else (None, tracks[:1])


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
    return Settings(music_dirs=[music_dir], data_dir=tmp_path / "data", path=tmp_path / "pulsar.toml")


@pytest.fixture
def fake_yt():
    return FakeYouTube()


@pytest.fixture
def client(settings, fake_yt):
    app = create_app(settings, youtube=fake_yt, soundcloud=FakeSoundCloud(), scan_on_start=False)
    app.state.player.autoplay = False  # tests that want it turn it on; it would add to every queue
    with TestClient(app) as c:
        c.post("/api/library/rescan")
        yield c


@pytest.fixture
def fake_downloader(client, music_dir, monkeypatch):
    dl = client.app.state.downloads
    calls = []

    def fake(track):
        calls.append(track.id)
        dest = dl.folder / f"{track.id.replace(':', '_')}.mp3"
        shutil.copy(music_dir / "Artist A" / "one.mp3", dest)
        return str(dest), dest.stat().st_size

    monkeypatch.setattr(dl, "_download_blocking", fake)
    return calls
