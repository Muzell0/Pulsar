"""0.18's library: tags, stars, notes, covers, a playlist's older days and the trash."""
import time

import pytest

from pulsar import keep
from pulsar.routes.library import TracksIn  # noqa: F401
from pulsar.songs import clean_tag
from tests.conftest import yt_track

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40


def new(client, n=3, name="Mix"):
    r = client.post("/api/playlists", json={"name": name, "tracks": [yt_track(f"t{i}").model_dump() for i in range(n)]})
    return r.json()["id"]


def age(client, pid, days):
    with client.app.state.db.conn() as c:
        c.execute("UPDATE playlists SET updated_at = updated_at - ?, songs_at = songs_at - ? WHERE id = ?", (days * 86400, days * 86400, pid))


short = lambda tracks: [t["id"].rstrip("x") for t in tracks]  # noqa: E731
ids = lambda client, pid: short(client.get(f"/api/playlists/{pid}").json()["tracks"])  # noqa: E731


def test_a_playlists_days(client):
    pid = new(client)
    client.post(f"/api/playlists/{pid}/remove", json={"index": 0})
    assert [d["now"] for d in client.get(f"/api/playlists/{pid}/history").json()["days"]] == [True]  # all in one day
    age(client, pid, 5)
    client.post(f"/api/playlists/{pid}/tracks", json={"tracks": [yt_track("new", "Fresh").model_dump()]})
    client.post(f"/api/playlists/{pid}/remove", json={"index": 0})
    h = client.get(f"/api/playlists/{pid}/history").json()
    now, old = h["days"]
    assert h["editable"] and now["change"]["added"] == 1 and now["change"]["removed"] == 1 and old["count"] == 2
    assert "Fresh" in now["change"]["added_names"][0]
    day = old["day"]
    assert short(client.get(f"/api/playlists/{pid}/history/{day}").json()["tracks"]) == ["yt:t1", "yt:t2"]
    r = client.post(f"/api/playlists/{pid}/history/{day}").json()
    assert ids(client, pid) == ["yt:t1", "yt:t2"]
    client.post(f"/api/undo/{r['undo']}")
    assert ids(client, pid) == ["yt:t2", "yt:new"]
    assert client.post(f"/api/playlists/{pid}/history/2001-01-01").status_code == 404
    client.app.state.db.set_playlist_origin(pid, "spotify-sync")
    assert client.post(f"/api/playlists/{pid}/history/{day}").status_code == 409


def test_the_trash(client):
    pid = new(client, name="Keep me")
    client.put("/api/library/pin", json={"item": f"playlist:{pid}", "pinned": True})
    client.delete(f"/api/playlists/{pid}")
    t = client.get("/api/trash").json()["playlists"]
    assert [(p["name"], p["count"], p["days_left"]) for p in t] == [("Keep me", 3, 30)]
    assert client.post(f"/api/trash/{pid}").json() == {"name": "Keep me"}
    assert len(ids(client, pid)) == 3 and client.get("/api/trash").json()["playlists"] == []
    s = client.get("/api/library/summary").json()
    assert s["meta"][f"playlist:{pid}"]["pinned_at"]
    db = client.app.state.db
    with db.conn() as c:
        assert not c.execute("SELECT 1 FROM sync_gone WHERE id = ?", (pid,)).fetchone()
    client.delete(f"/api/playlists/{pid}")
    with db.conn() as c:
        c.execute("UPDATE trash SET deleted_at = ?", (time.time() - 31 * 86400,))
    assert client.get("/api/trash").json()["playlists"] == [] and client.post(f"/api/trash/{pid}").status_code == 404


def test_covers(client, tmp_path):
    pid = new(client)
    url = client.post(f"/api/playlists/{pid}/cover", files={"file": ("a.png", PNG)}).json()["cover"]
    assert client.get(url).content == PNG
    p = client.get(f"/api/playlists/{pid}").json()
    assert p["image"] == p["cover"] == url
    assert client.post(f"/api/playlists/{pid}/cover", files={"file": ("a.svg", b"<svg onload=1>")}).status_code == 400
    assert client.get("/api/playlist-cover/..%2Fpulsar.db").status_code == 404
    client.put(f"/api/playlists/{pid}/cover", json={"track": {**yt_track("x").model_dump(), "cover": "https://i.ytimg.com/x.jpg"}})
    assert client.get(f"/api/playlists/{pid}").json()["image"] == "https://i.ytimg.com/x.jpg"
    client.put(f"/api/playlists/{pid}/cover", json={})
    assert client.get(f"/api/playlists/{pid}").json()["image"] is None


def test_tags_stars_and_notes(client):
    a, b = yt_track("a", "A song").model_dump(), yt_track("b", "B song").model_dump()
    r = client.post("/api/tags", json={"tracks": [a, b], "add": ["  #Late  Night ", ""]}).json()
    assert r["tags"] == [{"tag": "late night", "count": 2}]
    client.post("/api/tags", json={"tracks": [b], "add": ["aux"], "remove": ["late night"]})
    client.put("/api/songs", json={"track": a, "stars": 4.5, "note": "Sam showed me this"})
    assert short(client.get("/api/marks/tag", params={"tag": "aux"}).json()["tracks"]) == ["yt:b"]
    rated = client.get("/api/marks/rated").json()["tracks"]
    assert rated[0]["stars"] == 4.5 and rated[0]["tags"] == ["late night"]
    assert client.get("/api/marks").json() == {"tags": [{"tag": "aux", "count": 1}, {"tag": "late night", "count": 1}], "rated": 1, "notes": 1}
    assert client.patch("/api/tags/aux", json={"name": "late night"}).json()["tag"] == "late night"  # joins the other one
    assert client.get("/api/marks").json()["tags"] == [{"tag": "late night", "count": 2}]
    client.patch("/api/tags/late night", json={"name": None})
    assert client.get("/api/marks").json()["tags"] == []
    year = client.get("/api/platforms/timeline").json()["years"][0]
    assert year["notes"][0]["note"] == "Sam showed me this"


def test_clean_tag():
    assert clean_tag("#Gym  Day") == "gym day" and clean_tag(" # ") == ""


def test_a_synced_delete_goes_to_the_trash_too(client, tmp_path):
    from pulsar.sync import merge
    pid = new(client)
    db = client.app.state.db
    merge(db, tmp_path, {"version": 1, "instance": "other", "gone": [{"kind": "playlist", "id": pid, "at": time.time() + 5}]})
    assert db.playlist(pid) is None and keep.trash(db)[0]["id"] == pid


@pytest.mark.parametrize("data,kind", [(b"\xff\xd8\xff\xe0", "jpg"), (b"RIFF1234WEBPVP8", "webp"), (b"GIF89a", "gif"), (b"<html>", None)])
def test_picture_kind(data, kind):
    assert keep.picture_kind(data) == kind


def test_a_new_name_doesnt_hide_yesterdays_songs(client):
    pid = new(client)
    age(client, pid, 5)
    client.patch(f"/api/playlists/{pid}", json={"name": "Renamed"})
    db = client.app.state.db
    keep.set_cover(db, pid, None)
    db.move_playlist(pid, None)
    client.post(f"/api/playlists/{pid}/remove", json={"index": 0})
    days = client.get(f"/api/playlists/{pid}/history").json()["days"]
    assert [d["count"] for d in days] == [2, 3]


def test_the_trash_keeps_a_playlists_older_days(client):
    pid = new(client)
    age(client, pid, 5)
    client.post(f"/api/playlists/{pid}/remove", json={"index": 0})
    client.delete(f"/api/playlists/{pid}")
    client.post(f"/api/trash/{pid}")
    assert [d["count"] for d in client.get(f"/api/playlists/{pid}/history").json()["days"]] == [2, 3]
