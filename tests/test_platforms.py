"""Every music app in one library: files, dates, bringing in without undoing your changes, copies going out."""
import asyncio
import json
import plistlib
from datetime import datetime

import pytest

from pulsar.db import Database
from pulsar.importers import Importer, Listed, Wanted, parse_export, when
from pulsar.models import Track
from pulsar.platforms import DEEZER, Deezer, PlatformError, Platforms, parse_deezer, platform_of, to_csv

MARCH = 1551571200.0  # 2019-03-03


def song(i, source="youtube"):
    return Track(id=f"{'yt' if source == 'youtube' else 'sc'}:{i}", source=source, title=f"Song {i}", artists=["Ana"], duration=200)


class FakeSpotify:
    can_make_playlists = True

    def __init__(self):
        self.status = type("S", (), {"connected": True})()
        self.lists, self.fail_after = {}, None

    async def _all(self, path):
        return [{"track": {"uri": u}} for u in self.lists[path.split("/")[2]]]

    async def get(self, path, params):
        return {"tracks": {"items": [{"id": "s" * 21 + params["q"].split()[1], "name": " ".join(params["q"].split()[:2]), "duration_ms": 200000, "artists": [{"name": "Ana"}]}]}
                if "Song 9" not in params["q"] else {"items": []}}

    async def call(self, method, path, params=None, body=None):
        if path == "/me/playlists":
            assert body["public"] is False
            self.lists[f"L{len(self.lists)}"] = []
            return {"id": f"L{len(self.lists) - 1}"}
        if self.fail_after == 0:
            raise RuntimeError("no internet")
        self.lists[path.split("/")[2]] += body["uris"]


@pytest.fixture
def world(tmp_path):
    db = Database(tmp_path / "p.db")
    sp = FakeSpotify()
    pl = Platforms(db, tmp_path, Importer(db, None), sp, None, None, lambda: "")
    return db, sp, pl


def finish(coro_fn):
    async def go():
        job = coro_fn()
        while job.status in ("running", "reading"):
            await asyncio.sleep(0.01)
        return job
    return asyncio.run(go())


# ---- files ----
def test_library_xml_from_apple_music():
    xml = plistlib.dumps({"Tracks": {"1": {"Name": "Hello", "Artist": "Adele", "Album": "25", "Total Time": 295000, "Date Added": datetime(2019, 3, 3, 12), "Loved": True},
                                     "2": {"Name": "Show", "Podcast": True}},
                          "Playlists": [{"Name": "Library", "Master": True, "Playlist Items": [{"Track ID": 1}]},
                                        {"Name": "Rain", "Playlist Items": [{"Track ID": 1}, {"Track ID": 2}]}]})
    out = parse_export({"Library.xml": xml})
    assert out.platform == "applemusic" and [w.title for w in out.liked] == ["Hello"]
    assert [(n, [w.title for w in s]) for n, s in out.playlists] == [("Rain", ["Hello"])]
    assert out.liked[0].added_at == pytest.approx(MARCH + 43200) and out.liked[0].duration == 295


def test_a_csv_with_many_playlists():
    text = ("Track name,Artist name,Album,Playlist name,Type,ISRC\nHello,Adele,25,Rain,Playlist,X\nBad,U2,,Rain,Playlist,\n"
            "Halo,Beyonce,,,Favorite,\nSome Album,U2,,,Album,\n")
    out = parse_export({"My Amazon Music Library.csv": text.encode()})
    assert [w.title for w in out.liked] == ["Halo"]
    assert [(n, [w.title for w in s]) for n, s in out.playlists] == [("Rain", ["Hello", "Bad"])]


def test_pulsars_own_file_and_back():
    data = {"platform": "pandora", "liked": [{"title": "Halo", "artist": "Beyonce", "added_at": "2019-03-03"}],
            "playlists": [{"name": "Rain", "made_at": "2018-01-02T00:00:00Z", "songs": [{"title": "Hello", "artists": ["Adele"], "added_at": MARCH}]}]}
    out = parse_export({"pandora.json": json.dumps(data).encode()})
    assert out.platform == "pandora" and out.liked[0].added_at == MARCH
    assert out.playlists[0].made_at == when("2018-01-02") and out.playlists[0].songs[0].added_at == MARCH
    csv = to_csv([{"name": "Rain, again", "origin": "pulsar", "tracks": [song(1)], "added": [(MARCH, None)]}], [(song(2), MARCH)])
    back = parse_export({"x.csv": csv.encode("utf-8-sig")})
    assert back.playlists[0][0] == "Rain, again" and back.playlists[0][1][0].added_at == MARCH and back.liked[0].title == "Song 2"


@pytest.mark.parametrize("bad", [b"{}", b"[1]", b'{"playlists": [{"songs": [null]}]}', b'{"playlists": 3, "liked": 4}'])
def test_odd_json_is_a_clear_error(bad):
    from pulsar.importers import ImportError_
    with pytest.raises(ImportError_):
        parse_export({"x.json": bad})


@pytest.mark.parametrize("value,ok", [("2019-03-03T00:00:00Z", True), (MARCH * 1000, True), ("1970-01-01T00:00:00Z", False), ("soon", False), (None, False)])
def test_when(value, ok):
    assert (when(value) == MARCH) if ok else when(value) is None


# ---- coming in ----
def test_dates_survive_and_unknown_stays_unknown(tmp_path):
    db = Database(tmp_path / "p.db")
    pid = db.create_playlist("Old", origin="deezer", made_at=MARCH)
    db.add_to_playlist(pid, [song(1), song(2)], [MARCH + 5, None])
    p = db.playlists()[0]
    assert (p["made_at"], p["first_added"]) == (MARCH, MARCH + 5)
    db.replace_playlist_items(pid, [song(2), song(1), song(3)], [(0, None)] * 3)
    assert [a for a, _ in db.playlist(pid)["added"]] == [0, MARCH + 5, 0]


def test_bringing_in_by_itself_keeps_your_changes(tmp_path):
    db = Database(tmp_path / "p.db")
    imp = Importer(db, None)

    def run(*ids, merge=True):
        async def read():
            return [], [("Set", "https://x/1", [song(i, "soundcloud") for i in ids])]
        return finish(lambda: imp.start_direct("x", [], [], origin="soundcloud", read=read(), merge=merge))
    run(1, 2)
    pid = db.playlists()[0]["id"]
    db.replace_playlist_items(pid, [song(2, "soundcloud"), song(7)])  # took one out, added one of your own
    run(1, 2, 3)
    assert [t.id for t in db.playlist(pid)["tracks"]] == ["sc:2", "yt:7", "sc:3"]
    db.delete_playlist(pid)
    run(1, 2, 3, 4)
    assert db.playlists() == []
    run(1, 2, merge=False)  # asked for it yourself
    assert len(db.playlists()) == 1


def test_the_same_file_twice_updates(tmp_path):
    db = Database(tmp_path / "p.db")

    class YT:
        async def search(self, q, kind, limit):
            return [song(1)]
    imp = Importer(db, YT())
    lists = lambda: [Listed("Rain", [Wanted("Song 1", ["Ana"], duration=200, added_at=MARCH)], made_at=MARCH)]
    liked = [Wanted("Song 1", ["Ana"], duration=200, added_at=MARCH)]
    db.like(song(1))
    for _ in range(2):
        assert finish(lambda: imp.start("x", lists(), liked=liked, origin="tidal")).status == "done"
    assert [(p["name"], p["origin"], p["count"], p["made_at"]) for p in db.playlists()] == [("Rain", "tidal", 1, MARCH)]
    assert db.liked_dates() == {"yt:1": MARCH}  # the earliest date wins


# ---- Deezer ----
@pytest.mark.parametrize("text,want", [("https://www.deezer.com/en/profile/12345", ("user", "12345")), ("deezer.com/us/playlist/99", ("playlist", "99")),
                                       ("12345", ("user", "12345")), ("https://evil.com/?deezer", None), ("me", None)])
def test_parse_deezer(text, want):
    assert parse_deezer(text) == want


def test_deezer_profile():
    pages = {f"{DEEZER}/user/5/playlists": {"data": [{"id": 1}, {"id": 2}, {"id": 3}]},
             f"{DEEZER}/playlist/1": {"title": "Loved", "is_loved_track": True}, f"{DEEZER}/playlist/2": {"title": "Rain", "creation_date": "2019-03-03 00:00:00"},
             f"{DEEZER}/playlist/3": {"error": {"code": 800}},
             f"{DEEZER}/playlist/1/tracks": {"data": [{"title": "A", "artist": {"name": "B"}, "time_add": 1551571200}]},
             f"{DEEZER}/playlist/2/tracks": {"data": [{"title": "C", "artist": {"name": "D"}, "duration": 9}], "next": f"{DEEZER}/more"},
             f"{DEEZER}/more": {"data": [{"title": "E"}], "next": "https://elsewhere.example/x"}}

    class Http:
        async def get(self, url, params=None, timeout=None):
            return type("R", (), {"json": lambda self: pages[url]})()
    liked, lists = asyncio.run(Deezer(lambda: Http()).user("5"))
    assert liked[0].added_at == MARCH and [(p.name, p.made_at, [s.title for s in p.songs]) for p in lists] == [("Rain", MARCH, ["C", "E"])]


# ---- going out ----
def test_copy_to_spotify_only_ever_adds(world):
    db, sp, pl = world
    pid = db.create_playlist("Mine", tracks=[song(1), song(2), song(9)])
    job = finish(lambda: pl.copy(pid, "spotify"))
    assert (job.status, job.added, len(job.missed)) == ("done", 2, 1)
    assert pl.copy_ids("spotify") == {"L0"} and sp.skip() == {"L0"}
    db.add_to_playlist(pid, [song(3)])
    assert finish(lambda: pl.copy(pid, "spotify")).added == 1
    assert len(sp.lists) == 1 and len(sp.lists["L0"]) == 3
    pl.stop_copy(pid, "spotify")
    assert pl.copies(pid) == {}


def test_a_copy_that_stops_halfway_continues_in_the_same_playlist(world):
    db, sp, pl = world
    pid = db.create_playlist("Mine", tracks=[song(1)])
    sp.fail_after = 0
    assert finish(lambda: pl.copy(pid, "spotify")).status == "failed"
    sp.fail_after = None
    assert finish(lambda: pl.copy(pid, "spotify")).added == 1 and len(sp.lists) == 1


def test_copy_to_youtube_music(tmp_path):
    from tests.test_more_imports import COOKIES
    made = []

    class YTM:
        def __init__(self, auth): pass
        def create_playlist(self, name, desc, privacy_status): made.append((name, privacy_status)); return "PLx"
        def get_playlist(self, pid, limit): return {"tracks": [{"videoId": "1"}]}
        def add_playlist_items(self, pid, ids, duplicates): made.append(ids); return {"status": "STATUS_SUCCEEDED"}
    db = Database(tmp_path / "p.db")
    pl = Platforms(db, tmp_path, None, FakeSpotify(), None, None, lambda: COOKIES, YTM)
    pid = db.create_playlist("Mine", tracks=[song(1), song(2, "soundcloud")])
    job = finish(lambda: pl.copy(pid, "youtube"))
    assert job.status == "done" and made == [("Mine", "PRIVATE"), ["1"]] and job.missed == ["Song 2 by Ana"]
    db.add_to_playlist(pid, [song(4)])
    finish(lambda: pl.copy(pid, "youtube"))
    assert made[-1] == ["4"]


def test_copies_need_a_login(world):
    _, sp, pl = world
    sp.can_make_playlists = False
    for to in ("spotify", "youtube", "tidal"):
        with pytest.raises(PlatformError):
            pl.check(to)


# ---- through the app ----
def test_routes(client):
    db = client.app.state.db
    pid = db.create_playlist("Rain", origin="deezer", made_at=MARCH)
    db.add_to_playlist(pid, [song(1)], [MARCH + 60])
    p = client.get("/api/library/summary").json()["playlists"][0]
    assert (p["since"], p["since_kind"], p["platforms"]) == (MARCH, "made", ["deezer"])
    one = client.get(f"/api/playlists/{pid}").json()
    assert one["platform"] == "deezer" and one["tracks"][0]["added_at"] == MARCH + 60
    years = client.get("/api/platforms/timeline").json()["years"]
    assert years[0]["year"] == 2019 and years[0]["songs"] == 1 and years[0]["playlists"][0]["name"] == "Rain" and years[0]["apps"] == {"deezer": 1}
    d = client.get("/api/platforms/dates", params={"id": "yt:1"}).json()
    assert d["playlists"] == [{"id": pid, "name": "Rain", "platform": "Deezer", "added": MARCH + 60}]
    f = client.get(f"/api/platforms/file/{pid}")
    assert "Rain.csv" in f.headers["content-disposition"] and "2019-03-03T00:01:00Z" in f.text
    assert client.get("/api/platforms/file").status_code == 200
    assert client.get("/api/platforms").json()["follow"] == {}
    assert client.post(f"/api/platforms/copies/{pid}/spotify").status_code == 409
    assert client.post("/api/platforms/tidal/follow", json={"who": "x"}).status_code == 400
    assert client.post("/api/platforms/deezer/follow", json={"who": "nope"}).status_code == 400


def test_platform_of():
    assert [platform_of(o) for o in ("spotify-sync", "spotify", "youtube", "odd", None)] == ["spotify", "spotify", "youtube", "pulsar", "pulsar"]
