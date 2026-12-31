"""The player page, its looks and lyric styles, the app in the cover's colors, and how much memory Pulsar uses."""
import re
import time
from pathlib import Path

from pulsar import memory
from tests.test_out import node

WEB = Path(__file__).parents[1] / "pulsar" / "web"
JS = WEB / "js"


# ---- memory ----
def test_memory_counts_the_window_engines_own_processes():
    pairs = [(1, 0), (10, 1), (11, 10), (12, 11), (13, 12), (20, 1), (21, 20)]
    assert memory.family(pairs, 10) == [11, 12, 13]
    assert memory.family(pairs, 99) == []
    assert memory.family([(5, 6), (6, 5)], 5) == [6], "a circle doesn't go on forever"


def test_memory_can_be_read_here():
    got = memory.used()
    assert got and got["program"] > 5 and abs(got["total"] - got["program"] - got["window"]) <= 1


def _until(check):
    end = time.monotonic() + 3
    while not check() and time.monotonic() < end:
        time.sleep(0.01)
    return check()


def test_a_hidden_window_gives_memory_back_and_gets_it_again():
    said = []
    r = memory.Rest(said.append, wait=0.03)
    r.seen(True)
    assert said == [], "a window that's open is left alone"
    r.seen(False)
    assert _until(lambda: said == [True])
    r.seen(True)
    assert said == [True, False]


def test_a_game_gets_the_memory_even_with_the_window_open():
    said = []
    r = memory.Rest(said.append, wait=0.03)
    r.seen(game=True)
    assert _until(lambda: said == [True])
    r.seen(visible=True)
    time.sleep(0.05)
    assert said == [True], "still playing"
    r.seen(game=False)
    assert _until(lambda: said[-1] is False) and not r.resting


def test_a_quick_look_elsewhere_changes_nothing():
    said = []
    r = memory.Rest(said.append, wait=0.15)
    r.seen(False)
    r.seen(True)
    time.sleep(0.3)
    assert said == []


def test_an_engine_that_cant_do_it_breaks_nothing():
    def no(_):
        raise RuntimeError("too old")
    r = memory.Rest(no, wait=0.01)
    r.seen(False)
    assert _until(lambda: r.resting)
    r.seen(True)
    assert not r.resting


def test_small_pictures_are_asked_for_small():
    out = node(f"""const u = await import({(JS / 'ui.js').as_uri()!r});
      console.log(JSON.stringify([u.sizesOf('https://lh3.googleusercontent.com/abc=w544-h544-l90-rj'), u.pic('https://lh3.googleusercontent.com/abc=w544-h544-l90-rj'), u.pic('https://example.com/a.jpg')]));""")
    assert out[0] and out[0][0][0] != out[0][-1][0]
    assert "srcset=" in out[1] and "srcset=" not in out[2] and "src=" in out[2]


# ---- looks ----
def test_there_are_thirty_players_and_every_one_draws():
    out = node(f"""const p = await import({(JS / 'players.js').as_uri()!r}), s = await import({(JS / 'scenes.js').as_uri()!r}), g = await import({(JS / 'gadgets.js').as_uri()!r});
      const grad = {{ addColorStop() {{}} }};
      const ctx = new Proxy({{ canvas: {{ width: 300, height: 200 }} }}, {{ get: (t, k) => (k in t ? t[k] : /create/.test(String(k)) ? () => grad : k === 'measureText' ? () => ({{ width: 9 }}) : () => {{}}), set: (t, k, v) => {{ if (typeof v === 'number' && !Number.isFinite(v)) throw new Error('not a number: ' + String(k)); t[k] = v; return true; }} }});
      const was = document.createElement; document.createElement = (n) => (n === 'canvas' ? {{ width: 0, height: 0, getContext: () => ctx }} : was(n));
      const b = new Float32Array(32).fill(.5), c = [{{h:10,s:60,l:50}},{{h:120,s:60,l:50}},{{h:250,s:60,l:50}}], bad = [];
      const cover = {{ width: 300, height: 300, naturalWidth: 300, naturalHeight: 300 }};
      for (const [id, [, make]] of Object.entries(p.LOOKS)) for (const x of [{{ cover, next: [cover, cover], pos: 3, dur: 200, title: 'A', artist: 'B' }}, {{ cover: null, next: [], pos: 0, dur: 0, title: '', artist: '' }}])
        for (const [w, h] of [[900, 600], [390, 800]]) try {{ const d = make(); for (let i = 0; i < 5; i++) d(ctx, w, h, b, .016, {{ ...x, colors: c }}); }} catch (e) {{ bad.push(id + ': ' + e.message); }}
      const names = [...Object.values(p.LOOKS), ...Object.values(s.SCENES)].map(([n]) => n).concat(Object.values(g.GADGETS).map((x) => x.name));
      console.log(JSON.stringify({{ bad, names, ids: [...Object.keys(p.LOOKS), ...Object.keys(s.SCENES), ...Object.keys(g.GADGETS)] }}));""")
    assert out["bad"] == []
    assert len(out["names"]) >= 30 and len(set(out["ids"])) == len(out["ids"]) and len(set(out["names"])) == len(out["names"])


def test_every_lyric_style_has_its_own_clothes():
    ids = node(f"const c = await import({(JS / 'cinema.js').as_uri()!r}); console.log(JSON.stringify(Object.entries(c.STYLES).map(([k, s]) => [k, s.name])));")
    css = (WEB / "cinema.css").read_text(encoding="utf-8")
    assert len(ids) == 15 and len({n for _, n in ids}) == 15
    for i, _ in ids:
        assert f".cine-{i}" in css, i


def test_the_styles_only_use_fonts_that_come_with_pulsar():
    css = (WEB / "cinema.css").read_text(encoding="utf-8")
    for f in re.findall(r'url\("(fonts/[^"]+)"', css):
        assert (WEB / f).exists() and f in (WEB / "sw.js").read_text(encoding="utf-8"), f


# ---- the cover's colors ----
def test_the_cover_can_color_the_whole_app_without_touching_your_look():
    out = node(f"""const t = await import({(JS / 'theme.js').as_uri()!r});
      const root = {{ set: {{}}, on: false }};
      document.documentElement = {{ dataset: {{}}, style: {{ setProperty: (k, v) => {{ root.set[k] = v; }}, removeProperty: (k) => delete root.set[k] }}, toggleAttribute: (k, v) => {{ root.on = v; }}, setAttribute() {{}}, removeAttribute() {{}}, classList: {{ toggle() {{}}, add() {{}}, remove() {{}} }} }};
      const before = JSON.stringify(t.look());
      t.applyTheme(); const plain = {{ ...root.set }};
      const w = await import({(JS / 'worlds.js').as_uri()!r});
      t.wearSong(w.colorsFor([{{ h: 250, s: .6, l: .5, share: 1 }}], 'bold')); const worn = {{ ...root.set }}, on = root.on;
      t.wearSong(null);
      console.log(JSON.stringify({{ plain, worn, on, off: root.on, back: {{ ...root.set }}, same: before === JSON.stringify(t.look()) }}));""")
    assert out["on"] and not out["off"] and out["same"]
    assert out["worn"]["--night"] != out["plain"].get("--night")
    assert out["back"].get("--night", "") == out["plain"].get("--night", "")


# ---- how often things are drawn ----
def test_moving_things_take_turns():
    out = node(f"""const m = await import({(JS / 'pace.js').as_uri()!r});
    const r = (n, how) => m.rate(n, {{ front: true, playing: false, ...how }});
    let now = 0, frames = 0, queue = [];
    globalThis.performance = {{ now: () => now }};
    globalThis.requestAnimationFrame = (f) => queue.push([Math.floor(now / (1000 / 240) + 1) * (1000 / 240), f]);  // a 240 Hz screen
    globalThis.setTimeout = (f, ms) => queue.push([now + ms, f]);
    const count = (most) => {{ now = 0; frames = 0; queue = []; const end = m.frames(() => frames++, most); while (now < 2000 && queue.length) {{ queue.sort((a, b) => a[0] - b[0]); const [t, f] = queue.shift(); now = t; f(now); }} end(); while (queue.length) queue.shift()[1](now); return frames / 2; }};
    const drawn = [count(60), count(30), count(6)], after = queue.length;
    console.log(JSON.stringify({{ front: r(60), away: r(60, {{ front: false }}), slow: r(6, {{ front: false }}), game: r(60, {{ playing: true }}), words: r(60, {{ playing: true, game: 10 }}), drawn, after }}));""")
    assert (out["front"], out["away"], out["slow"], out["game"], out["words"]) == (60, 15, 6, 2, 10)
    a, b, c = out["drawn"]
    assert 55 <= a <= 85 and 28 <= b <= 36 and 5 <= c <= 7, "not 240 times a second"
    assert out["after"] == 0, "it ends when it's told to"


def test_nothing_draws_at_the_screens_full_speed_all_the_time():
    css = (WEB / "polish.css").read_text("utf-8")
    assert not re.search(r"\.backdrop (i|img)[^{]*\{[^}]*animation:", css), "the drift is moved by motion.js"
    for rule in re.findall(r"^:root\[data-beat\][^{]*\{([^}]*)\}", css, re.M):
        assert "scale .12s" not in rule and "transition: opacity" not in rule, "a transition would start again on every step"
    for f in ("aura", "cinema", "scenes", "gadgets", "engine"):
        assert "requestAnimationFrame(" not in (JS / f"{f}.js").read_text("utf-8"), f"{f}.js goes through pace.js"


def test_the_update_button_is_always_at_the_top():
    for f in ("spotify", "applemusic"):
        for rule in re.findall(r"[^{}]*#btn-update[^{}]*\{[^{}]*\}", (WEB / "designs" / f"{f}.css").read_text("utf-8")):
            assert "display: none" not in rule, f"{f}: you can check for updates any time"
