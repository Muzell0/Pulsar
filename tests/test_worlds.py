"""Album worlds, designs from a picture, the look gallery (worlds.js, looks.js, looks.py)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from pulsar.looks import OURS, clean

WEB = Path(__file__).resolve().parents[1] / "pulsar" / "web"
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
SETUP = """
  globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  globalThis.location = { href: "http://x/", search: "", origin: "http://x", hash: "" }; globalThis.history = { replaceState() {} };
  globalThis.matchMedia = () => ({ matches: false, addEventListener() {} });
  const node = new Proxy(function () {}, { get: (t, k) => k === Symbol.toPrimitive ? () => "" : k === "dataset" || k === "style" ? { setProperty() {}, removeProperty() {} } : node, set: () => true, apply: () => node });
  globalThis.document = { documentElement: { dataset: {}, style: { setProperty() {}, removeProperty() {} } }, querySelector: () => null, querySelectorAll: () => [], addEventListener() {}, createElement: () => node, body: node };
  globalThis.sessionStorage = globalThis.localStorage; globalThis.addEventListener = () => {}; globalThis.dispatchEvent = () => {}; globalThis.getComputedStyle = () => ({ getPropertyValue: () => "" }); globalThis.window = globalThis;
  const dir = process.argv[1];
"""


def node(script):
    r = subprocess.run(["node", "--input-type=module", "-e", SETUP + script, (WEB / "js").as_uri()], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_any_picture_gives_colors_you_can_read():
    r = node("""
      const w = await import(dir + "/worlds.js");
      const bad = [], pics = { black: [[4,4,4]], white: [[250,250,250]], gray: [[128,128,128],[60,60,60]], red: [[220,20,20]], yellow: [[250,230,20],[240,220,60]], navy: [[8,12,60],[240,170,40]], mix: [[200,40,40],[40,200,60],[50,60,220],[240,240,20]] };
      let n = 7; const rnd = () => (n = (n * 48271) % 2147483647) % 256;
      for (let i = 0; i < 60; i++) pics["r" + i] = [[rnd(),rnd(),rnd()],[rnd(),rnd(),rnd()],[rnd(),rnd(),rnd()]];
      for (const [name, list] of Object.entries(pics)) {
        const px = []; for (let i = 0; i < 300; i++) px.push(...list[i % list.length], 255);
        for (const how of ["dark", "light", "bold"]) {
          const c = w.colorsFor(w.colorsIn(px), how);
          for (const [a, b, need] of [["star","night",7],["star","deep",7],["haze","night",4.5],["haze","deep",4.5],["beam","night",4.4],["heart","night",4.4]]) if (!(w.contrast(c[a], c[b]) >= need)) bad.push([name, how, a, b, w.contrast(c[a], c[b]), c]);
        }
      }
      console.log(JSON.stringify(bad.slice(0, 5)));
    """)
    assert r == []


@needs_node
def test_every_look_in_the_gallery_opens():
    r = node("""
      import fs from "node:fs";
      const l = await import(dir + "/looks.js"), w = await import(dir + "/worlds.js"), all = JSON.parse(fs.readFileSync(new URL(dir + "/../looks.json")));
      const out = all.map(l.unpack), low = [];
      for (const x of out) { const c = x.colors; for (const [a, b, n] of [["star","night",7],["haze","night",4.5],["haze","deep",4.5],["beam","night",3]]) if (w.contrast(c[a], c[b]) < n) low.push([x.name, a, b, w.contrast(c[a], c[b])]); }
      const kept = all.map((x, i) => Object.entries(x.look).filter(([k, v]) => !["mine", "theme"].includes(k) && JSON.stringify(out[i].look[k]) !== JSON.stringify(v)).map(([k]) => [x.name, k])).flat();
      console.log(JSON.stringify({ low, kept, junk: [l.unpack({ name: "x" }), l.unpack({ code: "pulsar-look:%%" })], evil: l.unpack({ name: "x", look: { mine: { base: "zzz", colors: { night: "#000000", star: "#ffffff", beam: "red;}", heart: "url(x)" } } } }).colors }));
    """)
    assert r == {"low": [], "kept": [], "junk": [None, None], "evil": None}


def test_the_list_is_cleaned():
    assert len(clean(json.loads(OURS.read_text(encoding="utf-8")))) == 12
    assert clean([{"name": 3}, {"name": "a", "code": "x"}, "z", {"name": "b" * 90, "code": "pulsar-look:abc", "by": None}]) == [{"name": "b" * 60, "by": "", "code": "pulsar-look:abc"}]
    assert clean({"x": 1}) == []


@needs_node
def test_covers_stand_in_order_on_the_wall():
    r = node("""
      const { place } = await import(dir + "/coverflow.js");
      console.log(JSON.stringify([-3, -1, 0, 1, 3].map((d) => place(d))));
    """)
    assert [round(p["x"], 2) for p in r] == [-1.22, -0.62, 0, 0.62, 1.22] and r[2] == {"x": 0, "z": 0, "turn": 0, "dim": 0}


@needs_node
def test_a_look_someone_shared_goes_into_the_gallery(tmp_path):
    """tools/add_look.py reads exactly what the Share button writes."""
    from tools import add_look

    code = node("""
      const t = await import(dir + "/theme.js");
      const kept = {}; localStorage.getItem = (k) => kept[k] ?? null; localStorage.setItem = (k, v) => { kept[k] = v; };
      t.rememberThemes([{ id: "a", name: "Mine", base: "spotify", colors: { night: "#101010", star: "#ffffff", beam: "#ff8800" } }]);
      console.log(JSON.stringify(t.lookCode({ ...t.look(), theme: "mine:a", glow: 20 })));
    """)
    gallery = tmp_path / "looks.json"
    gallery.write_text(before := OURS.read_text("utf-8"), "utf-8")
    entry = add_look.add(f"A look for the gallery.\n\n{code}\n\nThanks!", "  My  look ", "someone", gallery)
    after = gallery.read_text("utf-8")
    assert entry["name"] == "My look" and entry["look"]["glow"] == 20 and entry["look"]["mine"]["colors"]["beam"] == "#ff8800"
    assert after.splitlines()[:len(before.splitlines()) - 2] == before.splitlines()[:-2], "the others stay as they are, line for line"
    assert clean(json.loads(after))[-1] == {"name": "My look", "by": "someone", "look": entry["look"]}
    for text, name in ((code, "MY LOOK"), (code, "Another"), ("no code here", "x"), (code[:40], "x"), ("pulsar-look:e30=", "x")):
        with pytest.raises(add_look.NotALook):
            add_look.add(text, name, "", gallery)
    assert gallery.read_text("utf-8") == after
