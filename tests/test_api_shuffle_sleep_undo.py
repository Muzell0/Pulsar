"""Shuffle switch, sleep timer, Undo and library search over HTTP (needs FastAPI)."""
from fastapi.testclient import TestClient

from pulsar.app import create_app
from tests.conftest import FakeSoundCloud, yt_track


def _tracks(client, q="x"):
    return [{k: v for k, v in t.items() if k not in ("liked", "downloaded")}
            for t in client.get(f"/api/search?q={q}").json()["tracks"]]


def _titles(client):
    return [t["title"] for t in client.get("/api/player").json()["queue"]]


def test_shuffle_switch_over_http_and_remembered(client, settings, fake_yt):
    many = [yt_track(f"q{i}", f"Q{i}").model_dump() for i in range(12)]
    client.post("/api/player/play", json={"tracks": many, "start": 0})
    r = client.post("/api/player/shuffle", json={"on": True}).json()
    assert r["ok"] and r["shuffle"] is True
    s = client.get("/api/player").json()
    assert s["shuffle"] is True and s["current"]["title"] == "Q0"
    assert sorted(_titles(client)) == sorted(f"Q{i}" for i in range(12))
    # a fresh start of Pulsar remembers shuffle is on
    app2 = create_app(settings, youtube=fake_yt, soundcloud=FakeSoundCloud(), scan_on_start=False)
    with TestClient(app2) as c2:
        assert c2.get("/api/player").json()["shuffle"] is True
    assert client.post("/api/player/shuffle", json={"on": False}).json()["shuffle"] is False
    assert _titles(client) == [f"Q{i}" for i in range(12)]
    # no body: the old one-off "shuffle what's next" still works and leaves the switch off
    assert client.post("/api/player/shuffle").json()["shuffle"] is False


def test_play_from_the_top_with_shuffle_button(client):
    many = [yt_track(f"q{i}", f"Q{i}").model_dump() for i in range(5)]
    client.post("/api/player/play", json={"tracks": many, "start": None, "shuffle": True})
    s = client.get("/api/player").json()
    assert s["shuffle"] is True and s["index"] == 0 and len(s["queue"]) == 5


def test_sleep_timer_over_http(client):
    client.post("/api/player/play", json={"tracks": _tracks(client)})
    r = client.post("/api/player/sleep", json={"minutes": 30}).json()
    assert r["sleep"]["end_of_song"] is False and 1795 < r["sleep"]["remaining"] <= 1800
    assert client.get("/api/player").json()["sleep"]["remaining"] > 1790
    assert client.post("/api/player/sleep", json={"end_of_song": True}).json()["sleep"]["end_of_song"] is True
    assert client.post("/api/player/sleep", json={}).json()["sleep"] is None
    assert client.get("/api/player").json()["sleep"] is None
    assert client.post("/api/player/sleep", json={"minutes": 0}).status_code == 400
    assert client.post("/api/player/sleep", json={"minutes": 100000}).status_code == 400


def test_undo_queue_remove_and_clear(client):
    client.post("/api/player/play", json={"tracks": _tracks(client), "start": 0})
    token = client.post("/api/player/remove", json={"index": 2}).json()["undo"]
    assert _titles(client) == ["x 0", "x 1"]
    assert client.post(f"/api/undo/{token}").status_code == 200
    assert _titles(client) == ["x 0", "x 1", "x 2"]
    assert client.post(f"/api/undo/{token}").status_code == 410  # each Undo works once
    token = client.post("/api/player/clear").json()["undo"]
    assert _titles(client) == ["x 0"]
    client.post(f"/api/undo/{token}")
    assert _titles(client) == ["x 0", "x 1", "x 2"]
    assert client.post("/api/undo/made-up").status_code == 410


def test_undo_clear_refused_after_queue_moved_on(client):
    client.post("/api/player/play", json={"tracks": _tracks(client), "start": 0})
    token = client.post("/api/player/clear").json()["undo"]
    client.post("/api/player/play", json={"tracks": _tracks(client, "other")})
    assert client.post(f"/api/undo/{token}").status_code == 409


def test_undo_unlike_keeps_the_date(client):
    t = _tracks(client, "lofi")[0]
    client.put("/api/likes", json=t)
    before = client.get("/api/likes").json()["tracks"][0]["added_at"]
    token = client.request("DELETE", f"/api/likes/{t['id']}", json=t).json()["undo"]
    assert client.get("/api/likes").json()["tracks"] == []
    client.post(f"/api/undo/{token}")
    after = client.get("/api/likes").json()["tracks"]
    assert [x["id"] for x in after] == [t["id"]] and after[0]["added_at"] == before
    assert client.request("DELETE", "/api/likes/yt:neverliked").json()["undo"] is None


def test_undo_remove_from_playlist(client):
    pid = client.post("/api/playlists", json={"name": "Mix"}).json()["id"]
    client.post(f"/api/playlists/{pid}/tracks", json={"tracks": [yt_track(f"t{i}", f"Song {i}").model_dump() for i in range(3)]})
    token = client.post(f"/api/playlists/{pid}/remove", json={"index": 0}).json()["undo"]
    client.post(f"/api/undo/{token}")
    assert [t["title"] for t in client.get(f"/api/playlists/{pid}").json()["tracks"]] == ["Song 0", "Song 1", "Song 2"]


def test_library_search_comes_from_your_own_songs(client):
    hits = client.get("/api/library/search?q=wind").json()["tracks"]
    assert [h["title"] for h in hits] == ["Second Wind"] and hits[0]["where"] == "Local files"
    t = _tracks(client, "lofi")[0]
    client.put("/api/likes", json=t)
    hits = client.get("/api/library/search?q=LOFI").json()["tracks"]
    assert [h["id"] for h in hits] == [t["id"]] and hits[0]["where"] == "Liked Songs" and hits[0]["liked"] is True
    assert client.get("/api/library/search?q=zzz").json()["tracks"] == []
    assert client.get("/api/library/search?q=").status_code == 422
