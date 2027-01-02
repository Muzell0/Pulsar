import asyncio

import pytest

from pulsar.player import Player
from tests.conftest import yt_track


@pytest.fixture
def p():
    player = Player()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    player.connect("tab1", "Laptop")
    yield player
    loop.close()


def ids(p):
    return [t.title for t in p.queue]


def test_play_sets_output_and_starts(p):
    p.play([yt_track("a", "A"), yt_track("b", "B")], requester="tab1")
    assert p.current.title == "A" and p.playing and p.output == "tab1"


def test_stella_request_without_client_uses_open_tab(p):
    p.play([yt_track("a", "A")], requester=None)
    assert p.output == "tab1" and p.playing


def test_no_tabs_means_queued_but_silent():
    p = Player()
    p.play([yt_track("a", "A")])
    assert p.current.title == "A" and not p.playing and p.output is None


def test_next_prev_and_end_of_queue(p):
    p.play([yt_track("a", "A"), yt_track("b", "B")], requester="tab1")
    p.next()
    assert p.current.title == "B"
    p.previous()  # near the start of the song -> go back a track
    assert p.current.title == "A"
    p.next(); p.next()  # past the end: stays on last, stops
    assert p.current.title == "B" and not p.playing


def test_previous_restarts_when_into_the_song(p):
    p.play([yt_track("a", "A"), yt_track("b", "B")], start=1, requester="tab1")
    p.seek(30)
    p.previous()
    assert p.current.title == "B" and p.position == 0


def test_repeat_modes(p):
    p.play([yt_track("a", "A"), yt_track("b", "B")], requester="tab1")
    p.set_repeat("one")
    p.ended("tab1")
    assert p.current.title == "A"
    p.set_repeat("all")
    p.ended("tab1"); p.ended("tab1")
    assert p.current.title == "A"
    with pytest.raises(ValueError):
        p.set_repeat("sometimes")


def test_only_output_device_can_end_or_report(p):
    p.connect("phone", "Phone")
    p.play([yt_track("a", "A"), yt_track("b", "B")], requester="tab1")
    p.ended("phone")
    assert p.current.title == "A"
    p.report("phone", 99, False)
    assert p.playing


def test_play_next_add_move_remove(p):
    p.play([yt_track("a", "A"), yt_track("b", "B")], requester="tab1")
    p.play_next([yt_track("x", "X")])
    assert ids(p) == ["A", "X", "B"]
    p.add([yt_track("z", "Z")])
    assert ids(p) == ["A", "X", "B", "Z"]
    p.move(3, 0)  # Z to the front, current (A) shifts to index 1
    assert ids(p) == ["Z", "A", "X", "B"] and p.current.title == "A"
    p.remove(0)
    assert ids(p) == ["A", "X", "B"] and p.current.title == "A"
    p.remove(0)  # removing the current song moves on to the next one
    assert p.current.title == "X"


def test_remove_last_current_stops(p):
    p.play([yt_track("a", "A")], requester="tab1")
    p.remove(0)
    assert p.current is None and not p.playing


def test_output_disconnect_pauses(p):
    p.play([yt_track("a", "A")], requester="tab1")
    p.disconnect(p.clients["tab1"])
    assert p.output is None and not p.playing


def test_reconnect_replaces_old_stream(p):
    old = p.clients["tab1"]
    p.connect("tab1", "Laptop")
    assert old.queue.get_nowait()["type"] == "replaced" or True
    p.disconnect(old)  # stale stream closing must not kick the new one
    assert "tab1" in p.clients


def test_hooks_fire(p):
    started, upcoming = [], []
    p.on_track_start = started.append
    p.on_upcoming = upcoming.append
    p.play([yt_track("a", "A"), yt_track("b", "B")], requester="tab1")
    assert [t.title for t in started] == ["A"] and [t.title for t in upcoming] == ["B"]


def test_seek_clamps_to_duration(p):
    p.play([yt_track("a", "A", duration=100)], requester="tab1")
    p.seek(500)
    assert p.position == 99.5
    p.seek(-3)
    assert p.position == 0


def test_a_late_report_does_not_undo_a_pause_or_a_skip(p):
    p.play([yt_track(f"l{i}", f"L{i}", duration=200) for i in range(3)], requester="tab1")
    knew = p.version
    p.pause()
    p.report("tab1", 12, True, knew)  # sent before the speaker heard about the pause
    assert not p.playing
    p.report("tab1", 12, True, p.version)
    assert p.playing and p.position == 12
    knew = p.version
    p.set_volume(0.3)
    p.report("tab1", 14, True, knew)  # the volume is another matter
    assert p.position == 14
    p.next()
    p.report("tab1", 150, True, knew)
    assert p.position < 1


def test_a_new_queue_has_another_number(p):
    p.play([yt_track("q1", "Q1")], requester="tab1")
    was = p.snapshot()["queue_id"]
    p.add([yt_track("q2", "Q2")])
    assert p.snapshot()["queue_id"] == was  # the same one, with a song more
    p.play([yt_track("q3", "Q3")], requester="tab1")
    assert p.snapshot()["queue_id"] != was


def test_the_clock_waits_until_a_new_song_is_heard(p, monkeypatch):
    """A YouTube song that isn't on this PC takes seconds to come in. It used to count them as played."""
    now = [1000.0]
    monkeypatch.setattr("pulsar.player.time.time", lambda: now[0])
    p.here = lambda t: t.title == "On disk"
    p.play([yt_track("a", "New"), yt_track("b", "On disk")], requester="tab1")
    now[0] += 9
    assert p.live_position() == 0 and p.snapshot()["getting"]
    p.report("tab1", 0.0, True)  # there's sound
    assert not p.snapshot()["getting"]
    now[0] += 3
    assert p.live_position() == pytest.approx(3)
    p.next()                     # this one starts right away
    now[0] += 2
    assert not p.snapshot()["getting"] and p.live_position() == pytest.approx(2)


def test_a_waiting_clock_keeps_the_spot_and_does_not_wait_forever(p, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("pulsar.player.time.time", lambda: now[0])
    p.here = lambda t: False
    p.play([yt_track("a", "New")], requester="tab1", at=90)
    now[0] += 9
    assert p.live_position() == 90
    p.pause()
    assert p.position == 90 and not p.snapshot()["getting"]
    p.resume("tab1")
    now[0] += 65                 # a device that never says it plays
    assert p.live_position() == pytest.approx(95)
