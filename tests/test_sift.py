"""Shuffle that feels shuffled, skips, resting songs, capsules, splitting, merging, pasted lists, the kitchen timer."""
import json
import random
import time

import pytest

from pulsar import sift
from pulsar.shuffle import spread
from tests.conftest import yt_track


def _on(client, fn, *a, **k):
    """The player lives on the server's own loop."""
    async def run():
        return fn(*a, **k)
    return client.portal.call(run)


def _wait(client, job):
    for _ in range(100):
        j = next(j for j in client.get("/api/import/jobs").json()["jobs"] if j["id"] == job["id"])
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.05)


def _play(db, track, at):
    with db.conn() as c:
        c.execute("INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)", (track.id, track.model_dump_json(), at))


def test_shuffle_keeps_an_artist_apart():
    songs = [yt_track(f"{a}{i}", f"{a} {i}", a) for a, n in (("A", 10), ("B", 6), ("C", 5), ("D", 4)) for i in range(n)]
    for seed in range(40):
        random.seed(seed)
        order = spread(songs, after=songs[0])
        assert sorted(order) == list(range(len(songs)))
        names = ["A", *(songs[i].artists[0] for i in order)]
        assert sum(a == b for a, b in zip(names, names[1:])) <= 1
    assert spread([]) == []
    assert sorted(spread([yt_track(str(i)) for i in range(9)])) == list(range(9))  # one artist only


def test_a_song_once_more(client):
    p = client.app.state.player
    a, b = yt_track("a", "One"), yt_track("b", "Two")
    _on(client, p.play, [a, b], start=0, shuffle=False)
    assert client.post("/api/player/once", json={}).json() == {"once": True}
    assert p.auto_next() is None and p.snapshot()["once"]
    _on(client, p.ended, p.output)
    assert p.current.id == a.id and not p.once
    _on(client, p.ended, p.output)
    assert p.current.id == b.id


def test_a_resting_song_sits_out(client):
    st = client.app.state
    a, b, c = (yt_track(x, x) for x in "abc")
    _on(client, st.player.play, [a, b, c], start=0, shuffle=False)
    client.post("/api/rest", json={"track": b.model_dump()})
    assert [t.id for t in st.player.queue] == [a.id, c.id]
    _on(client, st.player.play, [a, b, c], start=0, shuffle=False)
    assert b.id not in [t.id for t in st.player.queue]
    _on(client, st.player.play, [a, b, c], start=1, shuffle=False)  # you picked it yourself
    assert st.player.current.id == b.id
    assert [t["id"] for t in client.get("/api/picks/resting").json()["tracks"]] == [b.id]
    assert st.db.radio_filter([a, b]) == [a]
    client.delete(f"/api/rest/{b.id}")
    _on(client, st.player.play, [a, b, c], start=0, shuffle=False)
    assert len(st.player.queue) == 3


def test_what_you_skip(client):
    db = client.app.state.db
    skipped, loved = yt_track("skip", "Skipped"), yt_track("love", "Loved")
    old = time.time() - 100 * 86400
    for i in range(4):
        _play(db, skipped, old + i * 1000)
        _play(db, loved, old + i * 1000 + 15)
    once = yt_track("once", "Barely heard")
    _play(db, once, old + 9000)
    _play(db, loved, old + 9004)
    pid = db.create_playlist("Mix")
    db.add_to_playlist(pid, [skipped, loved])
    got = client.get("/api/picks/skipped").json()["tracks"]
    assert [t["title"] for t in got] == ["Skipped"] and got[0]["where"] == "Skipped 4 of 4 times"
    assert [t["title"] for t in client.get("/api/picks/second").json()["tracks"]] == ["Barely heard"]
    r = client.post("/api/picks/skipped/clear", json={"ids": [skipped.id]}).json()
    assert r["removed"] == 1 and len(db.playlist(pid)["tracks"]) == 1
    client.post(f"/api/undo/{r['undo']}")
    assert [t.title for t in db.playlist(pid)["tracks"]] == ["Skipped", "Loved"]


def test_merge_split_and_songs_in_no_playlist(client):
    st = client.app.state
    a = [yt_track(f"a{i}", f"A{i}", "Alpha") for i in range(5)]
    b = [yt_track(f"b{i}", f"B{i}", "Beta") for i in range(2)]
    one, two = st.db.create_playlist("One"), st.db.create_playlist("Two")
    st.db.add_to_playlist(one, a)
    st.db.add_to_playlist(two, [*b, a[0]])
    r = client.post("/api/playlists/merge", json={"ids": [one, two], "name": "Both"}).json()
    assert (r["count"], r["doubles"]) == (7, 1)
    look = client.post(f"/api/playlists/{r['id']}/split", json={"by": "artist"}).json()["groups"]
    assert [(g["name"], g["count"]) for g in look] == [("Alpha", 5), ("Everything else", 2)]
    made = client.post(f"/api/playlists/{r['id']}/split", json={"by": "artist", "make": ["Alpha"]}).json()
    assert made["made"] == 1
    assert client.post("/api/playlists/merge", json={"ids": [one, "nope"], "name": "x"}).status_code == 404
    lone = yt_track("lone", "Lonely")
    client.put("/api/likes", json=lone.model_dump())
    assert [t["title"] for t in client.get("/api/picks/unsorted").json()["tracks"]] == ["Lonely"]


def test_a_time_capsule(client):
    st = client.app.state
    pid = st.db.create_playlist("Summer")
    st.db.add_to_playlist(pid, [yt_track("a")])
    assert client.post(f"/api/capsules/{pid}", json={"opens": 5}).status_code == 400
    r = client.post(f"/api/capsules/{pid}", json={"opens": time.time() + 9e6}).json()
    assert not st.db.playlist(pid) and client.get("/api/capsules").json()["capsules"][0]["name"] == "Summer"
    client.post(f"/api/undo/{r['undo']}")
    back = next(p for p in st.db.playlists() if p["name"] == "Summer")
    client.post(f"/api/capsules/{back['id']}", json={"opens": time.time() + 9e6})
    opened = st.capsules.open_due(now=time.time() + 1e7)
    assert opened[0]["name"] == "Summer" and "time capsule" in st.db.playlist(opened[0]["id"])["description"]
    assert st.capsules.open_due(now=time.time() + 1e7) == []


def test_reading_a_pasted_list():
    text = """# my list
    1. Daft Punk - One More Time (Official Video) 5:20
    2) Queen – Bohemian Rhapsody
    "Halo" by Beyoncé
    - [x] Dreams by Fleetwood Mac
    Mr. Brightside
    https://example.com
    """
    assert sift.read_list(text) == [("Daft Punk", "One More Time"), ("Queen", "Bohemian Rhapsody"), ("\0Beyoncé", "Halo"), ("\0Fleetwood Mac", "Dreams"), ("Mr. Brightside", "")]


def test_pasting_makes_a_playlist(client):
    job = client.post("/api/list/paste", json={"name": "Pasted", "text": "Artist - One\nArtist - Two"}).json()["job"]
    assert _wait(client, job)["matched"] == 2
    p = next(p for p in client.get("/api/playlists").json()["playlists"] if p["name"] == "Pasted")
    assert [t.title for t in client.app.state.db.playlist(p["id"])["tracks"]] == ["One", "Two"]
    assert client.post("/api/list/paste", json={"text": "# ---"}).status_code == 400


def test_the_spreadsheet_has_no_formulas(client):
    client.put("/api/likes", json=yt_track("x", "=HYPERLINK(1)", "Me").model_dump())
    r = client.get("/api/library/spreadsheet")
    assert "'=HYPERLINK(1)" in r.text and "attachment" in r.headers["content-disposition"]


@pytest.mark.parametrize("minutes", [12, 45, 90])
def test_songs_that_end_when_the_time_is_up(minutes):
    random.seed(4)
    songs = [yt_track(f"s{i}", f"S{i}", duration=random.randint(120, 330)) for i in range(150)]
    got = sift.fit(songs, minutes * 60)
    total = sum(t.duration for t in got)
    assert minutes * 60 - 3 <= total <= minutes * 60 and len({t.id for t in got}) == len(got)


def test_the_kitchen_timer_ends_the_music(client):
    st = client.app.state
    assert client.post("/api/player/timer", json={"minutes": 20}).status_code == 400
    for i in range(60):
        client.put("/api/likes", json=yt_track(f"k{i}", f"K{i}", f"Artist {i}", duration=150 + i * 3).model_dump())
    r = client.post("/api/player/timer", json={"minutes": 20}).json()
    assert abs(r["ends"] - time.time() - 1200) < 10
    done = []
    st.player.on_finish = done.append
    st.player.autoplay = True
    for _ in range(r["songs"]):
        _on(client, st.player.ended, st.player.output)
    assert done == ["timer"] and st.player.finish is None and not st.player.playing


def test_albums_in_a_row(client, fake_yt):
    client.put("/api/likes", json={**yt_track("q", "Q").model_dump(), "album": "LP", "album_id": "MPREx"})
    assert client.post("/api/player/albums", json={}).json()["name"] == "LP"
    assert client.app.state.player.shuffle is False


def test_album_of_the_day_says_why(client, fake_yt):
    async def album(bid):
        return {"id": bid, "name": "LP", "kind": "Album", "year": "2024", "artists": ["A"], "artist_id": None, "cover": None,
                "tracks": [yt_track(f"b{i}", f"Track {i}").model_dump() for i in range(9)]}
    fake_yt.album = album
    client.put("/api/likes", json={**yt_track("b1", "Track 1").model_dump(), "album": "LP", "album_id": "MPREx"})
    a = client.get("/api/today").json()["album"]
    assert a["name"] == "LP" and "Track 1" in a["why"]
    assert client.get("/api/today").json()["album"] == a


def test_an_albums_birthday(client):
    from datetime import date
    for i in "12":
        client.put("/api/likes", json={**yt_track(i, f"T{i}", "Artist").model_dump(), "album": "Old One", "album_id": "MPREo"})
    f = client.app.state.facts
    today = date.today()
    client.app.state.past.put("album_dates", {next(iter(f.albums())): f"2001-{today:%m-%d}"})
    assert f.birthdays()[0]["years"] == today.year - 2001
    assert f.years()["MPREo"] == 2001


def test_the_words_for_them(client):
    say = lambda t: client.post("/api/say", json={"text": t}).json()["text"]  # noqa: E731
    assert "Nothing is playing" in say("once more")
    assert "No albums" in say("shuffle albums")
    assert "Not enough songs" in say("kitchen timer 11")
    _on(client, client.app.state.player.play, [yt_track("a", "One")], start=0)
    assert say("play this again") == "One plays once more"
