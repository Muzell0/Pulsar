"""The queue after a restart (pulsar/leftoff.py), and queues that end on purpose when they're put aside."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from pulsar import leftoff
from pulsar.app import create_app
from pulsar.player import Player
from tests.conftest import FakeSoundCloud, yt_track

ME = {"x-pulsar-client": "pc"}


@pytest.fixture
def opened(settings, fake_yt):
    """Opens Pulsar on the same library, as often as you like."""
    def go():
        app = create_app(settings, youtube=fake_yt, soundcloud=FakeSoundCloud(), scan_on_start=False)
        app.state.player.autoplay = False
        return TestClient(app)
    return go


def until(what, secs=5):
    end = time.time() + secs
    while not what() and time.time() < end:
        time.sleep(0.01)
    assert what()


def play(c, names, **more):
    r = c.post("/api/player/play", json={"tracks": [yt_track(n, n).model_dump() for n in names], **more}, headers=ME)
    assert r.status_code == 200, r.text


def ready(c):
    p = c.app.state.player
    until(lambda: c.app.state.left_off._ready)
    if "pc" not in p.clients:
        p.connect("pc", "PC", True)
    return p


def test_a_restart_brings_both_queues_back_paused(opened):
    with opened() as c:
        p = ready(c)
        play(c, ["a", "b", "c"], start=1, at=30, source={"href": "#/playlist/x", "title": "Mine", "kind": "Playlist"})
        c.post("/api/player/queues/swap")
        play(c, ["k", "l"], start=1, at=61)
    with opened() as c:
        p = ready(c)
        until(lambda: p.queue)
        assert [t.title for t in p.queue] == ["k", "l"] and p.current.title == "l" and not p.playing and 61 <= p.position < 64
        assert c.get("/api/player").json()["other_queue"]["song"] == "b"
        c.post("/api/player/queues/swap")
        assert p.current.title == "b" and 30 <= p.position < 33 and p.played_from(p.current)["title"] == "Mine"
        c.post("/api/player/resume", headers=ME)
        assert p.playing


def test_the_queue_is_written_while_pulsar_runs(opened, monkeypatch, settings):
    monkeypatch.setattr(leftoff, "SOON", 0.02)
    songs, spot = settings.data_dir / leftoff.SONGS, settings.data_dir / leftoff.SPOT
    with opened() as c:
        p = ready(c)
        play(c, ["a", "b", "c"])
        until(lambda: songs.exists() and spot.exists() and json.loads(spot.read_text())["index"] == 0)
        was = songs.stat().st_mtime_ns
        c.post("/api/player/next")
        until(lambda: json.loads(spot.read_text())["index"] == 1)
        assert songs.stat().st_mtime_ns == was  # only the small file changed
        assert c.app.state.left_off.read()["index"] == 1
        c.post("/api/player/pause")  # or the spot in the song moves on meanwhile
        c.app.state.left_off.flush()
        p.set_volume(0.2)
        assert c.app.state.left_off._job() is None  # the volume isn't part of it


def test_a_private_session_leaves_nothing_on_disk(opened, settings):
    with opened() as c:
        ready(c)
        play(c, ["open"])
        c.app.state.left_off.flush()
        c.post("/api/player/private", json={"on": True})
        play(c, ["hidden", "hush"])
        c.app.state.left_off.flush()
        c.post("/api/player/private", json={"on": False})
        c.post("/api/player/queues/swap")  # still not written once it's put aside
        play(c, ["after"])
    kept = (settings.data_dir / leftoff.SONGS).read_text()
    assert "hidden" not in kept and "after" in kept


def test_a_broken_file_is_an_empty_queue(opened, settings):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    for bad in ("{", "[]", '{"queue": [{}], "keys": [], "index": 4, "position": 0, "stamp": 1}'):
        (settings.data_dir / leftoff.SONGS).write_text(bad)
        with opened() as c:
            p = ready(c)
            assert p.queue == []
            play(c, ["a"])


def test_what_you_play_first_wins_from_the_old_queue(opened):
    with opened() as c:
        ready(c)
        play(c, ["old"])
    with opened() as c:
        play(c, ["new"])
        p = ready(c)
        assert [t.title for t in p.queue] == ["new"]


def test_each_profile_has_its_own_queue(opened):
    with opened() as c:
        ready(c)
        pid = c.post("/api/profiles", json={"name": "Guest"}).json()["id"]
        play(c, ["mine"])
        assert c.post("/api/profiles/switch", json={"id": pid}).status_code == 200
        play(c, ["theirs"])
    with opened() as c:
        p = ready(c)
        until(lambda: p.queue)
        assert p.current.title == "theirs"
        c.post("/api/profiles/switch", json={"id": "me"})
        assert p.current.title == "mine"


def test_a_timer_goes_with_its_own_queue():
    p = Player()
    p.connect("pc", "PC")
    old = [yt_track(f"o{i}", f"O{i}") for i in range(6)]
    p.play(old, requester="pc")
    before = p.replace_snapshot([yt_track("t", "T")])
    p.play([yt_track("t", "T")], requester="pc", finish="timer")
    p.unreplace(before)
    assert p.finish is None  # no bell at the end of the queue you went back to
    p.play([yt_track("t", "T")], requester="pc", finish="timer")
    p.set_once()
    p.swap_queues("pc")
    assert p.finish is None and p.once is None
    p.swap_queues("pc")
    assert p.finish == "timer" and p.once == p.current.id
    p.unclear(p.clear())
    assert p.finish == "timer"
