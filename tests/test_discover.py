"""0.14.0: mixes, autoplay, smart shuffle, suggestions, genres, history, duplicates, and the
page files that must never be shown stale after an update."""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

import pytest

from pulsar.db import Database
from pulsar.mixes import DAY, Mixes, spread
from pulsar.player import Player
from pulsar.sources.youtube import SourceError
from tests.conftest import yt_track

WEB = Path(__file__).resolve().parents[1] / "pulsar" / "web"


def songs(prefix, n, artist="Artist"):
    return [yt_track(f"{prefix}{i}", f"{prefix} {i}", artist) for i in range(n)]


# ---------- stale pages ----------

def test_page_files_are_always_checked(client):
    for path in ("/", "/js/views.js", "/styles.css"):
        r = client.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", path
    tag = client.get("/js/views.js").headers["etag"]
    again = client.get("/js/views.js", headers={"If-None-Match": tag})
    assert again.status_code == 304 and again.headers["cache-control"] == "no-cache"


def test_service_worker_lists_every_script():
    sw = (WEB / "sw.js").read_text()
    listed = set(re.findall(r'"(js/[\w-]+\.js)"', sw))
    assert listed == {f"js/{p.name}" for p in (WEB / "js").glob("*.js")}


def test_update_reload_never_waits_on_itself():
    """Awaiting navigate() while activating froze the window: the page waits for the worker."""
    sw = (WEB / "sw.js").read_text()
    assert "c.navigate(" in sw and "await c.navigate(" not in sw


# ---------- the player ----------

@pytest.fixture
def p():
    player = Player()
    player.connect("pc", "PC")
    player.output = "pc"
    return player


def test_autoplay_asks_once_on_the_last_song(p):
    asked = []
    p.on_autoplay = asked.append
    a = songs("a", 3)
    p.play(a, 0, "pc")
    assert asked == []
    p.next(); p.next()
    assert len(asked) == 1
    p.pause(); p.resume("pc")
    assert len(asked) == 1
    assert p.extend_auto(songs("sim", 3) + [a[0]], asked[0])
    assert [t.title for t in p.queue[3:]] == ["sim 0", "sim 1", "sim 2"]  # a repeat is left out
    assert set(p.snapshot()["suggested"].values()) == {"auto"}


def test_what_you_add_plays_before_autoplay(p):
    a = songs("a", 1)
    p.play(a, 0, "pc")
    p.extend_auto(songs("sim", 3), p._play_gen)
    p.add(songs("mine", 2))
    assert [t.title for t in p.queue] == ["a 0", "mine 0", "mine 1", "sim 0", "sim 1", "sim 2"]
    p.set_autoplay(False)
    assert [t.title for t in p.queue] == ["a 0", "mine 0", "mine 1"]


def test_autoplay_answers_that_come_too_late_are_dropped(p):
    p.play(songs("a", 1), 0, "pc")
    old = p._play_gen
    p.play(songs("b", 1), 0, "pc")
    assert not p.extend_auto(songs("sim", 3), old) and len(p.queue) == 1
    p.set_repeat("all")
    assert not p.extend_auto(songs("sim", 3), p._play_gen)


def test_smart_shuffle_mixes_in_and_comes_back_out(p):
    asked = []
    p.on_smart = asked.append
    a = songs("a", 12)
    p.play(a, 0, "pc")
    p.set_smart_shuffle(True)
    assert p.shuffle and p.snapshot()["smart_shuffle"] and asked == [p._play_gen]
    assert p.mix_in(songs("sim", 3), asked[0]) == 3
    assert [i for i, t in enumerate(p.queue) if t.title.startswith("sim")] == [4, 8, 12]
    p.set_shuffle(False)
    assert [t.id for t in p.queue] == [t.id for t in a] and not p.smart


def test_smart_shuffle_and_autoplay_routes(client):
    ts = [t.model_dump() for t in songs("a", 8)]
    client.post("/api/player/play", json={"tracks": ts, "start": 0})
    r = client.post("/api/player/shuffle", json={"on": True, "smart": True}).json()
    assert r["shuffle"] and r["smart_shuffle"]
    r = client.post("/api/player/shuffle", json={"on": False}).json()
    assert not r["shuffle"] and not r["smart_shuffle"]
    assert client.post("/api/player/autoplay", json={"on": True}).json()["autoplay"] is True
    assert client.app.state.player.autoplay


# ---------- mixes ----------

class Tube:
    def __init__(self, broken=False):
        self.calls, self.broken = 0, broken

    async def radio(self, track_id, limit=25):
        self.calls += 1
        if self.broken:
            raise SourceError("offline")
        return [yt_track(f"n{self.calls}x{i}", f"New {self.calls} {i}", f"New artist {i}") for i in range(20)]


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "m.db")
    now = time.time()
    with d.conn() as c:
        def play(t, at):
            c.execute("INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)", (t.id, t.model_dump_json(), at))
        for i, t in enumerate(songs("hot", 8, "Hot band")):
            for n in range(3):
                play(t, now - (n + 1) * DAY - 200 * i)
        for i, t in enumerate(songs("old", 8, "Old band")):
            for n in range(2):
                play(t, now - (100 + n) * DAY - 200 * i)
    return d


def test_mixes_from_history_work_offline(db, tmp_path):
    m = Mixes(db, Tube(broken=True), tmp_path)
    got = {x["id"]: x for x in asyncio.run(m.all())}
    assert {t.artists[0] for t in got["on-repeat"]["tracks"]} == {"Hot band"}
    assert {t.artists[0] for t in got["throwbacks"]["tracks"]} == {"Old band"}
    assert "daily-1" not in got
    calls = m.youtube.calls
    asyncio.run(m.all())
    assert m.youtube.calls == calls  # didn't ask again right away


def test_daily_mixes_are_built_once_a_day(db, tmp_path):
    m = Mixes(db, Tube(), tmp_path)
    got = {x["id"]: x for x in asyncio.run(m.all())}
    names = {t.artists[0] for t in got["daily-1"]["tracks"]}
    assert "Hot band" in names and any(n.startswith("New artist") for n in names)
    assert not {t.artists[0] for t in got["fresh-finds"]["tracks"]} & {"Hot band", "Old band"}
    calls = m.youtube.calls
    asyncio.run(Mixes(db, m.youtube, tmp_path).all())  # after a restart too
    assert m.youtube.calls == calls
    saved = json.loads((tmp_path / "mixes.json").read_text())
    saved["day"] = "2000-01-01"
    (tmp_path / "mixes.json").write_text(json.dumps(saved))
    asyncio.run(m.all())
    assert m.youtube.calls > calls


def test_spread_keeps_one_artist_apart():
    out = spread(songs("a", 3, "A") + songs("b", 3, "B"))
    assert all(x.artists != y.artists for x, y in zip(out, out[1:]))


def test_no_mixes_without_history(client):
    assert client.get("/api/mixes").json() == {"mixes": []}
    assert client.get("/api/mixes/daily-1").status_code == 404


# ---------- playlists, genres, history ----------

def test_suggestions_leave_out_what_you_have(client):
    r0 = yt_track("r0", "Radio 0")
    pid = client.post("/api/playlists", json={"name": "P", "tracks": [yt_track("a", "A").model_dump(), r0.model_dump()]}).json()["id"]
    titles = [t["title"] for t in client.get(f"/api/playlists/{pid}/suggestions").json()["tracks"]]
    assert titles == ["Radio 1", "Radio 2"]


def test_adding_a_song_twice_asks_first(client):
    a, b = (yt_track(x, x).model_dump() for x in "ab")
    pid = client.post("/api/playlists", json={"name": "P", "tracks": [a]}).json()["id"]
    url = f"/api/playlists/{pid}/tracks"
    assert client.post(url, json={"tracks": [a, b], "duplicates": "ask"}).json() == {"added": 0, "duplicates": 1}
    assert client.post(url, json={"tracks": [a, b], "duplicates": "skip"}).json()["added"] == 1
    assert client.post(url, json={"tracks": [a]}).json()["added"] == 1  # older apps, Stella: as before
    assert len(client.get(f"/api/playlists/{pid}").json()["tracks"]) == 3


def test_genres(client):
    assert client.get("/api/browse").json()["sections"][0]["items"][0]["title"] == "Rock"
    assert client.get("/api/browse/rock1").json()["playlists"][0]["title"] == "Rock hits"


def test_genre_page_skips_what_it_cannot_open():
    from pulsar.sources.youtube import genre_cards

    def item(title, browse=None, sub="Playlist"):
        nav = {"browseEndpoint": {"browseId": browse}} if browse else {"watchEndpoint": {"videoId": "x"}}
        return {"musicTwoRowItemRenderer": {"title": {"runs": [{"text": title}]}, "subtitle": {"runs": [{"text": sub}]},
                                            "navigationEndpoint": nav}}
    page = {"contents": [{"gridRenderer": {"items": [item("Hits", "VLRD1"), item("A song")]}},
                         {"musicCarouselShelfRenderer": {"contents": [item("LP", "MPRE1", "Album"), item("Hits", "VLRD1"), {"odd": None}]}}]}
    assert [(c["type"], c["id"], c["title"]) for c in genre_cards(page)] == [("playlist", "RD1", "Hits"), ("album", "MPRE1", "LP")]


def test_history_pages(client):
    db = client.app.state.db
    for t in songs("h", 5):
        db.add_history(t)
        time.sleep(0.002)
    one = client.get("/api/history?limit=3").json()
    two = client.get("/api/history", params={"limit": 3, "before": one["next"]}).json()
    assert [t["title"] for t in one["tracks"] + two["tracks"]] == [f"h {i}" for i in (4, 3, 2, 1, 0)]
    assert two["next"] is None


def test_weekly_discovery_fills_up_and_says_how_many(db, tmp_path):
    class Few(Tube):
        async def radio(self, track_id, limit=25):
            self.calls += 1
            return [yt_track(f"n{self.calls}x{i}", f"New {self.calls} {i}", f"New artist {self.calls} {i}") for i in range(self.each)]
    yt = Few()
    yt.each = 4
    m = Mixes(db, yt, tmp_path)
    got = next(x for x in asyncio.run(m.all()) if x["id"] == "fresh-finds")
    assert len(got["tracks"]) == 30 and got["description"].startswith("30 songs")
    yt.each = 1
    (tmp_path / "mixes.json").unlink()
    got = next(x for x in asyncio.run(Mixes(db, yt, tmp_path).all()) if x["id"] == "fresh-finds")
    assert got["description"].startswith(f"{len(got['tracks'])} songs") and len(got["tracks"]) < 30


def test_weekly_discovery_waits_before_it_looks_again(db, tmp_path):
    class Same(Tube):
        async def radio(self, track_id, limit=25):
            self.calls += 1
            return [yt_track("one", "One", "New")]
    m = Mixes(db, Same(), tmp_path)
    asyncio.run(m.all())
    calls = m.youtube.calls
    asyncio.run(m.all())
    assert m.youtube.calls == calls
