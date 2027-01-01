"""Your listening stats: counted from the play history."""
import time

from tests.conftest import yt_track


def _play(db, track, when):
    with db.conn() as c:
        c.execute("INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)",
                  (track.id, track.model_dump_json(), when))


def test_stats_count_plays_songs_artists_and_minutes(client):
    db = client.app.state.db
    a = yt_track("a1", "Alpha", "Band A", duration=180)
    b = yt_track("b1", "Beta", "Band B", duration=240)
    mix = yt_track("m1", "Long Mix", "Band A", duration=7200)
    now = time.time()
    for i in range(3):
        _play(db, a, now - 900 + 200 * i)
    _play(db, b, now - 300)
    _play(db, mix, now - 10)
    s = client.get("/api/stats?range=all").json()
    assert (s["plays"], s["songs"], s["artists"]) == (5, 3, 2)
    assert s["minutes"] == round((3 * 180 + 240 + 900) / 60)  # the mix counts as 15 minutes
    assert [t["title"] for t in s["top_tracks"]][:1] == ["Alpha"] and s["top_tracks"][0]["plays"] == 3
    assert "liked" in s["top_tracks"][0]
    assert [(x["name"], x["plays"]) for x in s["top_artists"]] == [("Band A", 4), ("Band B", 1)]


def test_stats_ranges_leave_out_old_plays(client):
    db = client.app.state.db
    old = yt_track("o1", "Old", "Past", duration=100)
    new = yt_track("n1", "New", "Now", duration=100)
    _play(db, old, time.time() - 60 * 86400)
    _play(db, new, time.time())
    month = client.get("/api/stats?range=month").json()
    assert [t["title"] for t in month["top_tracks"]] == ["New"] and month["range"] == "month"
    assert [t["title"] for t in client.get("/api/stats?range=all").json()["top_tracks"]] == ["New", "Old"]  # tie: newest first
    assert client.get("/api/stats?range=nonsense").json()["range"] == "month"


def test_stats_with_no_history(client):
    s = client.get("/api/stats").json()
    assert s["plays"] == 0 and s["top_tracks"] == [] and s["top_artists"] == []
