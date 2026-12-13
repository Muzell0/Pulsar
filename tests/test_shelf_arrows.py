"""Arrows on the sideways shelves (Home, artist pages).

The arrows live in the browser, so js/shelves.js runs under Node with a small stand-in
for the page (skipped when Node isn't installed). How they look can't be checked here.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "pulsar" / "web" / "js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="Node.js needed to run the app's JavaScript")


def run_js(tmp_path, body: str) -> str:
    """Run an ES module that can import the app's js/ folder as @WEB@/..., return its output."""
    script = tmp_path / "check.mjs"
    script.write_text(body.replace("@WEB@", WEB.as_uri()), encoding="utf-8")
    r = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr or r.stdout
    return r.stdout


def test_shelf_script_is_served_and_used(client):
    r = client.get("/js/shelves.js")
    assert r.status_code == 200 and "wireShelves" in r.text
    views = (WEB / "views.js").read_text(encoding="utf-8")
    assert "shelfArrowsHTML(" in views and "wireShelves(main)" in views
    # the arrow icons the buttons use are in the page
    html = client.get("/").text
    assert 'id="i-chev-left"' in html and 'id="i-chev-right"' in html


@needs_node
def test_arrow_math_and_html(tmp_path):
    out = run_js(tmp_path, """
      const s = await import("@WEB@/shelves.js");
      const [prev, next] = s.shelfArrowsHTML("Recently played");
      console.log(JSON.stringify({
        start: s.arrowState(0, 2000, 800), middle: s.arrowState(600, 2000, 800), end: s.arrowState(1200, 2000, 800),
        almost: s.arrowState(1, 2000, 800), almostEnd: s.arrowState(1199, 2000, 800), fits: s.arrowState(0, 800, 800),
        step: [s.shelfStep(800, 184, 4), s.shelfStep(150, 184, 4), s.shelfStep(1000, 0, 0), s.shelfStep(940, 184, 4)],
        prev, next,
      }));
    """)
    r = json.loads(out)
    assert r["start"] == {"prev": False, "next": True}
    assert r["middle"] == {"prev": True, "next": True}
    assert r["end"] == {"prev": True, "next": False}
    assert r["almost"] == {"prev": False, "next": True} and r["almostEnd"] == {"prev": True, "next": False}
    assert r["fits"] == {"prev": False, "next": False}  # nothing to scroll: no arrows
    assert r["step"] == [4 * 188, 188, 800, 5 * 188]
    assert 'aria-label="Scroll back in Recently played"' in r["prev"] and "#i-chev-left" in r["prev"]
    assert 'aria-label="Scroll forward in Recently played"' in r["next"] and "#i-chev-right" in r["next"]
    assert ' off"' in r["prev"] and 'tabindex="-1"' in r["prev"]  # hidden until wired up


FAKE_PAGE = """
import assert from "node:assert/strict";
class El extends EventTarget {
  constructor(cls = "", attrs = {}) {
    super(); this.set = new Set(cls.split(" ").filter(Boolean)); this.attrs = attrs; this.kids = []; this.dataset = {};
    this.isConnected = true; this.tabIndex = -1; this.offsetWidth = 184;
    const set = this.set;
    this.classList = { toggle: (c, on) => (on ? set.add(c) : set.delete(c)), contains: (c) => set.has(c) };
  }
  add(c) { this.kids.push(c); return c; }
  matches(sel) {
    const m = sel.match(/^\\[(.+?)="(.+)"\\]$/);
    return m ? this.attrs[m[1]] === m[2] : this.set.has(sel.slice(1));
  }
  querySelectorAll(sel) { const out = []; for (const k of this.kids) { if (k.matches(sel)) out.push(k); out.push(...k.querySelectorAll(sel)); } return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] ?? null; }
}
class Shelf extends El {
  constructor() { super("shelf"); this.scrollLeft = 0; this.scrollWidth = 2000; this.clientWidth = 800; this.scrolls = []; }
  scrollBy({ left, behavior }) {
    this.scrolls.push([left, behavior]);
    this.scrollLeft = Math.max(0, Math.min(this.scrollWidth - this.clientWidth, this.scrollLeft + left));
    this.dispatchEvent(new Event("scroll"));
  }
}
let reduced = false;
const observed = new Set();
let resizeCb = null;
globalThis.matchMedia = (q) => ({ matches: reduced && q.includes("reduce") });
globalThis.getComputedStyle = () => ({ columnGap: "4px" });
globalThis.ResizeObserver = class { constructor(cb) { resizeCb = cb; } observe(el) { observed.add(el); } unobserve(el) { observed.delete(el); } };
const { wireShelves } = await import("@WEB@/shelves.js");

function makeShelf(root) {
  const wrap = root.add(new El("shelf-wrap"));
  const prev = wrap.add(new El("shelf-arrow prev off", { "data-shelf-arrow": "prev" }));
  const shelf = wrap.add(new Shelf());
  for (let i = 0; i < 10; i++) shelf.add(new El("card"));
  const next = wrap.add(new El("shelf-arrow next off", { "data-shelf-arrow": "next" }));
  return { wrap, prev, shelf, next };
}
const on = (b) => !b.classList.contains("off");
"""


@needs_node
def test_arrows_follow_the_shelf(tmp_path):
    run_js(tmp_path, FAKE_PAGE + """
      const root = new El("page");
      const { prev, shelf, next } = makeShelf(root);
      wireShelves(root);
      assert.equal(on(prev), false, "nothing to go back to at the start");
      assert.equal(on(next), true);
      assert.equal(prev.tabIndex, -1);
      assert.equal(next.tabIndex, 0, "the working arrow can be reached with Tab");
      next.dispatchEvent(new Event("click"));
      assert.deepEqual(shelf.scrolls.at(-1), [752, "smooth"], "four whole cards (184 + 4 gap) at a time");
      assert.equal(on(prev), true);
      assert.equal(on(next), true);
      next.dispatchEvent(new Event("click"));
      assert.equal(shelf.scrollLeft, 1200, "stops at the end");
      assert.equal(on(next), false, "no arrow past the last card");
      prev.dispatchEvent(new Event("click"));
      assert.deepEqual(shelf.scrolls.at(-1), [-752, "smooth"]);
      assert.equal(on(next), true);
      // scrolling by hand (trackpad, Shift+wheel) moves the arrows too
      shelf.scrollLeft = 0;
      shelf.dispatchEvent(new Event("scroll"));
      assert.equal(on(prev), false);
      // a wider window that fits every card: no arrows
      shelf.clientWidth = 2000;
      resizeCb([{ target: shelf }]);
      assert.equal(on(next), false);
      assert.equal(on(prev), false);
      // reduced motion: the shelf jumps instead of gliding
      shelf.clientWidth = 800;
      reduced = true;
      next.dispatchEvent(new Event("click"));
      assert.equal(shelf.scrolls.at(-1)[1], "auto");
      console.log("ok");
    """)


@needs_node
def test_wiring_twice_is_harmless_and_old_pages_are_let_go(tmp_path):
    run_js(tmp_path, FAKE_PAGE + """
      const root = new El("page");
      const a = makeShelf(root);
      wireShelves(root);
      wireShelves(root);  // the same page again: still one move per click
      a.next.dispatchEvent(new Event("click"));
      assert.equal(a.shelf.scrolls.length, 1);
      assert.ok(observed.has(a.shelf));
      // you go to another page: the old shelf is let go, the new one watched
      a.shelf.isConnected = false;
      const root2 = new El("page");
      const b = makeShelf(root2);
      wireShelves(root2);
      assert.ok(!observed.has(a.shelf));
      assert.ok(observed.has(b.shelf));
      // a page with no shelves is fine
      wireShelves(new El("page"));
      // a shelf missing its arrows is skipped rather than breaking the page
      const root3 = new El("page");
      root3.add(new El("shelf-wrap")).add(new Shelf());
      wireShelves(root3);
      console.log("ok");
    """)
