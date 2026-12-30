"""Small polish: Undo after Play, long tracks picking up where you left off, keeping songs
and artists out of radio, and the alarm clock."""
import asyncio
import datetime as dt
import time

import pytest

from pulsar.alarm import Alarm, clean, due, next_time
from pulsar.player import LONG_TRACK, Player
from tests.conftest import yt_track

H = {"X-Pulsar-Client": "tab"}


def songs(prefix, n, duration=200):
    return [yt_track(f"{prefix}{i}", f"{prefix} {i}", duration=duration) for i in range(n)]


def dump(tracks):
    return [t.model_dump() for t in tracks]


@pytest.fixture
def p():
    player = Player()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    player.connect("tab", "Laptop")
    yield player
    loop.close()


# ---------- Undo after Play ----------
def test_play_over_a_built_up_queue_can_be_undone(client):
    old = songs("old", 6)
    client.post("/api/player/play", json={"tracks": dump(old), "start": 1}, headers=H)
    client.post("/api/player/seek", json={"value": 42})
    r = client.post("/api/player/play", json={"tracks": dump(songs("new", 3)), "start": 0}, headers=H).json()
    assert r["undo"]
    assert client.get("/api/player").json()["current"]["title"] == "new 0"
    assert client.post(f"/api/undo/{r['undo']}").status_code == 200
    st = client.get("/api/player").json()
    assert [t["title"] for t in st["queue"]] == [t.title for t in old]
    assert st["current"]["title"] == "old 1" and st["position"] >= 42


def test_no_undo_when_nothing_much_is_lost_or_it_is_the_same_list(client):
    short = songs("s", 3)
    client.post("/api/player/play", json={"tracks": dump(short), "start": 0}, headers=H)
    # only 2 songs to come: not worth an Undo
    assert client.post("/api/player/play", json={"tracks": dump(songs("x", 2))}, headers=H).json()["undo"] is None
    album = songs("al", 8)
    client.post("/api/player/play", json={"tracks": dump(album), "start": 0}, headers=H)
    # another song in the same album: same list, no Undo
    assert client.post("/api/player/play", json={"tracks": dump(album), "start": 5}, headers=H).json()["undo"] is None


def test_undo_survives_a_double_click_but_not_something_else(p):
    old, new = songs("o", 6), songs("n", 3)
    p.play(old)
    snap = p.replace_snapshot(new)
    p.play(new)
    p.play(new, start=2)  # a double click plays the same list again
    p.unreplace(snap)
    assert p.current.title == "o 0" and len(p.queue) == 6
    snap = p.replace_snapshot(new)
    p.play(new)
    p.play(songs("z", 2))
    with pytest.raises(ValueError):
        p.unreplace(snap)


# ---------- long tracks ----------
def test_long_tracks_pick_up_where_you_left_off(p):
    saved = {}
    p.resume_lookup = saved.get
    p.on_resume_point = lambda tid, pos: saved.pop(tid, None) if pos is None else saved.__setitem__(tid, pos)
    mix = yt_track("mix", "Two hour mix", duration=7200)
    short = yt_track("short", "Radio edit", duration=200)
    p.play([mix, short])
    p.report("tab", 1500, True)
    assert saved == {mix.id: 1500}
    p.report("tab", 1503, True)  # saved at most every 10 seconds
    assert saved[mix.id] == 1500
    p.next()  # leaving it saves the spot
    assert abs(saved[mix.id] - 1503) < 2
    p.report("tab", 100, True)  # short songs aren't remembered
    assert short.id not in saved
    p.play([mix, short])
    assert abs(p.position - 1503) < 2, "starts where you left off"
    # near the end counts as finished: next time it starts over
    p.report("tab", 7190, True)
    p.ended("tab")
    assert mix.id not in saved
    p.play([mix])
    assert p.position == 0
    assert LONG_TRACK == 1200


def test_resume_reaches_devices_and_database(client):
    mix = yt_track("mixx", "Mix", duration=3600)
    db = client.app.state.db
    db.save_resume_point(mix.id, 900)
    client.post("/api/player/play", json={"tracks": [mix.model_dump()]}, headers=H)
    assert 899 < client.get("/api/player").json()["position"] < 905
    db.save_resume_point(mix.id, None)
    assert db.resume_point(mix.id) is None


# ---------- radio ----------
def test_keep_songs_and_artists_out_of_radio(client):
    radio = [t["title"] for t in client.get("/api/radio/yt:aaaaaaaaaaa").json()["tracks"]]
    assert radio == ["Radio 0", "Radio 1", "Radio 2"]
    r = client.put("/api/radio-hidden", json={"kind": "song", "key": "yt:r1xxxxxxxxx", "label": "Radio 1"}).json()
    assert r["undo"]
    assert [t["title"] for t in client.get("/api/radio/yt:aaaaaaaaaaa").json()["tracks"]] == ["Radio 0", "Radio 2"]
    client.put("/api/radio-hidden", json={"kind": "artist", "key": "ARTIST", "label": "Artist"})  # case doesn't matter
    assert client.get("/api/radio/yt:aaaaaaaaaaa").json()["tracks"] == []
    hidden = client.get("/api/radio-hidden").json()["hidden"]
    assert {(h["kind"], h["label"]) for h in hidden} == {("song", "Radio 1"), ("artist", "Artist")}
    client.request("DELETE", "/api/radio-hidden", json={"kind": "artist", "key": "Artist"})
    client.post(f"/api/undo/{r['undo']}")
    assert len(client.get("/api/radio/yt:aaaaaaaaaaa").json()["tracks"]) == 3
    assert client.put("/api/radio-hidden", json={"kind": "album", "key": "x"}).status_code == 422


def test_stella_radio_skips_hidden_artists_too(client):
    client.put("/api/radio-hidden", json={"kind": "artist", "key": "Artist", "label": "Artist"})
    r = client.post("/api/play-query", json={"query": "anything", "radio": True}).json()
    assert r["queued"] == 1  # just the song asked for


# ---------- alarm clock ----------
MON_730 = dt.datetime(2026, 12, 14, 7, 30)  # a Monday


def test_alarm_goes_off_once_on_its_days():
    a = clean({"on": True, "time": "07:30", "days": [0]})
    assert due(a, MON_730)
    assert due(a, MON_730 + dt.timedelta(minutes=5)), "a sleepy PC still gets it a few minutes late"
    assert not due(a, MON_730 + dt.timedelta(minutes=30))
    assert not due(a, MON_730 - dt.timedelta(minutes=1))
    assert not due(a, MON_730 + dt.timedelta(days=1)), "Tuesday isn't one of its days"
    assert not due({**a, "last_fired": "2026-12-14"}, MON_730), "once a day"
    assert not due({**a, "on": False}, MON_730)
    assert next_time(a, MON_730 - dt.timedelta(hours=1)) == MON_730
    assert next_time({**a, "last_fired": "2026-12-14"}, MON_730) == MON_730 + dt.timedelta(days=7)
    assert next_time({**a, "days": []}, MON_730) is None


def test_alarm_settings_are_cleaned():
    c = clean({"on": "yes", "time": "25:99", "days": [9, 1, "2", -1], "source": "http://evil", "volume": 7, "rise_minutes": -3})
    assert c == {"on": True, "time": "07:30", "days": [1, 2], "source": "liked", "volume": 1.0, "rise_minutes": 0.0,
                 "by_day": {}, "snooze_minutes": 9, "light": False, "show": False}


def test_alarm_plays_liked_songs_rising(client, monkeypatch):
    import pulsar.alarm as A
    monkeypatch.setattr(A, "RISE_STEPS", 3)
    for t in songs("lk", 4):
        client.put("/api/likes", json=t.model_dump())
    assert client.put("/api/alarm", json={"on": True, "time": "06:45", "days": [0, 1, 2, 3, 4, 5, 6], "rise_minutes": 0.01, "volume": 0.7}).json()["on"]
    client.app.state.player.connect("pc", "PC")  # a device is open
    assert client.post("/api/alarm/try").json() == {"ok": True}
    st = client.get("/api/player").json()
    assert st["playing"] and len(st["queue"]) == 4 and st["volume"] < 0.2
    end = time.time() + 5
    while client.get("/api/player").json()["volume"] < 0.69 and time.time() < end:
        time.sleep(0.05)
    assert abs(client.get("/api/player").json()["volume"] - 0.7) < 0.01, "rose to the alarm's volume"
    assert client.put("/api/alarm", json={"source": "playlist:nope"}).status_code == 400
    assert client.put("/api/alarm", json={"time": "7:30"}).status_code == 422
    saved = Alarm(client.app.state.settings.data_dir, None, None).load()
    assert saved["time"] == "06:45" and saved["volume"] == 0.7 and "last_fired" not in saved, "trying it doesn't use up today's alarm"


def test_alarm_with_nothing_to_play(client):
    assert client.post("/api/alarm/try").status_code == 409


def test_settings_have_the_new_sections(client):
    views = client.get("/js/views.js").text
    assert "renderAlarm(alive)" in views and "renderRadioHidden(alive)" in views
    main = client.get("/js/main.js").text
    assert "Keep out of radio" in main and "msg.resumed" in main and "r?.undo" in main


def test_stella_new_releases_and_alarm(client, monkeypatch):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "examples"))
    import stella_music
    monkeypatch.setattr(stella_music, "_client", client)
    assert "not following" in stella_music.new_releases()
    db = client.app.state.db
    db.follow_artist("UCnova1234567", "Nova Ray", None)
    assert stella_music.new_releases() == "Nothing new from the artists you follow."
    db.add_releases([{"browse_id": "MPREb_x", "artist_id": "UCnova1234567", "artist": "Nova Ray", "title": "Glow",
                      "kind": "Single", "year": "2026", "cover": None, "is_new": 1}])
    assert stella_music.new_releases() == "New: Glow, a single from Nova Ray."
    assert stella_music.set_alarm("06:15") == "Alarm set for 06:15."
    assert stella_music.set_alarm("6:15").startswith("I couldn't")
    assert stella_music.set_alarm(on=False) == "Alarm off."


# ---------- the deep polish pass ----------
def main_css():
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "pulsar" / "web"
    files = [web / f"{n}.css" for n in ("styles", "polish", "extras", "gadgets", "more")] + sorted((web / "designs").glob("*.css"))
    return {f.name: f.read_text(encoding="utf-8") for f in files}


def test_no_animation_name_is_used_twice():
    """Two @keyframes with one name: the later one wins everywhere, which once shrank the album light to a small square."""
    import collections
    import re
    names = collections.Counter(n for css in main_css().values() for n in re.findall(r"@keyframes ([\w-]+)", css))
    assert [n for n, times in names.items() if times > 1] == []


def test_every_design_reads_its_selected_chip():
    """TIDAL painted a selected chip dark on dark, SoundCloud and YouTube Music lost the current page's chip."""
    css = main_css()
    assert 'aria-current="page"' in css["soundcloud.css"] and 'aria-current="page"' in css["ytmusic.css"]
    assert ".menu.sheet" in css["polish.css"]
