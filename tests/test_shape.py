"""Headings, playlists inside playlists, corrected details, genres, and where a song goes."""
import json
import shutil
import subprocess

import pytest

from pulsar import shape
from pulsar.db import song_key
from pulsar.sources import local
from tests.conftest import yt_track


def _list(client, name, n, start=0, artist="Artist"):
    return client.app.state.db.create_playlist(name, tracks=[yt_track(f"{name[:3]}{i}", f"{name} {i}", artist) for i in range(start, start + n)])


def _look(client, pid):
    p = client.get(f"/api/playlists/{pid}").json()
    return [(r["name"], [t["title"] for t in p["tracks"][r["start"]:r["start"] + r["count"]]]) for r in p["sections"]]


def test_sections(client):
    pid = _list(client, "S", 6)
    new = lambda i, name: client.post(f"/api/playlists/{pid}/sections", json={"index": i, "name": name}).json()["id"]  # noqa: E731
    warm, cool = new(0, "Warm up"), new(4, "Cool down")
    assert _look(client, pid) == [("Warm up", ["S 0", "S 1", "S 2", "S 3"]), ("Cool down", ["S 4", "S 5"])]
    client.app.state.db.add_to_playlist(pid, [yt_track("new", "New")])
    assert _look(client, pid)[1] == ("Cool down", ["S 4", "S 5", "New"])
    client.post(f"/api/playlists/{pid}/move", json={"src": 0, "dst": 4})  # dropped in front of S 5
    assert _look(client, pid) == [("Warm up", ["S 1", "S 2", "S 3"]), ("Cool down", ["S 4", "S 0", "S 5", "New"])]
    client.post(f"/api/playlists/{pid}/move", json={"src": 6, "dst": 0})
    assert _look(client, pid)[0] == ("Warm up", ["New", "S 1", "S 2", "S 3"])
    assert client.post(f"/api/playlists/{pid}/sections/{cool}/move", json={"by": -1}).json()["moved"]
    assert _look(client, pid) == [("Cool down", ["S 4", "S 0", "S 5"]), ("Warm up", ["New", "S 1", "S 2", "S 3"])]
    assert not client.post(f"/api/playlists/{pid}/sections/{cool}/move", json={"by": -1}).json()["moved"]
    client.patch(f"/api/playlists/{pid}/sections/{warm}", json={"folded": True, "name": "Go"})
    assert client.get(f"/api/playlists/{pid}").json()["sections"][1]["folded"]
    undo = client.delete(f"/api/playlists/{pid}/sections/{warm}").json()["undo"]
    assert [n for n, _ in _look(client, pid)] == ["Cool down"]
    client.post(f"/api/undo/{undo}")
    assert [n for n, _ in _look(client, pid)] == ["Cool down", "Go"]


def test_playlists_inside_playlists(client):
    db = client.app.state.db
    gym, run, work = _list(client, "Gym", 3), _list(client, "Run", 2), _list(client, "Work", 1)
    client.put(f"/api/playlists/{run}/inside", json={"ids": [gym]})
    client.put(f"/api/playlists/{work}/inside", json={"ids": [run]})
    p = client.get(f"/api/playlists/{work}").json()
    assert [t["title"] for t in p["tracks"]] == ["Work 0"] and [t["title"] for t in p["inside"][0]["songs"]] == ["Run 0", "Run 1", "Gym 0", "Gym 1", "Gym 2"]
    assert p["inside"][0]["songs"][3]["from"] == {"list": gym, "index": 1}
    assert client.put(f"/api/playlists/{gym}/inside", json={"ids": [work]}).status_code == 400  # round and round
    db.add_to_playlist(gym, [yt_track("late", "Late")])
    assert len(shape.whole(db, work)["tracks"]) == 7
    db.add_offline_list(f"playlist:{work}")
    assert db.offline_progress()[f"playlist:{work}"]["total"] == 7 and len(db.offline_wanted()) == 7
    db.delete_playlist(gym)
    assert len(shape.whole(db, work)["tracks"]) == 3


def test_fixing_details(client):
    st = client.app.state
    t = yt_track("wrong", "midnght cty (official video)", "M83VEVO")
    client.put("/api/likes", json=t.model_dump())
    with st.db.conn() as c:
        c.execute("INSERT INTO old_plays (app, at, key, title, artist) VALUES ('spotify', 1000, ?, ?, 'M83VEVO')", (song_key(t.model_dump()), t.title))
    r = client.put("/api/fix", json={"track": t.model_dump(), "title": "Midnight City", "artists": ["M83"], "album": "Hurry Up", "year": 2011, "genre": "Electronic"}).json()
    assert r["track"]["title"] == "Midnight City" and r["track"]["fixed"]
    assert st.db.likes()[0].artists == ["M83"] and st.past.plays()[0].key == song_key({"title": "Midnight City", "artists": ["M83"]})
    assert st.facts.years()[song_key(r["track"])] == 2011
    assert [g["name"] for g in client.get("/api/genres-mine").json()["genres"]] == ["Electronic"]
    assert client.get(f"/api/fix/{t.id}").json()["was"]["title"] == t.title
    client.post(f"/api/undo/{r['undo']}")
    assert st.db.likes()[0].title == t.title and st.past.plays()[0].key == song_key(t.model_dump()) and st.fixes.all() == {}


def test_details_in_your_own_file(music_dir, tmp_path):
    from mutagen import File
    f = tmp_path / "x.mp3"
    shutil.copy(music_dir / "Artist A" / "one.mp3", f)
    shape.write_file(str(f), {"title": "Right", "artists": ["A", "B"], "year": 1999, "genre": "Rock"})
    got = File(f, easy=True)
    assert got["title"] == ["Right"] and got["date"] == ["1999"] and got["artist"][0].startswith("A") and got["album"] == ["Dawn"]


@pytest.mark.parametrize("ext", ["mp3", "flac", "m4a"])
def test_a_cover_goes_into_your_own_file(music_dir, tmp_path, ext):
    f = tmp_path / f"x.{ext}"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(music_dir / "Artist A" / "one.mp3"), str(f)], check=True)
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 40
    assert shape.write_file(str(f), {"title": "Right"}, png) == ["title", "cover"]
    assert local.find_cover(f) == (png, "image/png")
    assert shape.write_file(str(f), {"album": "LP"}, b"junk") == ["album"] and local.find_cover(f)[0] == png


def test_fixing_says_what_went_into_the_file(client):
    st = client.app.state
    t = next(t for t in st.db.local_tracks() if t.title == "First Light")
    cover = client.post("/api/fix-cover", files={"file": ("a.png", b"\x89PNG\r\n\x1a\n" + b"0" * 40)}).json()["cover"]
    body = {"track": t.model_dump(), "title": "Lighter", "artists": ["Artist A"], "album": "Dawn", "genre": "Jazz", "cover": cover, "file": True}
    r = client.put("/api/fix", json=body).json()
    assert r["wrote"] == ["title", "artist", "album", "genre", "cover"] and not r["cover_left_out"]
    assert st.db.local_track(t.id).title == "Lighter" and st.db.local_track(t.id).cover


def test_the_genre_in_your_own_files_counts(client, music_dir):
    st = client.app.state
    shape.write_file(str(music_dir / "Artist A" / "one.mp3"), {"genre": "Hip-Hop/Rap; Polka"})
    client.post("/api/library/rescan")
    assert {g["name"]: g["songs"] for g in client.get("/api/genres-mine").json()["genres"]} == {"Hip-Hop": 1, "Polka": 1}
    st.past.put("artist_genres", {"artist a": ["Jazz"]})
    st.db.like(yt_track("a", "First Light", "Artist A"))  # another copy of the same song
    look = lambda g: [t["title"] for t in client.post("/api/smart/look", json={"name": "x", "rules": {"rules": [["genre", "is", g]]}}).json()["tracks"]]  # noqa: E731
    assert look("Hip-Hop") == ["First Light"] and look("Jazz") == []
    with st.db.conn() as c:  # a library from before genres were read
        c.execute("UPDATE local_tracks SET genre = NULL")
    client.post("/api/library/rescan")
    assert look("Hip-Hop") == ["First Light"]


def test_genres():
    assert shape.genres_from([{"name": "indie rock", "count": 9}, {"name": "seen live", "count": 20}, {"name": "dream pop", "count": 4}, {"name": "jazz", "count": 1}]) == ["Indie", "Shoegaze and Dream Pop"]
    assert [shape.family(x) for x in ("hip hop", "deep house", "k-pop", "american", "Classical")] == ["Hip-Hop", "House and Techno", "K-Pop", None, "Classical"]


def test_smart_playlists_know_genres(client):
    st = client.app.state
    st.db.like(yt_track("a", "One", "Jazzer"))
    st.db.like(yt_track("b", "Two", "Rocker"))
    st.past.put("artist_genres", {"jazzer": ["Jazz"], "rocker": ["Rock", "Blues"]})
    r = client.post("/api/smart/look", json={"name": "x", "rules": {"rules": [["genre", "is", "Jazz"]]}}).json()
    assert [t["title"] for t in r["tracks"]] == ["One"]
    assert len(client.get("/api/genres-mine/Blues").json()["tracks"]) == 1


def test_where_a_song_goes(client):
    _list(client, "Jazz nights", 8, artist="Jazzer")
    _list(client, "Gym", 8, artist="Loud Band")
    got = client.post("/api/fits", json=yt_track("n", "Fresh", "Jazzer").model_dump()).json()["fits"]
    assert [x["name"] for x in got] == ["Jazz nights"] and got[0]["why"] == "8 by Jazzer"
    assert client.post("/api/fits", json=yt_track("n", "Fresh", "Nobody Known").model_dump()).json()["fits"] == []
    assert json.dumps(got)


def test_the_rules_know_which_genres_there_are(client):
    d = client.get("/api/smart").json()
    assert "Jazz" in d["genres"] and d["fields"]["genre"]["kind"] == "genre"
