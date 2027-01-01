"""0.16.0: Recents by playlist, listening stats by week, and private sessions."""
import time
from datetime import datetime

from pulsar.db import Database
from pulsar.routes.library import week_start
from tests.conftest import yt_track
from tests.test_stats import _play

FROM = {"href": "#/liked", "title": "Liked Songs", "kind": "Playlist"}


def play(client, tracks, **more):
    r = client.post("/api/player/play", json={"tracks": [t.model_dump() for t in tracks], **more})
    assert r.status_code == 200, r.text


def recents(client):
    return [(t["title"], t["played_from"]) for t in client.get("/api/history").json()["tracks"]]


def test_plays_remember_what_they_were_played_from(client):
    a, b, c = (yt_track(x * 11, x.upper(), "Band") for x in "abc")
    play(client, [a, b], source=FROM)
    client.post("/api/player/next-up", json={"tracks": [c.model_dump()]})
    client.post("/api/player/next")  # the one added by hand didn't come from the playlist
    client.post("/api/player/next")
    assert recents(client) == [("B", FROM), ("C", None), ("A", FROM)]
    play(client, [c])
    assert recents(client)[0] == ("C", None)


def test_undoing_a_play_brings_back_where_the_queue_came_from(client):
    old = [yt_track(f"{i:011d}", f"Old {i}", "Band") for i in range(20)]
    play(client, old, source=FROM)
    r = client.post("/api/player/play", json={"tracks": [yt_track("n" * 11, "New", "X").model_dump()]}).json()
    assert r["undo"]
    p = client.app.state.player
    assert p.played_from(old[3]) is None
    assert client.post(f"/api/undo/{r['undo']}").status_code == 200
    assert p.played_from(old[3]) == FROM


def test_a_source_must_be_a_page_in_pulsar(client):
    t = [yt_track("a" * 11, "A", "Band").model_dump()]
    for href in ("javascript:alert(1)", "https://example.com"):
        assert client.post("/api/player/play", json={"tracks": t, "source": {"href": href, "title": "x"}}).status_code == 422


def test_a_private_session_leaves_no_trace(client):
    a, b = yt_track("a" * 11, "A", "Band"), yt_track("b" * 11, "B", "Band")
    assert client.post("/api/player/private", json={"on": True}).json()["private"] is True
    play(client, [a])
    assert recents(client) == [] and client.get("/api/player").json()["private"] is True
    client.post("/api/player/private", json={"on": False})
    play(client, [b])
    assert [t for t, _ in recents(client)] == ["B"]


def test_weeks_start_on_monday():
    for back in (0, 1, 30):
        d = datetime.fromtimestamp(week_start(back))
        assert (d.weekday(), d.hour, d.minute) == (0, 0, 0)
    assert week_start(0) <= time.time() < week_start(-1)


def test_week_stats(client):
    db = client.app.state.db
    a, b = yt_track("a1", "Alpha", "Band A", duration=600), yt_track("b1", "Beta", "Band B", duration=300)
    last, this = week_start(1), week_start(0)
    _play(db, a, last)           # the first second of last week
    _play(db, b, this - 60)      # and its last minute
    _play(db, a, this)
    now = client.get("/api/stats/week").json()
    assert (now["plays"], now["minutes"], now["start"], now["end"]) == (1, 10, this, week_start(-1))
    assert [w["minutes"] for w in now["weeks"]] == [0] * 6 + [15, 10]
    assert now["new_tracks"] == []  # Alpha was played the week before too
    before = client.get("/api/stats/week?back=1").json()
    assert (before["plays"], before["minutes"], before["end"]) == (2, 15, this)
    assert [t["title"] for t in before["new_tracks"]] == ["Beta", "Alpha"]
    assert client.get("/api/stats/week?back=-1").status_code == 422


def test_history_from_before_the_update_still_works(tmp_path):
    db = Database(tmp_path / "p.db")
    with db.conn() as c:
        c.execute("ALTER TABLE history DROP COLUMN source")
        c.execute("PRAGMA user_version = 6")
    _play(db, yt_track("a1", "Alpha", "Band A"), time.time())
    again = Database(tmp_path / "p.db")
    assert [(t.title, source) for _, t, source in again.history()] == [("Alpha", None)]
