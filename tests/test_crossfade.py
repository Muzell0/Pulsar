"""Gapless playback and crossfade.

The server side (the setting, and which song plays next on its own) is tested directly.
The fading itself happens in the browser, so engine.js runs under Node with stand-in
audio players (skipped when Node isn't installed). Real sound can't be checked here.
"""
import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pulsar.app import create_app
from pulsar.player import CROSSFADE_MAX, Player, crossfade_pref, load_prefs, save_prefs
from tests.conftest import FakeSoundCloud, yt_track

WEB = Path(__file__).resolve().parent.parent / "pulsar" / "web" / "js"


@pytest.fixture
def p():
    player = Player()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    player.connect("tab1", "Laptop")
    yield player
    loop.close()


def songs(n):
    return [yt_track(f"c{i}", f"C{i}", duration=180 + i) for i in range(n)]


# ---------- the setting ----------
def test_crossfade_setting_checks_and_saves(p, tmp_path):
    saved = {}
    p.on_prefs = saved.update
    assert p.crossfade == 0 and p.snapshot()["crossfade"] == 0
    p.set_crossfade(6)
    assert p.crossfade == 6 and saved == {"crossfade": 6} and p.snapshot()["crossfade"] == 6
    v = p.version
    p.set_crossfade(6)  # same again: nothing to tell anyone
    assert p.version == v
    for bad in (-1, CROSSFADE_MAX + 0.5, 100):
        with pytest.raises(ValueError):
            p.set_crossfade(bad)
    p.set_crossfade(0)
    assert p.crossfade == 0 and saved == {"crossfade": 0}


def test_crossfade_pref_ignores_nonsense(tmp_path):
    assert crossfade_pref({}) == 0
    assert crossfade_pref({"crossfade": 4.25}) == 4.2
    assert crossfade_pref({"crossfade": "lots"}) == 0
    assert crossfade_pref({"crossfade": 99}) == 0
    assert crossfade_pref({"crossfade": None}) == 0
    save_prefs(tmp_path, {"shuffle": True})
    save_prefs(tmp_path, {"crossfade": 8})
    assert load_prefs(tmp_path) == {"shuffle": True, "crossfade": 8}  # one doesn't wipe the other


# ---------- which song follows on its own ----------
def test_auto_next_follows_the_queue(p):
    assert p.auto_next() is None and p.snapshot()["auto_next"] is None
    tracks = songs(3)
    p.play(tracks, requester="tab1")
    assert p.auto_next() == {"index": 1, "id": tracks[1].id, "external": False}
    p.jump(2)
    assert p.auto_next() is None  # last song: the music stops after it
    p.set_repeat("all")
    assert p.auto_next()["index"] == 0
    p.set_repeat("one")
    assert p.auto_next() is None  # the same song again: restarts the usual way
    p.set_repeat("off")
    p.jump(0)
    p.set_sleep(end_of_song=True)
    assert p.auto_next() is None  # the sleep timer stops the music at the end of this song
    p.set_sleep()
    assert p.snapshot()["auto_next"]["id"] == tracks[1].id


def test_auto_next_follows_queue_changes(p):
    tracks = songs(3)
    p.play(tracks, requester="tab1")
    extra = yt_track("zz", "Next up")
    p.play_next([extra])
    assert p.auto_next()["id"] == extra.id
    p.remove(1)
    assert p.auto_next()["id"] == tracks[1].id


def test_auto_next_says_when_spotify_plays_it(p):
    tracks = songs(2)
    p.router = lambda t: "spotify" if t.id == tracks[1].id else None
    p.play(tracks, requester="tab1")
    assert p.auto_next() == {"index": 1, "id": tracks[1].id, "external": True}

    def broken(t):
        raise RuntimeError("Spotify hiccup")
    p.router = broken
    assert p.auto_next()["external"] is False


def test_ended_moves_to_the_song_auto_next_named(p):
    tracks = songs(3)
    p.play(tracks, requester="tab1")
    nxt = p.auto_next()
    p.ended("tab1")
    assert p.current.id == nxt["id"] and p.position == 0 and p.playing


# ---------- over HTTP ----------
def test_crossfade_over_http_and_remembered(client, settings, fake_yt):
    assert client.get("/api/player").json()["crossfade"] == 0
    r = client.post("/api/player/crossfade", json={"seconds": 5}).json()
    assert r["ok"] and r["crossfade"] == 5
    assert client.get("/api/player").json()["crossfade"] == 5
    assert client.post("/api/player/crossfade", json={"seconds": 13}).status_code == 400
    assert client.post("/api/player/crossfade", json={"seconds": -2}).status_code == 400
    app2 = create_app(settings, youtube=fake_yt, soundcloud=FakeSoundCloud(), scan_on_start=False)
    with TestClient(app2) as c2:
        assert c2.get("/api/player").json()["crossfade"] == 5  # survives a restart
    assert client.post("/api/player/crossfade", json={"seconds": 0}).json()["crossfade"] == 0


def test_snapshot_names_the_next_song(client):
    tracks = [t.model_dump() for t in songs(2)]
    client.post("/api/player/play", json={"tracks": tracks})
    s = client.get("/api/player").json()
    assert s["auto_next"] == {"index": 1, "id": tracks[1]["id"], "external": False}


# ---------- the browser side, under Node ----------
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="Node.js needed to run the app's JavaScript")


def run_js(tmp_path, body: str) -> str:
    """Run an ES module with the app's js/ folder importable as ./js/..., return its output."""
    script = tmp_path / "check.mjs"
    script.write_text(body.replace("@WEB@", WEB.as_uri()), encoding="utf-8")
    r = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr or r.stdout
    return r.stdout


@needs_node
def test_crossfade_math(tmp_path):
    out = run_js(tmp_path, """
      import * as cf from "@WEB@/crossfade.js";
      const g0 = cf.fadeGains(0), g5 = cf.fadeGains(0.5), g1 = cf.fadeGains(1);
      console.log(JSON.stringify({
        off: cf.fadeLength(0, 200, 200), six: cf.fadeLength(6, 200, 200), capped: cf.fadeLength(40, 200, 200),
        shortSong: cf.fadeLength(12, 15, 200), shortNext: cf.fadeLength(12, 200, 9), tiny: cf.fadeLength(6, 1, 200),
        unknown: cf.fadeLength(6, NaN, undefined),
        g0: [g0.out, g0.in], g1: [Math.round(g1.out * 1e6) / 1e6, g1.in], power: g5.out ** 2 + g5.in ** 2,
        clamp: [cf.fadeGains(-3).in, cf.fadeGains(7).in],
        preload: [cf.shouldPreload(40, 6), cf.shouldPreload(36, 6), cf.shouldPreload(NaN, 6)],
        start: [cf.shouldStartFade(7, 6), cf.shouldStartFade(6, 6), cf.shouldStartFade(3, 0), cf.shouldStartFade(0, 6)],
        next: [
          cf.upNext({ auto_next: { index: 1, id: "b", external: false }, queue: [{ id: "a" }, { id: "b" }] })?.id ?? null,
          cf.upNext({ auto_next: { index: 1, id: "b", external: true }, queue: [{ id: "a" }, { id: "b" }] }),
          cf.upNext({ auto_next: { index: 1, id: "b", external: false }, queue: [{ id: "a" }, { id: "x" }] }),
          cf.upNext({ auto_next: null, queue: [] }),
        ],
        words: [cf.crossfadeWords(0), cf.crossfadeWords(1), cf.crossfadeWords(6)],
      }));
    """)
    r = json.loads(out)
    assert r["off"] == 0 and r["six"] == 6 and r["capped"] == 12
    assert r["shortSong"] == 5 and r["shortNext"] == 3 and r["tiny"] == 0 and r["unknown"] == 6
    assert r["g0"] == [1, 0] and r["g1"] == [0, 1] and abs(r["power"] - 1) < 1e-9
    assert r["clamp"] == [0, 1]
    assert r["preload"] == [False, True, False]
    assert r["start"] == [False, True, False, False]
    assert r["next"] == ["b", None, None, None]
    assert r["words"] == ["Off", "1 second", "6 seconds"]


# Stand-ins for the browser: audio players, fetch, storage. Enough for engine.js and api.js.
FAKE_BROWSER = """
import assert from "node:assert/strict";
const posts = [];
class FakeAudio extends EventTarget {
  constructor() { super(); this.attrs = {}; this.paused = true; this.ended = false; this.currentTime = 0;
    this.duration = NaN; this.readyState = 0; this.volume = 1; this.seekable = { length: 0 }; this.plays = 0; }
  get src() { return this.attrs.src ?? ""; }
  set src(v) { this.attrs.src = v; this.currentTime = 0; this.ended = false; this.readyState = 4; this.duration = 200; }
  getAttribute(k) { return this.attrs[k] ?? null; }
  removeAttribute(k) { delete this.attrs[k]; this.readyState = 0; }
  load() {}
  play() { this.plays += 1; if (this.paused) { this.paused = false; this.dispatchEvent(new Event("playing")); } return Promise.resolve(); }
  pause() { if (!this.paused) { this.paused = true; this.dispatchEvent(new Event("pause")); } }
  after() {}
  at(t) { this.currentTime = t; this.dispatchEvent(new Event("timeupdate")); }
  finish() { this.currentTime = this.duration; this.paused = true; this.ended = true; this.dispatchEvent(new Event("ended")); }
}
const memory = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) }; };
globalThis.location = new URL("http://pulsar.test/");
globalThis.history = { replaceState() {} };
globalThis.localStorage = memory();
globalThis.sessionStorage = memory();
globalThis.document = { querySelector: () => null, createElement: () => new FakeAudio(), hidden: false };
globalThis.window = { addEventListener() {}, removeEventListener() {} };
Object.defineProperty(globalThis, "navigator", { value: { userAgent: "@UA@", platform: "Win32", maxTouchPoints: 0 }, configurable: true });
globalThis.fetch = async (url, opts = {}) => { posts.push(String(url)); return { status: 200, ok: true, json: async () => ({}) }; };
const { Engine } = await import("@WEB@/engine.js");
const ended = () => posts.filter((u) => u === "/api/player/ended").length;
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const A = { id: "yt:aaaaaaaaaaa", duration: 200 }, B = { id: "yt:bbbbbbbbbbb", duration: 200 }, C = { id: "yt:ccccccccccc", duration: 200 };
const st = (version, current, extra = {}) => {
  const queue = [A, B, C];
  const index = queue.indexOf(current);
  const nxt = queue[index + 1];
  return { version, current, queue, index, playing: true, position: 0, volume: 0.8, normalize: globalThis.EVEN ?? "off", crossfade: 0,
           auto_next: nxt ? { index: index + 1, id: nxt.id, external: false } : null, ...extra };
};
const main = new FakeAudio();
"""

WINDOWS_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"


@needs_node
def test_engine_gapless_handoff(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + """
      const e = new Engine(main, {});
      const spare = e.spare;
      assert.ok(spare, "a second player exists off iPhone");
      e.sync(st(1, A), true);
      assert.match(main.src, /aaaa/);
      assert.equal(main.paused, false);
      main.at(100);
      assert.equal(spare.src, "", "nothing loads early");
      main.at(175);
      assert.match(spare.src, /bbbb/, "the next song loads in the last 30 seconds");
      assert.equal(spare.paused, true);
      main.finish();
      assert.equal(e.audio, spare, "the spare player took over");
      assert.equal(spare.paused, false);
      assert.equal(ended(), 1, "the server heard the song ended (once)");
      assert.equal(main.src, "", "the old player let go of its song");
      // a message sent before the server heard must not drag us back to the old song
      e.sync(st(1, A), true);
      assert.equal(e.audio, spare);
      assert.match(spare.src, /bbbb/);
      // the server catches up: nothing reloads
      const plays = spare.plays;
      e.sync(st(2, B), true);
      assert.equal(e.audio, spare);
      assert.match(spare.src, /bbbb/);
      assert.equal(spare.plays, plays);
      assert.equal(+spare.volume.toFixed(4), 0.64);
      // and the song after that loads into the other player
      spare.at(180);
      assert.match(main.src, /cccc/);
      console.log("ok");
    """)


@needs_node
def test_engine_crossfade(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + """
      const e = new Engine(main, {});
      const spare = e.spare;
      e.sync(st(1, A, { crossfade: 6 }), true);
      main.at(160);
      assert.equal(spare.src, "", "too early to load the next song");
      main.at(165);
      assert.match(spare.src, /bbbb/, "loads 30 seconds before the fade starts");
      main.at(199.4);  // 0.6 seconds left: the fade fits in what's left
      assert.equal(e.audio, spare);
      assert.equal(ended(), 1);
      assert.equal(main.paused, false, "the old song keeps playing while it fades");
      assert.ok(spare.volume < 0.2, "the new song starts quiet");
      await wait(300);
      assert.ok(spare.volume > 0.1 && spare.volume < 0.64, `fading in (${spare.volume})`);
      assert.ok(main.volume > 0.05 && main.volume < 0.64, `fading out (${main.volume})`);
      await wait(600);
      assert.equal(+spare.volume.toFixed(4), 0.64, "full volume after the fade");
      assert.equal(main.paused, true);
      assert.equal(main.src, "");
      main.finish();  // the old player's own end changes nothing now
      assert.equal(ended(), 1);
      console.log("ok");
    """)


@needs_node
def test_engine_pause_cuts_the_fade_and_skips_use_the_loaded_song(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + """
      const e = new Engine(main, {});
      const spare = e.spare;
      e.sync(st(1, A, { crossfade: 6 }), true);
      main.at(170);
      main.at(197);  // a 3-second fade starts
      assert.equal(e.audio, spare);
      e.setPlaying(false);
      assert.equal(spare.paused, true);
      assert.equal(main.paused, true, "pausing stops the song that was fading out too");
      assert.equal(main.src, "");
      assert.equal(e.fading, null);

      // skipping to the next song by hand uses the copy that's already loading
      const main2 = new FakeAudio();
      const e2 = new Engine(main2, {});
      const spare2 = e2.spare;
      e2.sync(st(1, A), true);
      main2.at(175);
      assert.match(spare2.src, /bbbb/);
      e2.sync(st(2, B), true);
      assert.equal(e2.audio, spare2);
      assert.equal(spare2.paused, false);
      assert.equal(main2.src, "");
      // skipping somewhere else loads it fresh
      e2.sync(st(3, C), true);
      assert.match(e2.audio.src, /cccc/);
      console.log("ok");
    """)


@needs_node
def test_engine_falls_back_when_the_next_song_is_not_ready(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + """
      const e = new Engine(main, {});
      // the next song plays in the Spotify app: nothing loads, the song ends the usual way
      e.sync(st(1, A, { auto_next: { index: 1, id: B.id, external: true } }), true);
      main.at(190);
      assert.equal(e.spare.src, "");
      main.finish();
      assert.equal(ended(), 1);
      assert.equal(e.audio, main);

      // the queue changed while the next song was loading: it loads the new one instead
      const m2 = new FakeAudio();
      const e2 = new Engine(m2, {});
      e2.sync(st(1, A), true);
      m2.at(180);
      assert.match(e2.spare.src, /bbbb/);
      e2.sync(st(2, A, { auto_next: { index: 2, id: C.id, external: false } }), true);
      m2.at(181);
      assert.match(e2.spare.src, /cccc/);
      // the spare player couldn't load it: the song ends the usual way
      e2.spare.dispatchEvent(new Event("error"));
      assert.equal(e2.spare.src, "");
      m2.at(185);
      assert.equal(e2.spare.src, "", "not tried again");
      const before = ended();
      m2.finish();
      assert.equal(ended(), before + 1);
      assert.equal(e2.audio, m2);
      console.log("ok");
    """)


@needs_node
def test_engine_on_iphone_keeps_one_player(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)") + """
      const e = new Engine(main, {});
      assert.equal(e.spare, null);
      e.sync(st(1, A, { crossfade: 6 }), true);
      main.at(197);
      assert.equal(e.audio, main);
      assert.equal(+main.volume.toFixed(4), 0.64);
      main.finish();
      assert.equal(ended(), 1);
      e.setVolume(0.3);
      assert.equal(+main.volume.toFixed(4), 0.09);
      console.log("ok");
    """)


@needs_node
def test_engine_pausing_says_paused_while_it_still_fades(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA).replace("posts.push(String(url));", "posts.push(String(url)); if (opts.body) said.push(JSON.parse(opts.body));").replace("const posts = [];", "const posts = [], said = [];") + """
      const e = new Engine(main, {});
      e.sync(st(7, A), true);
      main.at(50);
      e.setPlaying(false);
      assert.equal(main.paused, false, "it fades first");
      e.report(true);
      assert.deepEqual(said.at(-1), { position: 50, playing: false, version: 7 });
      console.log("ok");
    """)


@needs_node
def test_engine_sleep_timer_ends_in_silence(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + """
      const e = new Engine(main, {});
      e.sync(st(1, A, { sleep: { remaining: 1 } }), true);
      main.at(50);
      e.setDusk(0.1);
      assert.ok(main.volume < 0.07);
      e.sync(st(2, B, { sleep: { remaining: 1 } }), true);
      assert.ok(e.audio.volume < 0.07, "a new song doesn't come in at full volume");
      e.audio.at(20);
      e.setDusk(0);
      let loudest = 0;
      const v = e.audio, at = Object.getOwnPropertyDescriptor(v, "volume").value;
      let now = at;
      Object.defineProperty(v, "volume", { get: () => now, set: (x) => { now = x; if (!v.paused) loudest = Math.max(loudest, x); } });
      e.sync(st(3, B, { playing: false, position: 20 }), true);
      await wait(600);
      assert.equal(v.paused, true);
      assert.equal(loudest, 0, "nothing is heard once it has faded out");
      e.sync(st(4, B, { position: 20 }), true);
      await wait(600);
      assert.equal(+v.volume.toFixed(4), 0.64, "and the next time it plays as loud as before");
      console.log("ok");
    """)


@needs_node
def test_engine_starts_in_the_middle_of_a_song_that_still_downloads(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + """
      const e = new Engine(main, {});
      e.sync(st(1, A, { position: 45 }), true);
      main.dispatchEvent(new Event("loadedmetadata"));
      assert.match(main.src, /whole/, "a stream can't jump, so it gets the whole song");
      assert.equal(main.currentTime, 0);
      main.seekable = { length: 1, start: () => 0, end: () => 200 };
      main.dispatchEvent(new Event("loadedmetadata"));
      assert.equal(main.currentTime, 45);
      assert.equal(main.paused, false);
      console.log("ok");
    """)


@needs_node
def test_engine_waits_for_a_preview_on_iphones(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)") + """
      const e = new Engine(main, {});
      e.sync(st(1, A), true);
      main.at(40);
      e.hold(true);
      assert.equal(main.paused, true);
      e.sync(st(2, A), true);
      assert.equal(main.paused, true, "still listening to the other song");
      e.hold(false);
      assert.equal(main.paused, false);
      assert.ok(!posts.includes("/api/player/pause"), "other devices don't see a pause");
      e.hold(true);
      e.sync(st(3, A, { playing: false }), true);
      e.hold(false);
      assert.equal(main.paused, true, "paused meanwhile: it stays paused");
      console.log("ok");
    """)


@needs_node
def test_engine_hurries_through_pauses_in_podcasts(tmp_path):
    run_js(tmp_path, FAKE_BROWSER.replace("@UA@", WINDOWS_UA) + """
      const e = new Engine(main, {}), P = { ...A, spoken: true };
      main.playbackRate = 1;
      let loud = 0.2;
      e.ear = { getFloatTimeDomainData: (b) => b.fill(loud) };
      e.heard = new Float32Array(8);
      const on = (v, extra) => e.sync(st(v, A, { current: P, skip_silence: true, speed: 1.2, ...extra }), true);
      on(1);
      main.at(50);
      await wait(700);
      assert.equal(main.playbackRate, 1.2, "talking plays at your speed");
      loud = 0.001;
      await wait(300);
      assert.equal(main.playbackRate, 1.2, "a breath isn't a pause");
      await wait(500);
      assert.equal(main.playbackRate, 3);
      on(2);
      assert.equal(main.playbackRate, 3, "a message from the server doesn't break it off");
      loud = 0.2;
      await wait(120);
      assert.equal(main.playbackRate, 1.2, "and back as soon as there are words");
      loud = 0;
      await wait(800);
      on(3, { skip_silence: false });
      assert.equal(main.playbackRate, 1.2);
      assert.equal(e.pauseTimer, null);
      process.exit(0);
    """)
