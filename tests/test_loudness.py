"""Even out volume and the equalizer.

The server measures songs with ffmpeg (tested here with real tones at known volumes) and
keeps the numbers. Turning songs up and down, and the equalizer, happen in the browser:
loudness.js, eq.js and engine.js run under Node with stand-in audio players and a stand-in
Web Audio (skipped when Node isn't installed). Real sound can't be checked here.
"""
import asyncio
import json
import shutil
import subprocess
import time
from pathlib import Path

import httpx
import pytest

from pulsar.loudness import Loudness, measure_file, parse_ebur128
from pulsar.player import NORMALIZE_LEVELS, Player, normalize_pref
from tests.test_crossfade import FAKE_BROWSER, WINDOWS_UA
from tests.test_shelf_arrows import needs_node, run_js

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg needed to make test audio")

SUMMARY = """
[Parsed_ebur128_0 @ 0x1] Summary:

  Integrated loudness:
    I:          -9.3 LUFS
    Threshold: -19.4 LUFS

  Loudness range:
    LRA:         5.1 LU

  True peak:
    Peak:        0.4 dBFS
"""


def tone(path: Path, db: float, seconds: int = 4) -> Path:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                    "-af", f"volume={db}dB", str(path)], check=True)
    return path


def wait_for(fn, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError("timed out")


# ---------- measuring ----------
def test_parse_ebur128_summary():
    assert parse_ebur128(SUMMARY) == (-9.3, 0.4)
    assert parse_ebur128(SUMMARY.replace("-9.3", "-inf").replace("0.4 dBFS", "-inf dBFS")) == (-70.0, -70.0)
    assert parse_ebur128("ffmpeg fell over") is None


@needs_ffmpeg
def test_measures_real_audio(tmp_path):
    loud = measure_file(str(tone(tmp_path / "loud.wav", 12)))
    quiet = measure_file(str(tone(tmp_path / "quiet.wav", 0)))
    assert loud and quiet
    assert abs((loud[0] - quiet[0]) - 12) < 0.5, "12 dB louder measures 12 LU louder"
    assert abs((loud[1] - quiet[1]) - 12) < 0.5
    assert measure_file(str(tmp_path / "missing.wav")) is None


def test_local_song_is_measured_once(client):
    tid = client.get("/api/library?q=first").json()["tracks"][0]["id"]
    first = client.get(f"/api/loudness/{tid}").json()
    assert first.get("pending") or "lufs" in first
    got = wait_for(lambda: (r := client.get(f"/api/loudness/{tid}").json()).get("lufs") is not None and r)
    assert -40 < got["lufs"] < -10 and got["peak"] < 0
    assert client.app.state.db.get_loudness(tid)["lufs"] == got["lufs"]


def test_loudness_route_refuses_unknown_sources(client):
    assert client.get("/api/loudness/http:evil").status_code == 400
    # SoundCloud songs are measured once their copy is on disk; until then, nothing to do
    assert client.get("/api/loudness/sc:123").json() == {"id": "sc:123", "unknown": True}


def test_failed_measurement_is_not_retried_for_a_while(client):
    db = client.app.state.db
    db.save_loudness("yt:brokenbroke", None, None)
    assert client.get("/api/loudness/yt:brokenbroke").json() == {"id": "yt:brokenbroke", "unknown": True}


@needs_ffmpeg
def test_youtube_song_is_fetched_in_slices_and_measured(client, tmp_path, monkeypatch):
    import pulsar.loudness as L
    monkeypatch.setattr(L, "YT_SLICE", 64 * 1024)  # several slices for a small file
    audio = tone(tmp_path / "yt.wav", 6, seconds=3).read_bytes()
    ranges = []

    def handler(req):
        start, end = (int(x) for x in req.headers["range"].removeprefix("bytes=").split("-"))
        ranges.append(start)
        chunk = audio[start:end + 1]
        return httpx.Response(206, content=chunk, headers={"Content-Range": f"bytes {start}-{start + len(chunk) - 1}/{len(audio)}"})

    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client.get("/api/loudness/yt:abcdefghijk")
    got = wait_for(lambda: (r := client.get("/api/loudness/yt:abcdefghijk").json()).get("lufs") is not None and r)
    assert len(ranges) > 2 and ranges[0] == 0
    assert -30 < got["lufs"] < 0
    assert not list((client.app.state.settings.data_dir / "tmp").glob("measure-*")), "the temporary copy is gone"


def test_playing_a_song_measures_it_and_the_next(client):
    lib = client.get("/api/library").json()["tracks"]
    client.post("/api/player/play", json={"tracks": lib, "start": 0}, headers={"X-Pulsar-Client": "t"})
    db = client.app.state.db
    wait_for(lambda: all(db.get_loudness(t["id"]) for t in lib))


# ---------- the setting ----------
def test_normalize_setting(client, tmp_path):
    p = client.app.state.player
    assert p.normalize == "normal" and client.get("/api/player").json()["normalize"] == "normal"
    r = client.post("/api/player/normalize", json={"level": "loud"}).json()
    assert r["normalize"] == "loud" and client.get("/api/player").json()["normalize"] == "loud"
    assert client.post("/api/player/normalize", json={"level": "max"}).status_code == 400
    from pulsar.player import load_prefs
    assert load_prefs(client.app.state.settings.data_dir)["normalize"] == "loud"
    assert normalize_pref({}) == "normal" and normalize_pref({"normalize": "off"}) == "off"
    assert normalize_pref({"normalize": "deafening"}) == "normal"
    assert set(NORMALIZE_LEVELS) == {"off", "quiet", "normal", "loud"}


def test_settings_page_has_the_controls(client):
    views = client.get("/js/views.js").text
    assert "data-normalize" in views and "eqHTML()" in views and "wireEq(main)" in views
    assert client.get("/js/eq.js").status_code == 200 and client.get("/js/loudness.js").status_code == 200


# ---------- the arithmetic (browser) ----------
@needs_node
def test_gain_math(tmp_path):
    out = run_js(tmp_path, """
      const L = await import("@WEB@/loudness.js");
      console.log(JSON.stringify({
        loud: L.gainDb({ lufs: -8, peak: 0.5 }, "normal"),          // turned down 6 dB
        quietSong: L.gainDb({ lufs: -20, peak: -10 }, "normal"),    // up 6 dB: room under the peak
        peakLimited: L.gainDb({ lufs: -20, peak: -3 }, "normal"),   // only 2 dB of room
        noRoom: L.gainDb({ lufs: -20, peak: 0.2 }, "normal"),       // no room at all: left as is
        quietMode: L.gainDb({ lufs: -8, peak: 0 }, "quiet"),
        loudMode: L.gainDb({ lufs: -8, peak: 0 }, "loud"),
        off: L.gainDb({ lufs: -8, peak: 0 }, "off"),
        unknown: [L.gainDb(null, "normal"), L.gainDb({}, "normal"), L.gainDb({ lufs: -70, peak: -70 }, "normal")],
        capped: [L.gainDb({ lufs: -40, peak: -30 }, "loud"), L.gainDb({ lufs: 20, peak: 0 }, "quiet")],
        toGain: [L.dbToGain(0), Math.round(L.dbToGain(-6) * 1000) / 1000, Math.round(L.dbToGain(6) * 1000) / 1000],
        slider: [0, 0.02, 0.5, 1, 2, NaN].map(L.curve),
        guess: [L.gainDb(L.guessFor("yt:x"), "normal"), L.gainDb(L.guessFor("pod:x"), "normal")],
      }));
    """)
    r = json.loads(out)
    assert r["loud"] == -6 and r["quietSong"] == 6 and r["peakLimited"] == 6 and r["noRoom"] == 6, "the limiter catches the few peaks that go over"
    assert r["quietMode"] == -11 and r["loudMode"] == -3 and r["off"] == 0
    assert r["unknown"] == [0, 0, 0]
    assert r["capped"] == [9, -20]
    assert r["toGain"] == [1, 0.501, 1.995]
    assert r["slider"] == [0, 0.0004, 0.25, 1, 1, 0], "near silent at the bottom"
    assert r["guess"] == [-4.5, 0], "a song nobody measured yet is never the loud one"


@needs_node
def test_eq_presets_and_storage(tmp_path):
    out = run_js(tmp_path, """
      const m = new Map();
      globalThis.localStorage = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) };
      const events = [];
      globalThis.window = { dispatchEvent: (e) => events.push(e.detail) };
      globalThis.CustomEvent = class { constructor(t, o) { this.type = t; this.detail = o.detail; } };
      const E = await import("@WEB@/eq.js");
      const fresh = E.loadEq();
      const saved = E.saveEq({ on: true, preset: "bass", gains: E.presetGains("bass") });
      const again = E.loadEq();
      const specs = E.filterSpecs(again);
      const wild = E.saveEq({ on: true, preset: "custom", gains: [40, -40, 1.26, 0, 0, 0, 0, 0, 0, 0] });
      m.set("pulsar.eq", "{not json");
      console.log(JSON.stringify({
        fresh, again, events: events.length,
        types: specs.map((s) => s.type), freqs: specs.map((s) => s.freq), gains: specs.map((s) => s.gain),
        offGains: E.filterSpecs({ ...again, on: false }).map((s) => s.gain),
        preamp: [E.preampDb(again), E.preampDb({ on: false, gains: again.gains }), E.preampDb({ on: true, gains: E.presetGains("bass-cut") })],
        wild: wild.gains.slice(0, 3),
        match: [E.matchPreset(E.presetGains("rock")), E.matchPreset([1, 0, 0, 0, 0, 0, 0, 0, 0, 0])],
        broken: E.loadEq(),
        presetsOk: E.PRESETS.every((p) => p.gains.length === 10 && p.gains.every((g) => Math.abs(g) <= E.RANGE)),
        labels: [E.bandLabel(62), E.bandLabel(1000), E.bandLabel(16000)],
      }));
    """)
    r = json.loads(out)
    assert r["fresh"] == {"on": False, "preset": "flat", "gains": [0] * 10}
    assert r["again"]["on"] and r["again"]["preset"] == "bass" and r["events"] == 2
    assert r["types"][0] == "lowshelf" and r["types"][-1] == "highshelf" and set(r["types"][1:-1]) == {"peaking"}
    assert r["freqs"] == [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
    assert r["gains"][:3] == [6, 5, 4] and r["offGains"] == [0] * 10
    assert r["preamp"] == [-6, 0, 0], "boosts are made room for; cuts need none"
    assert r["wild"] == [12, -12, 1.5]
    assert r["match"] == ["rock", "custom"]
    assert r["broken"]["preset"] == "flat"
    assert r["presetsOk"] and r["labels"] == ["62", "1k", "16k"]


# Web Audio stand-in: records the graph and every gain change.
FAKE_WEB_AUDIO = """
class Param { constructor(v) { this.value = v; } setValueAtTime(v) { this.value = v; } setTargetAtTime(v) { this.value = v; } }
class Node { constructor(kind) { this.kind = kind; this.out = []; } connect(n) { this.out.push(n); return n; } }
class FakeCtx {
  constructor() { this.state = "running"; this.currentTime = 0; this.destination = new Node("speakers"); this.made = []; }
  make(kind, extra = {}) { const n = Object.assign(new Node(kind), extra); this.made.push(n); return n; }
  createAnalyser() { return this.make("analyser", { fftSize: 0, frequencyBinCount: 128, getByteFrequencyData() {} }); }
  createGain() { return this.make("gain", { gain: new Param(1) }); }
  createBiquadFilter() { return this.make("filter", { type: "", frequency: new Param(0), Q: new Param(0), gain: new Param(0) }); }
  createDynamicsCompressor() { return this.make("squeeze", Object.fromEntries(["threshold", "knee", "ratio", "attack", "release"].map((k) => [k, new Param(0)]))); }
  createDelay() { return this.make("delay", { delayTime: new Param(0) }); }
  createChannelSplitter() { return this.make("split"); }
  createChannelMerger() { return this.make("merge"); }
  createMediaElementSource(el) { return this.make("source", { el }); }
  resume() { this.state = "running"; return Promise.resolve(); }
  suspend() { this.state = "suspended"; return Promise.resolve(); }
}
globalThis.window.AudioContext = FakeCtx;
globalThis.EVEN = "normal";  // test_crossfade.py has it off
globalThis.AudioContext = FakeCtx;
globalThis.requestAnimationFrame = () => 0;
const LEVELS = { "yt:aaaaaaaaaaa": { lufs: -8, peak: 0 }, "yt:bbbbbbbbbbb": { lufs: -20, peak: -10 } };
globalThis.fetch = async (url) => {
  posts.push(String(url));
  const m = String(url).match(/loudness\\/(.+)$/);
  const body = m ? (LEVELS[decodeURIComponent(m[1])] ?? { unknown: true }) : {};
  return { status: 200, ok: true, json: async () => body };
};
"""


@needs_node
def test_engine_levels_songs_and_runs_the_equalizer(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + FAKE_WEB_AUDIO + """
      const e = new Engine(main, {});
      const spare = e.spare;
      e.sync(st(1, A), true);
      await wait(20);
      // before Web Audio starts, a loud song is turned down with the player's own volume
      assert.ok(Math.abs(main.volume - 0.64 * 0.501) < 0.001, `turned down 6 dB (${main.volume})`);
      // Web Audio starts: the levellers take over and the player's own volume goes back
      e.setupAnalyser();
      assert.ok(Math.abs(main.volume - 0.64) < 1e-9);
      const g = e.gains.get(main), gs = e.gains.get(spare);
      assert.ok(Math.abs(g.gain.value - 0.501) < 0.001, "leveller turns it down 6 dB");
      assert.equal(e.filters.length, 10);
      assert.equal(g.out[0], e.preamp, "player -> leveller -> preamp");
      assert.equal(e.filters[9].out[0], e.effects.input, "-> 10 bands -> pitch, room, night, mono, balance");
      assert.equal(e.effects.output.out[0], e.limiter, "-> limiter");
      assert.equal(e.limiter.out[0], e.analyser, "-> analyser");
      assert.equal(e.limiter.threshold.value, 0, "only what would clip");
      assert.equal(e.analyser.out[0], e.ctx.destination);
      // the next song is quiet: it's turned up as it loads in the spare player
      main.at(175);
      await wait(20);
      assert.ok(Math.abs(gs.gain.value - 1.995) < 0.01, `quiet song turned up 6 dB (${gs.gain.value})`);
      // Even out volume off: both back to as made
      e.sync(st(2, A, { normalize: "off" }), true);
      assert.equal(g.gain.value, 1);
      assert.equal(gs.gain.value, 1);
      e.sync(st(3, A, { normalize: "quiet" }), true);
      assert.ok(Math.abs(g.gain.value - 10 ** (-11 / 20)) < 0.001);
      // the equalizer follows this device's setting
      localStorage.setItem("pulsar.eq", JSON.stringify({ on: true, preset: "bass", gains: [6, 5, 4, 2, 0, 0, 0, 0, 0, 0] })); e.setEq();
      assert.equal(e.filters[0].gain.value, 6);
      assert.equal(e.filters[0].type, "lowshelf");
      assert.equal(e.filters[0].frequency.value, 31);
      assert.ok(Math.abs(e.preamp.gain.value - 0.501) < 0.001, "turned down by the biggest boost");
      localStorage.setItem("pulsar.eq", JSON.stringify({ on: false, preset: "bass", gains: [6, 5, 4, 2, 0, 0, 0, 0, 0, 0] })); e.setEq();
      assert.equal(e.filters[0].gain.value, 0);
      assert.equal(e.preamp.gain.value, 1);
      console.log("ok");
    """)


@needs_node
def test_engine_glides_to_a_late_measurement(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + FAKE_WEB_AUDIO + """
      let release;
      const gate = new Promise((r) => (release = r));
      const realFetch = globalThis.fetch;
      globalThis.fetch = async (url) => { await gate; return realFetch(url); };
      const e = new Engine(main, {});
      e.setupAnalyser();
      e.sync(st(1, A), true);
      assert.ok(Math.abs(e.gains.get(main).gain.value - 0.596) < 0.001, "not known yet: like most songs, 4.5 dB down");
      const gain = e.gains.get(main).gain, was = gain.setTargetAtTime.bind(gain);
      let glided = 0;
      gain.setTargetAtTime = (v, t, over) => { glided = over; was(v); };
      main.at(40);  // the measurement shows up 40 seconds into the song
      release();
      await wait(20);
      assert.ok(Math.abs(e.gains.get(main).gain.value - 0.501) < 0.001, "it gets there");
      assert.ok(glided >= 1, "slowly, in the middle of a song");
      // the next time it plays, it's known straight away
      e.sync(st(2, B), true);
      e.sync(st(3, A), true);
      await wait(20);
      assert.ok(Math.abs(e.gains.get(e.audio).gain.value - 0.501) < 0.001);
      console.log("ok");
    """)


def test_the_volume_you_had_sounds_the_same_after_the_slider_changed(tmp_path):
    from pulsar.player import load_prefs, rescale_volumes, save_prefs, volume_pref
    save_prefs(tmp_path, {"volume": 0.25, "shuffle": True})
    (tmp_path / "alarm.json").write_text(json.dumps({"on": True, "volume": 0.64}), encoding="utf-8")
    for _ in range(2):  # and only once
        rescale_volumes(tmp_path)
        assert volume_pref(load_prefs(tmp_path)) == 0.5 and load_prefs(tmp_path)["shuffle"] is True
        assert json.loads((tmp_path / "alarm.json").read_text("utf-8")) == {"on": True, "volume": 0.8}


@needs_node
def test_the_sound_graph_sleeps_when_nothing_plays(tmp_path):
    """Silence costs as much to work out as music. It's awake again before the next note."""
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + FAKE_WEB_AUDIO + """
      const real = setTimeout;
      globalThis.setTimeout = (f, ms, ...a) => real(f, ms === 10000 ? 40 : ms, ...a);  // ten seconds, sooner
      const e = new Engine(main, {});
      e.sync(st(1, A), true);
      e.setupAnalyser();
      main.pause();
      assert.equal(e.ctx.state, "running", "not the moment you pause");
      await e.play();
      await wait(80);
      assert.equal(e.ctx.state, "running", "you kept playing");
      main.pause();
      await wait(80);
      assert.equal(e.ctx.state, "suspended");
      let order = [];
      const resume = e.ctx.resume.bind(e.ctx), play = main.play.bind(main);
      e.ctx.resume = () => { order.push("awake"); return resume(); };
      main.play = () => { order.push("play"); return play(); };
      await e.play();
      assert.deepEqual(order, ["awake", "play"]);
      console.log("ok");
    """)
