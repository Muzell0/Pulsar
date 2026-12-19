"""YouTube Music library and SoundCloud profile imports, and the app-style designs."""
import asyncio
import re
from pathlib import Path

import pytest

from pulsar import ytm_library
from pulsar.db import Database
from pulsar.importers import Importer
from pulsar.models import Track
from pulsar.sources.soundcloud import parse_profile

ROOT = Path(__file__).resolve().parent.parent

COOKIES = "\n".join([
    "# Netscape HTTP Cookie File",
    ".youtube.com\tTRUE\t/\tTRUE\t1999999999\t__Secure-3PAPISID\tabc/def",
    "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t1999999999\tSID\tsid1",
    ".google.com\tTRUE\t/\tTRUE\t1999999999\tNID\tgoogle-only",
])


def item(vid, title):
    return {"videoId": vid, "title": title, "artists": [{"name": "Artist"}], "duration_seconds": 200,
            "thumbnails": [{"url": "https://i.test/x.jpg", "width": 544}]}


class FakeYTM:
    def __init__(self, auth):
        self.auth = auth

    def get_liked_songs(self, limit=None):
        return {"tracks": [item("aaaaaaaaaaa", "Liked one"), item("bbbbbbbbbbb", "Liked two")]}

    def get_library_playlists(self, limit=None):
        return [{"playlistId": "LM", "title": "Liked Music"}, {"playlistId": "PL1", "title": "Gym"},
                {"playlistId": "PLbroken", "title": "Broken"}]

    def get_playlist(self, pid, limit=None):
        if pid == "PLbroken":
            raise RuntimeError("nope")
        return {"title": "Gym", "tracks": [item("ccccccccccc", "Lift"), item("ccccccccccc", "Lift"), {"title": "no id"}]}


def test_cookie_header_keeps_only_youtube():
    h = ytm_library.cookie_header(COOKIES)
    assert "__Secure-3PAPISID=abc/def" in h and "SID=sid1" in h and "NID" not in h
    assert "SAPISIDHASH" in ytm_library.headers(COOKIES)["authorization"]
    with pytest.raises(ytm_library.LibraryError):
        ytm_library.headers(".youtube.com\tTRUE\t/\tTRUE\t1\tSID\tx")


def test_read_library():
    liked, playlists = ytm_library.read(COOKIES, FakeYTM)
    assert [t.title for t in liked] == ["Liked one", "Liked two"]
    assert [(n, pid, [t.title for t in ts]) for n, pid, ts in playlists] == [("Gym", "PL1", ["Lift"])]


def test_parse_profile():
    assert parse_profile("https://soundcloud.com/some-dj/sets") == "some-dj"
    assert parse_profile("soundcloud.com/some_dj") == "some_dj"
    assert parse_profile("some-dj") == "some-dj"
    assert parse_profile("https://soundcloud.com/discover") is None
    assert parse_profile("not a profile!") is None


def test_direct_import_updates_instead_of_copying(tmp_path):
    db = Database(tmp_path / "p.db")
    imp = Importer(db, youtube=None)
    t = lambda i: Track(id=f"sc:{i}", source="soundcloud", title=f"S{i}", artists=["dj"])

    async def go():
        async def read(n):
            return [t(1), t(2)], [("Set", "https://soundcloud.com/dj/sets/a", [t(i) for i in range(n)])]
        j1 = imp.start_direct("one", [], [], origin="soundcloud", read=read(2))
        while j1.status in ("reading", "running"):
            await asyncio.sleep(0.01)
        j2 = imp.start_direct("two", [], [], origin="soundcloud", read=read(3))
        while j2.status in ("reading", "running"):
            await asyncio.sleep(0.01)
        return j1, j2

    j1, j2 = asyncio.run(go())
    assert j1.status == j2.status == "done" and j1.direct
    assert j1.liked_added == 2 and j2.liked_added == 0  # already liked
    assert j1.playlist_ids == j2.playlist_ids  # same playlist, refreshed
    assert [p["count"] for p in db.playlists()] == [3]


def test_import_routes(client):
    r = client.post("/api/import/youtube-music")
    assert r.status_code == 400 and "Sign in" in r.json()["detail"]
    assert client.post("/api/import/soundcloud-profile", json={"profile": "soundcloud.com/discover"}).status_code == 400


def test_app_designs_exist_everywhere():
    css = (ROOT / "pulsar/web/styles.css").read_text()
    js = (ROOT / "pulsar/web/js/theme.js").read_text()
    from pulsar.themes import BASES
    for base in ("ytmusic", "soundcloud"):
        assert f':root[data-theme="{base}"]' in css and f'id: "{base}"' in js and base in BASES
    assert set(re.findall(r'\{ id: "(\w+)", name:', js.split("export const ACCENTS")[0])) == set(BASES)
