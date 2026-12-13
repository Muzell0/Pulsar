"""Shuffle switch, sleep timer, undo and library search: the parts with no web server.

Kept free of the shared fixtures (FastAPI), so these run anywhere Pulsar's core runs.
"""
import asyncio
import json
import random

import pytest

from pulsar import player as player_mod
from pulsar.db import Database
from pulsar.models import Track
from pulsar.player import Player, load_prefs, save_prefs
from pulsar.undo import UndoBook


def song(n, title=None, artist="Artist", duration=200, album=None):
    vid = (f"v{n}" + "x" * 11)[:11]
    return Track(id=f"yt:{vid}", source="youtube", title=title or f"S{n}", artists=[artist],
                 duration=duration, album=album)


def titles(p):
    return [t.title for t in p.queue]


@pytest.fixture
def p():
    player = Player()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    player.connect("tab1", "Laptop")
    yield player
    loop.close()


# ---- shuffle -------------------------------------------------------------------------
def test_shuffle_on_keeps_played_songs_and_off_restores_order(p):
    random.seed(4)
    p.play([song(i) for i in range(10)], start=3, requester="tab1")
    p.set_shuffle(True)
    assert p.shuffle and p.snapshot()["shuffle"] is True
    assert titles(p)[:4] == ["S0", "S1", "S2", "S3"] and p.current.title == "S3"
    assert sorted(titles(p)[4:]) == sorted(f"S{i}" for i in range(4, 10))
    assert titles(p)[4:] != [f"S{i}" for i in range(4, 10)]  # actually shuffled (seeded)
    p.next(); p.next()
    playing = p.current.title
    p.set_shuffle(False)
    assert titles(p) == [f"S{i}" for i in range(10)]  # the original order is back
    assert p.current.title == playing and p.index == int(playing[1:])  # and it carries on from this song


def test_shuffle_toggle_twice_is_harmless(p):
    p.play([song(i) for i in range(5)], requester="tab1")
    v = p.version
    p.set_shuffle(False)  # already off
    assert p.version == v
    p.set_shuffle(True)
    p.set_shuffle(True)
    p.set_shuffle(False)
    assert titles(p) == [f"S{i}" for i in range(5)]


def test_play_with_shuffle_on_starts_with_the_chosen_song(p):
    p.set_shuffle(True)
    p.play([song(i) for i in range(8)], start=5, requester="tab1")
    assert p.index == 0 and p.current.title == "S5"
    assert sorted(titles(p)) == sorted(f"S{i}" for i in range(8))  # nobody lost
    p.set_shuffle(False)
    assert titles(p) == [f"S{i}" for i in range(8)] and p.current.title == "S5" and p.index == 5


def test_play_from_the_top_is_random_with_shuffle_and_first_without(p):
    p.play([song(i) for i in range(6)], start=None, requester="tab1")
    assert p.current.title == "S0"
    random.seed(1)
    starts = set()
    for _ in range(20):
        p.play([song(i) for i in range(6)], start=None, requester="tab1", shuffle=True)
        starts.add(p.current.title)
    assert p.shuffle and len(starts) > 1


def test_shuffle_play_button_turns_shuffle_on_and_off(p):
    p.play([song(i) for i in range(4)], requester="tab1", shuffle=True)
    assert p.shuffle
    p.play([song(i) for i in range(4)], requester="tab1", shuffle=False)
    assert not p.shuffle and titles(p) == ["S0", "S1", "S2", "S3"]


def test_play_next_and_add_survive_unshuffle(p):
    p.play([song(i) for i in range(6)], start=1, requester="tab1")
    p.set_shuffle(True)
    p.play_next([song(90, "Next A")])
    p.play_next([song(91, "Next B")])  # newest "play next" goes first
    assert titles(p)[2:4] == ["Next B", "Next A"]
    p.add([song(92, "Last")])
    assert titles(p)[-1] == "Last"
    p.set_shuffle(False)
    assert titles(p) == ["S0", "S1", "Next B", "Next A", "S2", "S3", "S4", "S5", "Last"]
    assert p.current.title == "S1"


def test_many_play_nexts_in_one_spot_still_keep_order(p):
    p.play([song(i) for i in range(3)], requester="tab1")
    p.set_shuffle(True)
    for i in range(80):  # enough to run out of room between two numbers
        p.play_next([song(100 + i, f"N{i}")])
    p.set_shuffle(False)
    assert titles(p)[:2] == ["S0", "N79"] and titles(p)[80] == "N0" and titles(p)[-2:] == ["S1", "S2"]


def test_remove_and_move_while_shuffled(p):
    p.play([song(i) for i in range(6)], requester="tab1")
    p.set_shuffle(True)
    gone = titles(p)[3]
    p.remove(3)
    p.move(len(p.queue) - 1, 1)
    p.set_shuffle(False)
    assert titles(p) == [f"S{i}" for i in range(6) if f"S{i}" != gone]


def test_one_off_shuffle_still_works_and_sticks(p):
    random.seed(2)
    p.play([song(i) for i in range(8)], requester="tab1")
    p.shuffle_upcoming()
    order = titles(p)
    assert order[0] == "S0" and order != [f"S{i}" for i in range(8)]
    p.set_shuffle(True)
    p.set_shuffle(False)
    assert titles(p) == order  # without the switch on, a one-off shuffle is the new order


def test_shuffle_is_remembered_between_runs(tmp_path):
    saved = []
    pl = Player()
    pl.on_prefs = saved.append
    pl.set_shuffle(True)
    pl.set_shuffle(False)
    assert saved == [{"shuffle": True}, {"shuffle": False}]
    assert load_prefs(tmp_path) == {}
    save_prefs(tmp_path, {"shuffle": True})
    save_prefs(tmp_path, {"other": 1})
    assert load_prefs(tmp_path) == {"shuffle": True, "other": 1}
    (tmp_path / player_mod.PREFS_FILE).write_text("not json")
    assert load_prefs(tmp_path) == {}


# ---- undo in the queue -------------------------------------------------------------------
def test_put_back_a_removed_song(p):
    p.play([song(i) for i in range(4)], start=1, requester="tab1")
    gone = p.remove(3)
    gone_before = p.remove(0)  # before the current song: current shifts
    assert titles(p) == ["S1", "S2"] and p.current.title == "S1"
    p.put_back(gone_before)
    p.put_back(gone)
    assert titles(p) == ["S0", "S1", "S2", "S3"] and p.current.title == "S1" and p.index == 1


def test_put_back_the_song_that_was_playing(p):
    p.play([song(i) for i in range(3)], requester="tab1")
    p.seek(42)
    gone = p.remove(0)
    assert p.current.title == "S1"
    p.put_back(gone)
    assert p.current.title == "S0" and p.index == 0 and 41 < p.live_position() < 43 and p.playing
    assert titles(p) == ["S0", "S1", "S2"]


def test_put_back_keeps_shuffle_order(p):
    p.play([song(i) for i in range(6)], requester="tab1")
    p.set_shuffle(True)
    gone = p.remove(2)
    p.put_back(gone)
    p.set_shuffle(False)
    assert titles(p) == [f"S{i}" for i in range(6)]


def test_unclear_brings_the_queue_back(p):
    p.play([song(i) for i in range(5)], start=2, requester="tab1")
    before = p.clear()
    assert titles(p) == ["S2"]
    p.add([song(50, "Added later")])
    p.unclear(before)
    assert titles(p) == ["S0", "S1", "S2", "S3", "S4", "Added later"] and p.index == 2


def test_unclear_refuses_after_the_song_changed(p):
    p.play([song(i) for i in range(3)], requester="tab1")
    before = p.clear()
    p.play([song(9)], requester="tab1")
    with pytest.raises(ValueError):
        p.unclear(before)


# ---- sleep timer ---------------------------------------------------------------------------
class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(player_mod.time, "time", c)
    return c


def test_sleep_timer_stops_the_music(p, clock):
    p.play([song(i) for i in range(3)], requester="tab1")
    p.set_sleep(minutes=30)
    assert p.snapshot()["sleep"] == {"end_of_song": False, "remaining": 1800.0}
    clock.now += 1799
    assert not p.check_sleep() and p.playing
    clock.now += 2
    p.report("tab1", 60, True)  # the speaker checking in is enough to trip it
    assert not p.playing and p.sleep_at is None and p.snapshot()["sleep"] is None


def test_sleep_timer_tells_every_device(p, clock):
    p.play([song(1)], requester="tab1")
    p.set_sleep(minutes=1)
    stream = p.clients["tab1"].queue
    while not stream.empty():
        stream.get_nowait()
    clock.now += 61
    p.check_sleep()
    msg = stream.get_nowait()
    assert msg["slept"] is True and msg["state"]["playing"] is False


def test_sleep_timer_off_and_limits(p):
    p.set_sleep(minutes=10)
    p.set_sleep()
    assert p.sleep_state() is None
    for bad in (0, -5, 12 * 60 + 1, float("nan")):
        with pytest.raises(ValueError):
            p.set_sleep(minutes=bad)


def test_sleep_after_this_song(p):
    p.play([song(i, duration=180) for i in range(3)], requester="tab1")
    p.set_sleep(end_of_song=True)
    st = p.snapshot()["sleep"]
    assert st["end_of_song"] is True and 179 < st["remaining"] <= 180
    p.next()  # skipping doesn't count as the song ending
    assert p.playing and p.sleep_after_song
    p.ended("tab1")
    assert not p.playing and p.current.title == "S2" and p.position == 0  # ready for tomorrow
    assert p.sleep_state() is None
    p.resume("tab1")
    p.ended("tab1")
    assert p.current.title == "S2" and not p.playing  # normal end of queue again


def test_sleep_after_song_with_repeat_one_and_spotify(p):
    p.play([song(i) for i in range(2)], requester="tab1")
    p.set_repeat("one")
    p.set_sleep(end_of_song=True)
    p.external_ended()  # the song ended in the Spotify app
    assert p.current.title == "S0" and not p.playing


def test_sleep_timer_fires_on_the_event_loop():
    async def main():
        pl = Player()
        pl.connect("tab1", "Laptop")
        pl.play([song(1)], requester="tab1")
        pl.set_sleep(minutes=0.001)  # 60 ms
        await asyncio.sleep(0.4)
        return pl
    pl = asyncio.run(main())
    assert not pl.playing and pl.sleep_at is None


# ---- the undo book -------------------------------------------------------------------------
def test_undo_tokens_work_once_and_expire():
    c = Clock()
    book = UndoBook(keep=3, lifetime=60, clock=c)
    done = []
    t1 = book.add(lambda: done.append(1))
    book.run(t1)
    with pytest.raises(KeyError):
        book.run(t1)
    t2 = book.add(lambda: done.append(2))
    c.now += 61
    with pytest.raises(KeyError):
        book.run(t2)
    tokens = [book.add(lambda i=i: done.append(i)) for i in range(10, 15)]
    with pytest.raises(KeyError):
        book.run(tokens[0])  # only the newest few are kept
    book.run(tokens[-1])
    assert done == [1, 14]


# ---- database: library search and undo --------------------------------------------------
@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "pulsar.db")


def test_search_library_finds_your_songs_first_and_once(db):
    a = song(1, "Blinding Lights", "The Weeknd", album="After Hours")
    b = song(2, "Save Your Tears", "The Weeknd")
    c = song(3, "Lights Up", "Harry Styles")
    db.like(a)
    pid = db.create_playlist("Drive", tracks=[a, b, c])
    db.upsert_local([{"id": "local:aaaa", "path": "/m/x.mp3", "mtime": 1.0, "title": "Café Lights",
                      "artists": ["Beyoncé"], "album": None, "duration": 100.0, "has_cover": 0}])
    hits = db.search_library("lights")
    assert [h["track"].title for h in hits][:2] == ["Lights Up", "Blinding Lights"]  # title starts with it first
    assert {h["track"].title for h in hits} == {"Blinding Lights", "Lights Up", "Café Lights"}
    where = {h["track"].title: h["where"] for h in hits}
    assert where["Blinding Lights"] == "Liked Songs" and where["Lights Up"] == "Drive"
    assert [h["track"].title for h in db.search_library("weeknd tears")] == ["Save Your Tears"]
    assert [h["track"].title for h in db.search_library("BEYONCE")] == ["Café Lights"]  # accents and case
    assert [h["track"].title for h in db.search_library("cafe")] == ["Café Lights"]
    assert db.search_library("after hours")[0]["track"].title == "Blinding Lights"  # album counts
    db.like(song(4, "Déjà Vu", "Olivia Rodrigo"))
    assert [h["track"].title for h in db.search_library("deja vu")] == ["Déjà Vu"]
    assert [h["track"].title for h in db.search_library("DÉJÀ")] == ["Déjà Vu"]
    assert db.search_library("nothing like this") == [] and db.search_library("   ") == []
    assert db.search_library("100%") == [] and db.search_library("_") == []  # wildcards are plain text
    assert len(db.search_library("s", limit=1)) == 1
    assert pid


def test_search_library_one_copy_per_song(db):
    db.like(song(1, "Same Song", "Band"))
    db.create_playlist("Mix", tracks=[song(2, "Same Song", "Band"), song(1, "Same Song", "Band")])
    hits = db.search_library("same song")
    assert len(hits) == 1 and hits[0]["where"] == "Liked Songs"


def test_restore_likes_keeps_the_date(db):
    t = song(1, "Keep Me")
    db.like(t, liked_at=111.0)
    removed = db.unlike(t.id)
    assert db.likes() == [] and removed == [(t.id, t.model_dump_json(), 111.0)]
    db.restore_likes(removed)
    assert db.liked_dates() == {t.id: 111.0}


def test_restore_to_playlist_puts_it_back_in_place(db):
    pid = db.create_playlist("P", tracks=[song(i) for i in range(3)])
    gone = db.remove_from_playlist(pid, 1)
    assert [t.title for t in db.playlist(pid)["tracks"]] == ["S0", "S2"]
    db.restore_to_playlist(pid, gone)
    p = db.playlist(pid)
    assert [t.title for t in p["tracks"]] == ["S0", "S1", "S2"]
    assert p["added"][1][0] == gone["added_at"]
    db.delete_playlist(pid)
    with pytest.raises(KeyError):
        db.restore_to_playlist(pid, gone)


def test_snapshot_is_json_safe(p):
    p.play([song(1)], requester="tab1")
    p.set_sleep(minutes=5)
    json.dumps(p.snapshot())
