"""0.15.0: the volume is remembered, and playlists can be kept downloaded."""
import json
import sqlite3
import time

import pytest

import pulsar.offline as O
from pulsar.db import Database
from pulsar.models import Track
from pulsar.player import Player, load_prefs, volume_pref
from tests.test_loudness import wait_for
from tests.test_library import yt_track

GB = O.GB


def songs(*names):
    return [yt_track(n, n.title()).model_copy(update={"duration": 200}).model_dump() for n in names]


def playlist(client, name, tracks):
    return client.post("/api/playlists", json={"name": name, "tracks": tracks}).json()["id"]


def saved(client):
    return {t["title"] for t in client.get("/api/downloads").json()["tracks"]}


def settled(client, titles):
    assert wait_for(lambda: saved(client) == set(titles) or None, 5), saved(client)


@pytest.fixture
def offline(client, fake_downloader, monkeypatch):
    o = client.app.state.offline
    monkeypatch.setattr(O, "KEEP_FREE", 0)
    return o


# ---- volume --------------------------------------------------------------------------
def test_volume_is_remembered(client):
    client.post("/api/player/volume", json={"value": 0.35})
    data = client.app.state.settings.data_dir
    assert volume_pref(load_prefs(data)) == 0.35
    client.app.state.player.set_volume(0.05)  # the alarm starting quiet
    assert volume_pref(load_prefs(data)) == 0.35


@pytest.mark.parametrize("bad", [None, "loud", 7, -1, True])
def test_a_broken_saved_volume_is_ignored(bad):
    assert volume_pref({"volume": bad}) == Player().volume == 0.8


# ---- playlists kept downloaded -------------------------------------------------------
def test_a_playlist_downloads_and_new_songs_follow(client, offline, fake_downloader):
    pid = playlist(client, "Gym", songs("a", "b"))
    r = client.put(f"/api/offline/playlist:{pid}").json()
    assert r["songs"] == 2 and r["bytes"] == 2 * 200 * O.RATE["compat"]
    settled(client, ["A", "B"])
    client.post(f"/api/playlists/{pid}/tracks", json={"tracks": songs("c")})
    settled(client, ["A", "B", "C"])
    assert client.get("/api/library/summary").json()["offline"]["lists"] == {f"playlist:{pid}": {"total": 3, "done": 3}}
    assert sorted(fake_downloader) == sorted(t["id"] for t in songs("a", "b", "c")), "each once"


def test_turning_it_off_keeps_shared_and_picked_songs(client, offline):
    one, two = playlist(client, "One", songs("a", "b", "c")), playlist(client, "Two", songs("b"))
    client.post("/api/downloads", json={"tracks": songs("c")})
    client.put(f"/api/offline/playlist:{one}")
    client.put(f"/api/offline/playlist:{two}")
    settled(client, ["A", "B", "C"])
    folder = client.app.state.downloads.folder
    assert len(list(folder.iterdir())) == 3
    r = client.delete(f"/api/offline/playlist:{one}").json()
    assert r["removed"] == 1 and r["freed"] > 0
    assert saved(client) == {"B", "C"} and len(list(folder.iterdir())) == 2


def test_a_song_taken_out_goes_after_a_while(client, offline, monkeypatch):
    pid = playlist(client, "Gym", songs("a", "b"))
    client.put(f"/api/offline/playlist:{pid}")
    settled(client, ["A", "B"])
    client.post(f"/api/playlists/{pid}/remove", json={"index": 0})
    time.sleep(0.2)
    assert saved(client) == {"A", "B"}, "Undo would still have it"
    monkeypatch.setattr(O, "REMOVE_AFTER", 0)
    client.app.state.player.queue, client.app.state.player.index = [Track(**songs("a")[0])], 0
    assert offline.sweep() == (0, 0), "never the song that's playing"
    client.app.state.player.queue, client.app.state.player.index = [], -1
    assert offline.sweep()[0] == 1 and saved(client) == {"B"}


def test_liked_songs_follow_your_hearts(client, offline):
    client.put("/api/offline/liked")
    client.put("/api/likes", json=songs("a")[0])
    settled(client, ["A"])


def test_removing_one_song_of_a_downloaded_playlist_says_why_not(client, offline):
    pid = playlist(client, "Gym", songs("a"))
    client.put(f"/api/offline/playlist:{pid}")
    settled(client, ["A"])
    assert client.delete(f"/api/downloads/{songs('a')[0]['id']}").json()["kept_by"] == ["Gym"]
    assert saved(client) == {"A"}


def test_stops_at_the_limit_and_carries_on_when_raised(client, offline, monkeypatch):
    monkeypatch.setattr(offline.db, "downloads_size", lambda: 2 * GB)
    assert client.patch("/api/offline", json={"limit_gb": 2}).json()["free"] == 0
    pid = playlist(client, "Gym", songs("a"))
    client.put(f"/api/offline/playlist:{pid}")
    assert wait_for(lambda: client.get("/api/offline").json()["stopped"] == "limit", 5)
    assert saved(client) == set()
    client.patch("/api/offline", json={"limit_gb": 0})
    settled(client, ["A"])
    assert load_prefs(client.app.state.settings.data_dir)["offline"]["limit_gb"] == 0
    assert client.patch("/api/offline", json={"limit_gb": 3}).status_code == 400


def test_never_fills_the_drive(client, offline, monkeypatch):
    monkeypatch.setattr(O, "KEEP_FREE", 10 ** 18)
    client.put(f"/api/offline/playlist:{playlist(client, 'Gym', songs('a'))}")
    assert wait_for(lambda: client.get("/api/offline").json()["stopped"] == "disk", 5)
    assert saved(client) == set()


def test_no_internet_waits_instead_of_blaming_songs(client, offline, monkeypatch):
    def broken(track):
        raise O.DownloadError("no internet")
    monkeypatch.setattr(client.app.state.downloads, "_download_blocking", broken)
    client.put(f"/api/offline/playlist:{playlist(client, 'Gym', songs(*'abcdefgh'))}")
    assert wait_for(lambda: client.get("/api/offline").json()["stopped"] == "failing", 5)
    assert not offline._failed


def test_two_at_a_time(client, offline, monkeypatch):
    dl, now, most = client.app.state.downloads, [0], [0]
    real = dl._download_blocking

    def slow(track):
        now[0] += 1
        most[0] = max(most[0], now[0])
        time.sleep(0.02)
        now[0] -= 1
        return real(track)
    monkeypatch.setattr(dl, "_download_blocking", slow)
    client.put(f"/api/offline/playlist:{playlist(client, 'Gym', songs(*'abcdefgh'))}")
    settled(client, "ABCDEFGH")
    assert most[0] == 2


def test_remove_all(client, offline):
    client.put(f"/api/offline/playlist:{playlist(client, 'Gym', songs('a', 'b'))}")
    settled(client, ["A", "B"])
    r = client.request("DELETE", "/api/offline").json()
    assert r["removed"] == 2 and r["lists"] == {} and r["used"] == 0
    assert list(client.app.state.downloads.folder.iterdir()) == []


def test_unknown_playlists_and_local_files(client, offline):
    assert client.put("/api/offline/playlist:nope").status_code == 404
    assert client.put("/api/offline/downloads").status_code == 404
    pid = playlist(client, "Mine", client.get("/api/library").json()["tracks"])
    assert client.put(f"/api/offline/playlist:{pid}").json()["songs"] == 0


def test_leftover_files_are_cleaned_up(client, offline):
    folder = client.app.state.downloads.folder
    import os
    for name, age in (("yt_half.m4a", 7200), ("yt_new.m4a", 0), ("notes.txt", 7200)):
        (folder / name).write_text("x")
        os.utime(folder / name, (time.time() - age,) * 2)
    assert offline.clean_leftovers() == 1
    assert {f.name for f in folder.iterdir()} == {"yt_new.m4a", "notes.txt"}


def test_downloads_from_before_the_update_are_yours(tmp_path):
    p = tmp_path / "p.db"
    Database(p)
    c = sqlite3.connect(p)
    c.execute("ALTER TABLE downloads DROP COLUMN by_list")
    c.execute("PRAGMA user_version = 5")
    c.execute("INSERT INTO downloads VALUES ('yt:a', ?, 'a.m4a', 5, 1, 0)", (json.dumps(songs("a")[0]),))
    c.commit(); c.close()
    db = Database(p)
    assert db.offline_unwanted() == [] and db.downloaded_ids() == {"yt:a"}


def test_smaller_files_use_the_small_format(client, monkeypatch):
    import yt_dlp
    from pulsar.cache import SMALL_FORMAT
    seen = []

    class Fake:
        def __init__(self, opts): seen.append(opts["format"])
        def __enter__(self): raise RuntimeError("stop here")
        def __exit__(self, *a): pass
    monkeypatch.setattr(yt_dlp, "YoutubeDL", Fake)
    dl, t = client.app.state.downloads, Track(**songs("a")[0])
    for small in (True, False):
        dl._small = {t.id} if small else set()
        with pytest.raises(O.DownloadError):
            dl._download_blocking(t)
    assert seen == [SMALL_FORMAT, dl.format]
