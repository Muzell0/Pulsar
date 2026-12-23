"""How songs sound: tempo, key, one song into the next, mood, tuned radio, pitch, two queues, headphone presets."""
import math
import random
import subprocess
from array import array

import pytest

from pulsar import headphones, sound
from pulsar.models import Track
from pulsar.routes.sound import version_filter
from pulsar.sources.tools import ffmpeg_path
from pulsar.sources.youtube import view_count
from tests.conftest import yt_track
from tests.test_crossfade import FAKE_BROWSER, WINDOWS_UA, needs_node, p, run_js, songs  # noqa: F401

RATE = 4000


def tune(bpm, first, notes, secs=100, fade=0.0):
    """A drum on every beat over a held chord."""
    rng = random.Random(1)
    x = [rng.uniform(-300, 300) + sum(1600 * math.sin(2 * math.pi * 440 * 2 ** ((m - 69) / 12) * j / RATE) for m in notes) for j in range(secs * RATE)]
    at = first
    while at < secs - 0.2:
        s = int(at * RATE)
        for j in range(400):
            x[s + j] += 9000 * math.exp(-j / 90) * math.sin(2 * math.pi * 70 * j / RATE)
        at += 60 / bpm
    for j in range(int(fade * RATE)):
        x[-1 - j] *= j / (fade * RATE)
    return array("h", [max(-32768, min(32767, int(v))) for v in x])


def test_it_hears_the_tempo_the_beat_and_the_key():
    a = sound.analyse(tune(128, 0.3, [57, 60, 64], fade=8))
    assert a["bpm"] == pytest.approx(128, abs=0.1) and a["steady"] > sound.STEADY
    beat = 60 / 128
    for at in (a["beat_in"], a["beat_out"]):
        off = (at - 0.3) % beat
        assert min(off, beat - off) < 0.03
    assert sound.light(a)["key_name"] == "A minor" and 2 < a["fade_out"] < 7
    b = sound.analyse(tune(92.5, 0.1, [60, 64, 67], secs=60))
    assert b["bpm"] == pytest.approx(92.5, abs=0.2) and sound.light(b)["key_name"] == "C major" and b["fade_out"] < 1
    assert b["mood"] > a["mood"]
    assert sound.analyse(array("h", [0] * RATE * 20)) is None and sound.analyse(array("h", [500] * RATE)) is None


def test_neighbours_on_the_wheel():
    assert [sound.wheel(n, m) for n, m in ((0, 0), (9, 1), (7, 0), (2, 1))] == [16, 15, 18, 13]  # C 8B, Am 8A, G 9B, Dm 7A


def heard(**kw):
    return {"bpm": 120.0, "steady": 0.6, "beat_in": 0.5, "beat_out": 180.0, "energy": 0.5, "mood": 0.5, "note": 0, "minor": 0,
            "fade_in": 0.0, "fade_out": 0.0, "length": 200.0, **kw}


def test_smart_crossfade():
    assert sound.fade_between(heard(), heard()) == 0                       # a hard ending goes straight on
    assert sound.fade_between(heard(fade_out=7), heard()) == 7
    assert sound.fade_between(heard(fade_out=30), heard(fade_in=5)) == 12
    assert sound.fade_between(heard(fade_out=2), heard(fade_in=3)) == 3
    assert sound.fade_between(None, heard()) is None


def test_beats_line_up():
    a, b = heard(fade_out=4), heard(bpm=125.0, beat_in=0.3, fade_in=2)
    m = sound.beat_mix(a, b)
    assert m["fade"] == 8 and m["rate"] == pytest.approx(0.96)
    assert (m["at"] - 180) % 0.5 == 0 and m["at"] + 8 <= 196
    n = (m["from"] - 0.3) / (60 / 125)
    assert abs(n - round(n)) < 0.01 and m["from"] >= 1.9
    assert sound.beat_mix(a, heard(bpm=61.0))["rate"] == pytest.approx(120 / 122, abs=0.001)  # half time fits too
    assert sound.beat_mix(a, heard(bpm=100.0)) is None and sound.beat_mix(a, heard(steady=0.05)) is None


def test_two_queues(p):  # noqa: F811
    a, b = songs(3), [yt_track("x"), yt_track("y")]
    with pytest.raises(ValueError):
        p.swap_queues("tab1")
    p.play(a, start=1, requester="tab1", source={"href": "#/playlist/gym", "title": "Gym"})
    p.seek(42)
    p.swap_queues("tab1")
    assert not p.queue and p.snapshot()["other_queue"] == {"count": 2, "song": a[1].title, "cover": a[1].cover, "from": "Gym"}
    p.play(b, requester="tab1")
    p.seek(7)
    p.swap_queues("tab1")
    assert p.current.id == a[1].id and p.live_position() == pytest.approx(42, abs=0.5) and p.playing
    assert p.played_from(p.current)["title"] == "Gym"
    p.swap_queues("tab1")
    assert p.current.id == b[0].id and p.live_position() == pytest.approx(7, abs=0.5)
    kept = p.put_away()  # another profile takes over
    assert p.other is None
    p.bring_back(kept)
    assert p.other["queue"][0].id == a[0].id


def test_pitch_leaves_long_tracks_alone(p):  # noqa: F811
    p.play([yt_track("a", duration=200), yt_track("b", duration=4000)], requester="tab1")
    p.set_pitch(-3)
    assert p.snapshot()["pitch"] == -3 and not p.snapshot()["pitch_follows"]
    p.set_pitch(follows=True)
    assert p.snapshot()["pitch"] == 0 and p.snapshot()["pitch_follows"]
    p.next()
    assert not p.snapshot()["pitch_follows"]
    with pytest.raises(ValueError):
        p.set_pitch(20)


def _know(app, tid, **kw):
    sound.save(app.state.db, tid, heard(**kw))
    app.state.ear.heard()


def test_how_the_next_song_comes_in(client):
    app = client.app
    a, b = (yt_track(x).model_copy(update={"album": f"Album {x}"}) for x in "ab")
    _know(app, a.id, fade_out=6)
    _know(app, b.id)
    pl = app.state.player
    client.post("/api/player/play", json={"tracks": [a.model_dump(), b.model_dump()], "source": {"href": "#/playlist/zz", "title": "Party", "kind": "Playlist"}},
                headers={"X-Pulsar-Client": "t"})
    assert "fade" not in pl.auto_next()
    r = client.post("/api/player/smart-fade", json={"on": True})
    assert r.json() == {"on": True}, r.text
    assert pl.auto_next()["fade"] == 6 and pl.snapshot()["smart_fade"]
    client.put("/api/party", json={"href": "#/playlist/zz", "on": True})
    assert pl.auto_next()["mix"]["rate"] == 1
    client.put("/api/party", json={"href": "#/playlist/zz", "on": False})
    assert client.get("/api/party").json() == {"lists": []} and "mix" not in pl.auto_next()
    pl.queue[1] = pl.queue[1].model_copy(update={"album": "Album a"})
    assert pl.auto_next()["fade"] == 0  # the same album: the way it was made


def test_the_mood_picker(client):
    for i in range(20):
        t = yt_track(f"m{i}", f"Song {i}")
        client.app.state.db.like(t)
        _know(client.app, t.id, mood=i / 20, energy=(i * 7 % 20) / 20)
    d = client.get("/api/sound/map").json()
    assert d["heard"] == d["songs"] == len(d["dots"]) == 20
    got = client.get("/api/sound/mood", params={"x": 1, "y": 0.65, "count": 3}).json()["tracks"]
    assert "Song 19" in {t["title"] for t in got} and all(t["sound"]["bpm"] == 120 for t in got)


def test_tuned_radio(client):
    ear = client.app.state.ear
    mine = Track(id="yt:mine", source="youtube", title="Mine", artists=["Known"])
    client.app.state.db.like(mine)
    found = [Track(id=f"yt:{i}", source="youtube", title=str(i), artists=["Known" if i % 2 else f"New {i}"]) for i in range(10)]
    assert [t.id for t in ear.tune(found, 4)] == [t.id for t in found[:4]]
    client.put("/api/sound/radio", json={"new": 1})
    assert all(t.artists[0] != "Known" for t in ear.tune(found, 5))
    client.put("/api/sound/radio", json={"new": -1})
    got = ear.tune(found, 6)
    assert mine.id in {t.id for t in got} and sum(t.artists[0] == "Known" for t in got) >= 5
    ear.views = lambda: {f"yt:{i}": i * 1000 for i in range(10)}
    client.put("/api/sound/radio", json={"deep": 1})
    assert "yt:0" in {t.id for t in ear.tune(found, 3)}
    client.put("/api/sound/radio", json={"deep": -1})
    assert "yt:9" in {t.id for t in ear.tune(found, 3)}
    assert client.get("/api/sound/radio").json() == {"new": 0, "deep": -1, "loud": 0}
    assert view_count("1.6B views") == 1_600_000_000 and view_count("12,345") == 12345 and view_count(None) is None


INDEX = """# Index
- [1MORE Aero (ANC On)](./HypetheSonics/GRAS%20RA0045%20in-ear/1MORE%20Aero%20(ANC%20On)) by HypetheSonics on GRAS RA0045
- [Sony WH-1000XM4](./Rtings/over-ear/Sony%20WH-1000XM4) by Rtings
- [Sony WH-1000XM4](./oratory1990/over-ear/Sony%20WH-1000XM4) by oratory1990
"""
PRESET = "Preamp: -6.1 dB\nFilter 1: ON LSC Fc 105 Hz Gain -4.8 dB Q 0.70\nFilter 2: ON PK Fc 181.5 Hz Gain -5.2 dB Q 0.58\n"


def test_headphone_presets():
    index = headphones.read_index(INDEX)
    assert index[0]["path"] == "HypetheSonics/GRAS RA0045 in-ear/1MORE Aero (ANC On)"
    assert [h["by"] for h in headphones.find(index, "sony xm4")] == ["oratory1990", "Rtings"]
    assert headphones.find(index, "") == []
    got = headphones.read_profile(PRESET)
    assert got["preamp"] == -6.1 and got["bands"][0] == {"type": "lowshelf", "freq": 105, "gain": -4.8, "q": 0.7}
    with pytest.raises(headphones.HeadphoneError):
        headphones.read_profile("<html>")


def test_words_for_ffmpeg():
    assert version_filter(0.8, 0, True, False).startswith("aresample=44100,asetrate=35280") and "atempo" not in version_filter(0.8, 0, True, False)
    assert "atempo=1.25000" in version_filter(1.25, 0, False, False)
    assert "asetrate=88200" in version_filter(0.5, 12, False, True) and version_filter(0.5, 12, False, True).count("atempo") == 2


@pytest.mark.skipif(not ffmpeg_path(), reason="needs ffmpeg")
def test_a_slowed_version_is_a_new_song(client, tmp_path):
    src = tmp_path / "a.wav"
    subprocess.run([ffmpeg_path(), "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=12", str(src)], check=True)
    st = client.app.state
    st.downloads.path_for = lambda tid: src
    body = {"track": yt_track("a", "Night").model_dump(), "speed": 0.8, "follows": True, "echo": True, "name": "slowed + reverb"}
    t = client.post("/api/sound/version", json=body).json()["track"]
    assert t["title"] == "Night (slowed + reverb)" and t["duration"] == pytest.approx(15, abs=0.5) and t["source"] == "local"
    assert client.post("/api/sound/version", json={**body, "speed": 1, "echo": False}).status_code == 400
    assert client.post("/api/sound/version", json={**body, "track": yt_track("a", "Night").model_dump()}).json()["track"]["id"] != t["id"]


@pytest.mark.skipif(not ffmpeg_path(), reason="needs ffmpeg")
def test_listening_through_a_list(client, tmp_path):
    import time
    src = tmp_path / "a.wav"
    subprocess.run([ffmpeg_path(), "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=15", str(src)], check=True)
    st = client.app.state
    st.downloads.path_for = lambda tid: str(src)
    r = client.post("/api/sound/listen", json={"ids": ["yt:a", "yt:b"]}).json()
    assert r["total"] == 2 and r["running"]
    for _ in range(100):
        if not (job := client.get("/api/sound/listen").json()["job"])["running"]:
            break
        time.sleep(0.1)
    assert job["done"] == 2 and set(st.ear.all()) == {"yt:a", "yt:b"}
    assert client.post("/api/sound/listen", json={"ids": ["yt:a"]}).json()["total"] == 0


@needs_node
def test_engine_lines_the_beats_up(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + """
      const e = new Engine(main, {}), spare = e.spare;
      spare.seekable = { length: 1, start: () => 0, end: () => 200 };
      const mix = { at: 180, from: 1.5, rate: 0.96, fade: 0.5 };
      const s = st(1, A);
      s.auto_next.mix = mix;
      e.sync(s, true);
      main.at(120);
      assert.equal(spare.src, "");
      main.at(155);
      assert.match(spare.src, /bbbb/);
      spare.dispatchEvent(new Event("loadedmetadata"));
      assert.equal(spare.currentTime, 1.5, "starts on its own beat");
      assert.equal(spare.playbackRate, 0.96, "at the tempo of the song that's ending");
      main.at(179.8);
      assert.equal(e.audio, main);
      await wait(300);
      assert.equal(e.audio, spare, "comes in exactly on the beat, not when the browser next says where it is");
      e.sync({ ...st(2, B), speed: 1, speeds: [1, 1] }, true);
      assert.equal(spare.playbackRate, 0.96, "the server's speed doesn't jolt it");
      await wait(1400);
      assert.ok(spare.playbackRate > 0.96 && spare.playbackRate < 1, `easing back (${spare.playbackRate})`);
      clearInterval(e.gliding);
      console.log("ok");
    """)


@needs_node
def test_engine_smart_fade_and_pitch(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + """
      const e = new Engine(main, {}), spare = e.spare;
      const s = st(1, A, { crossfade: 6, pitch: -2, pitch_follows: false });
      s.auto_next.fade = 0;
      e.sync(s, true);
      assert.equal(e.pitch, -2);
      assert.equal(main.preservesPitch, true);
      main.at(196);
      assert.equal(e.audio, main, "a hard ending goes straight on, whatever the usual crossfade is");
      e.sync({ ...s, version: 2, pitch: 0, pitch_follows: true, auto_next: { ...s.auto_next, fade: 5 } }, true);
      assert.equal(spare.preservesPitch, false, "like a record");
      main.at(196);
      assert.equal(e.audio, spare);
      e.stopFade();
      console.log("ok");
    """)


@needs_node
def test_the_curve(tmp_path):
    run_js(tmp_path, """
      import assert from "node:assert/strict";
      globalThis.localStorage = { d: {}, getItem(k) { return this.d[k] ?? null; }, setItem(k, v) { this.d[k] = v; } };
      const E = await import("@WEB@/eq.js");
      const eq = E.saveEq({ on: true, mode: "curve", curve: [{ type: "peaking", freq: 1000, gain: 6, q: 1 }, { type: "nonsense", freq: 5, gain: 99, q: 0 }], headphones: "Mine" });
      assert.deepEqual(eq.curve[1], { type: "peaking", freq: 20, gain: 12, q: 0.2 });
      const specs = E.filterSpecs({ ...eq, curve: eq.curve.slice(0, 1) });
      assert.equal(specs.length, 10);
      assert.ok(Math.abs(E.curveDb(specs, 1000) - 6) < 0.001 && E.curveDb(specs, 30) < 0.1);
      assert.ok(Math.abs(E.preampDb({ ...eq, curve: eq.curve.slice(0, 1) }) + 6) < 0.2, "room for the boost");
      assert.equal(E.preampDb({ ...eq, on: false }), 0);
      assert.ok(E.filterSpecs({ ...eq, on: false }).every((f) => !f.gain));
      E.saveListEq("#/liked", eq);
      assert.equal(E.eqFor("#/liked").headphones, "Mine");
      const { view } = await import("@WEB@/listview.js");
      const t = [{ sound: { energy: 0.9, bpm: 90, key: 3 } }, {}, { sound: { energy: 0.1, bpm: 170, key: 1 } }];
      assert.deepEqual(view(t, { sort: "calm" }), [2, 0, 1]);
      assert.deepEqual(view(t, { sort: "tempo", desc: true }), [2, 0, 1]);
      console.log("ok");
    """)
