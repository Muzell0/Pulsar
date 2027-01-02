"""The % next to each song: stars, or else plays against skips, with a like counting as three plays."""
import time

from tests.conftest import yt_track


def play(db, track, at):
    with db.conn() as c:
        c.execute("INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)", (track.id, track.model_dump_json(), at))


def test_percents(client):
    db = client.app.state.db
    a, b, liked, starred, never = (yt_track(x * 11, x.upper(), "Band") for x in "abcde")
    now = time.time() - 10000
    for i in range(3):  # A plays through, B is skipped after 5 seconds, every time
        play(db, b, now + i * 400)
        play(db, a, now + i * 400 + 5)
    db.add_like(liked) if hasattr(db, "add_like") else client.put("/api/likes", json=liked.model_dump())
    assert client.put("/api/songs", json={"track": starred.model_dump(), "stars": 4.5, "note": ""}).status_code == 200
    got = client.get("/api/percents").json()
    assert got == {a.id: 80, b.id: 20, liked.id: 80, starred.id: 90}
    assert never.id not in got


def test_a_like_lifts_it_and_stars_decide(client):
    db, a = client.app.state.db, yt_track("a" * 11, "A", "Band")
    play(db, a, time.time() - 5000)
    one = db.percents()[a.id]
    client.put("/api/likes", json=a.model_dump())
    assert one == 67 and db.percents()[a.id] == 83
    client.put("/api/songs", json={"track": a.model_dump(), "stars": 1, "note": ""})
    assert db.percents()[a.id] == 20


def test_a_long_history_is_quick(client):
    db, a = client.app.state.db, yt_track("a" * 11, "A", "Band")
    with db.conn() as c:
        c.executemany("INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)", ((f"yt:{i % 4000}", a.model_dump_json(), i * 200.0) for i in range(60000)))
    start = time.perf_counter()
    assert len(db.percents()) == 4000
    assert time.perf_counter() - start < 2
