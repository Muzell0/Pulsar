"""0.18's player options: speed, looping a section, a song's own start and end, skipping silence."""
import time
from array import array

import pytest

from pulsar.loudness import WAVE_RATE, sound_edges
from pulsar.player import Player
from pulsar.songs import format_words
from tests.conftest import yt_track
from tests.test_crossfade import FAKE_BROWSER, WINDOWS_UA, needs_node, p, run_js, songs  # noqa: F401


def test_speed_moves_the_clock_and_long_tracks_keep_their_own(p):
    saved = {}
    p.on_prefs = saved.update
    p.play([yt_track("a", duration=200), yt_track("b", duration=3600)], requester="tab1")
    p.set_speed(1.5)
    p.position_at = time.time() - 10
    assert p.live_position() == pytest.approx(15, abs=0.2) and saved == {}
    p.next()
    assert p.speed == 1.0
    p.set_speed(2)
    assert saved == {"speed_long": 2.0} and p.snapshot()["speeds"] == [1.5, 2.0]
    for bad in (0.4, 3):
        with pytest.raises(ValueError):
            p.set_speed(bad)


def test_a_loop_keeps_going_round_until_the_song_changes(p):
    p.play(songs(2), requester="tab1")
    p.set_loop(30, 40)
    assert p.position == 30 and p.snapshot()["loop"] == {"start": 30, "end": 40}
    p.position_at = time.time() - 25
    assert p.live_position() == pytest.approx(35, abs=0.2)
    with pytest.raises(ValueError):
        p.set_loop(10, 10.5)
    p.next()
    assert p.loop is None
    p.set_loop(1, 5)
    p.set_loop()
    assert p.loop is None


def test_your_own_start_and_end_beat_the_silence(p):
    a, b = songs(2)
    p.marks = lambda tid: (45, None) if tid == b.id else None
    p.silence = lambda tid: (1.5, 170)
    p.play([a, b], requester="tab1")
    assert p.position == 0 and p.snapshot()["trim"] is None and p.auto_next()["trim"] == {"start": 45, "end": None}
    p.set_skip_silence(True)
    assert p.trim(a) == {"start": 1.5, "end": 170} and p.trim(b) == {"start": 45, "end": 170}
    p.ended("tab1")
    assert p.position == 45
    p.previous()  # right at its start: back to the song before
    assert p.current.id == a.id and p.position == 1.5


def test_sound_edges():
    quiet, loud = [3] * WAVE_RATE, [5000, -5000] * (WAVE_RATE // 2)
    assert sound_edges(array("h", quiet * 2 + loud * 5 + quiet * 3)) == (1.95, 7.2)
    assert sound_edges(array("h", loud * 3)) == (0.0, 0.0)
    assert sound_edges(array("h", quiet * 3)) == (0.0, 0.0)


def test_songs_api(client):
    t = yt_track("s1", "Long intro", duration=200)
    put = lambda **body: client.put("/api/songs", json={"track": t.model_dump(), **body})  # noqa: E731
    assert put(start=45).json()["start"] == 45
    client.post("/api/player/play", json={"tracks": [t.model_dump()]})
    s = client.get("/api/player").json()
    assert s["trim"] == {"start": 45, "end": None} and s["position"] >= 45
    r = put(end=180, stars=4.5, note="  first dance ").json()
    assert (r["start"], r["end"], r["stars"], r["note"]) == (45, 180, 4.5, "first dance") and r["noted_at"]
    assert put(start=50, end=50.5).status_code == 400 and put(stars=4.2).status_code == 422
    assert put(start=None, end=None).json()["stars"] == 4.5
    assert client.get("/api/player").json()["trim"] is None
    put(stars=None, note="")
    with client.app.state.db.conn() as c:
        assert not c.execute("SELECT COUNT(*) FROM song_extras").fetchone()[0]
    assert client.post("/api/player/speed", json={"speed": 1.25}).json()["speed"] == 1.25
    assert client.post("/api/player/speed", json={"speed": 9}).status_code == 400
    assert client.post("/api/player/loop", json={"start": 5, "end": 9}).json()["loop"] == {"start": 5, "end": 9}
    assert client.post("/api/player/loop", json={}).json()["loop"] is None
    assert client.post("/api/player/skip-silence", json={"on": True}).json()["skip_silence"] is True


def test_format_words():
    assert format_words({"codec": "mp4a.40.2", "kbps": 129.4, "hz": 44100}) == "AAC, 129 kbps, 44.1 kHz"
    assert format_words({"codec": "flac", "kbps": 900, "hz": 96000, "bits": 24}) == "FLAC, lossless, 24-bit, 900 kbps, 96 kHz"
    assert format_words({}) == ""


@needs_node
def test_engine_loops_trims_and_keeps_the_speed(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + """
      const e = new Engine(main, {}), spare = e.spare;
      e.sync(st(1, A, { speed: 1.5, speeds: [1.5, 1], loop: { start: 10, end: 20 } }), true);
      assert.equal(main.playbackRate, 1.5);
      main.at(20);
      assert.equal(main.currentTime, 10, "back to the start of the section");
      main.at(180);
      assert.equal(spare.src, "", "a looping song never gets to the next one");
      // its own end: the next song takes over there, at the same speed and at its own start
      const next = { index: 1, id: B.id, external: false, trim: { start: 45, end: null } };
      e.sync(st(2, A, { speed: 1.5, speeds: [1.5, 1], trim: { start: 0, end: 150 }, auto_next: next }), true);
      main.at(140);
      assert.match(spare.src, /bbbb/);
      spare.seekable = { length: 1, start: () => 0, end: () => 200 };
      spare.dispatchEvent(new Event("loadedmetadata"));
      assert.equal(spare.currentTime, 45);
      main.at(150);
      assert.equal(e.audio, spare);
      assert.equal(spare.playbackRate, 1.5);
      assert.equal(ended(), 1);
      // nothing to follow: it still stops at its end
      e.sync(st(3, C, { trim: { start: 0, end: 100 } }), true);
      e.audio.dispatchEvent(new Event("playing"));
      e.audio.at(100);
      assert.equal(ended(), 2);
      assert.equal(e.audio.paused, true);
      console.log("ok");
    """)


@needs_node
def test_sound_settings(tmp_path):
    run_js(tmp_path, """
      import assert from "node:assert/strict";
      import { sides, balanceWords, loadSound } from "@WEB@/sound.js";
      assert.deepEqual(sides(0), [1, 1]);
      assert.deepEqual(sides(-1), [1, 0]);
      assert.deepEqual(sides(0.5), [0.5, 1]);
      assert.equal(balanceWords(-0.25), "25% left");
      assert.deepEqual(loadSound(), { night: false, mono: false, balance: 0, voice: false, speech: true, room: "", feed: "", deep: "", ears: null });
      console.log("ok");
    """)
