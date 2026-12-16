"""Save the queue as a playlist."""


from tests.conftest import yt_track


def _tracks(client):
    return [yt_track(f"sq{i}", f"Song {i}").model_dump() for i in range(4)]


def test_save_queue_makes_a_playlist_in_play_order(client):
    tracks = _tracks(client)
    client.post("/api/player/play", json={"tracks": tracks, "start": 1})
    r = client.post("/api/player/save-queue", json={"name": "Late night"}).json()
    assert r["name"] == "Late night" and r["count"] == len(tracks)
    pl = client.get(f"/api/playlists/{r['id']}").json()
    assert [t["id"] for t in pl["tracks"]] == [t["id"] for t in tracks]
    assert any(p["id"] == r["id"] for p in client.get("/api/playlists").json()["playlists"])


def test_save_queue_upcoming_skips_played_songs_and_duplicates(client):
    tracks = _tracks(client)
    client.post("/api/player/play", json={"tracks": tracks + [tracks[2]], "start": 1})
    r = client.post("/api/player/save-queue", json={"name": "Rest", "upcoming": True}).json()
    pl = client.get(f"/api/playlists/{r['id']}").json()
    assert [t["id"] for t in pl["tracks"]] == [t["id"] for t in tracks[1:]]


def test_save_queue_names_itself_and_refuses_an_empty_queue(client):
    assert client.post("/api/player/save-queue", json={}).status_code == 400
    client.post("/api/player/play", json={"tracks": _tracks(client)[:1]})
    r = client.post("/api/player/save-queue").json()
    assert r["name"].startswith("Queue, ") and r["count"] == 1
