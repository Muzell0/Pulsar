"""Swipe a song to queue it (touch screens).

The gesture runs in the browser, so js/swipe.js runs under Node with a small stand-in for
the page (skipped when Node isn't installed). A real phone can't be checked here.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.conftest import yt_track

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


def test_swipe_script_is_served_and_used(client):
    r = client.get("/js/swipe.js")
    assert r.status_code == 200 and "enableSwipe" in r.text
    assert "enableSwipe(el" in (WEB / "views.js").read_text(encoding="utf-8")


def test_swipe_queues_through_the_existing_player_routes(client):
    """What a swipe sends: right adds to the end, left plays next."""
    tracks = [yt_track(f"w{i}", f"W{i}").model_dump() for i in range(3)]
    client.post("/api/player/play", json={"tracks": tracks[:2]})
    client.post("/api/player/add", json={"tracks": [tracks[2]]})            # swipe right
    client.post("/api/player/next-up", json={"tracks": [tracks[2]]})        # swipe left
    assert [t["title"] for t in client.get("/api/player").json()["queue"]] == ["W0", "W2", "W1", "W2"]


@needs_node
def test_swipe_math(tmp_path):
    out = run_js(tmp_path, """
      globalThis.window = { innerWidth: 400 };
      const s = await import("@WEB@/swipe.js");
      console.log(JSON.stringify({
        act: [s.swipeAction(100, 360), s.swipeAction(101, 360), s.swipeAction(-101, 360), s.swipeAction(0, 360),
              s.swipeAction(71, 100), s.swipeAction(72, 100), s.swipeAction(-80, 0)],
        off: [s.dragOffset(50, 360), s.dragOffset(-162, 360), s.dragOffset(262, 360), s.dragOffset(-262, 360)],
        axis: [s.decideAxis(3, 4), s.decideAxis(12, 2), s.decideAxis(-12, 9), s.decideAxis(4, 30), s.decideAxis(12, 10)],
        labels: [s.SWIPES.queue.label, s.SWIPES.next.label],
      }));
    """)
    r = json.loads(out)
    assert r["act"] == [None, "queue", "next", None, None, "queue", "next"]
    assert r["off"] == [50, -162, 187, -187]
    assert r["axis"] == [None, "x", "x", "y", "y"]
    assert r["labels"] == ["Add to queue", "Play next"]


# A tiny stand-in for the page: elements that know their parent and classes, and touches.
FAKE_PAGE = """
import assert from "node:assert/strict";
class El extends EventTarget {
  constructor(tag = "div", cls = "") {
    super(); this.tag = tag; this.set = new Set(cls.split(" ").filter(Boolean)); this.kids = []; this.parent = null;
    this.style = {}; this.dataset = {}; this.attrs = {}; this.offsetWidth = 360; this.offsetHeight = 56; this.offsetTop = 0; this.offsetLeft = 4;
    const set = this.set;
    this.classList = { add: (...c) => c.forEach((x) => set.add(x)), remove: (...c) => c.forEach((x) => set.delete(x)),
                       toggle: (c, on) => (on ? set.add(c) : set.delete(c)), contains: (c) => set.has(c) };
  }
  set className(v) { this.set.clear(); v.split(" ").filter(Boolean).forEach((c) => this.set.add(c)); }
  get className() { return [...this.set].join(" "); }
  append(c) { c.parent = this; this.kids.push(c); return c; }
  remove() { if (this.parent) this.parent.kids = this.parent.kids.filter((x) => x !== this); this.parent = null; }
  contains(n) { for (let x = n; x; x = x.parent) if (x === this) return true; return false; }
  matches(sel) { return sel.split(",").map((s) => s.trim()).some((s) => (s.startsWith(".") ? this.set.has(s.slice(1)) : this.tag === s)); }
  closest(sel) { for (let x = this; x; x = x.parent) if (x.matches(sel)) return x; return null; }
  setAttribute(k, v) { this.attrs[k] = v; }
  querySelector(tag) { for (const k of this.kids) { if (k.tag === tag) return k; const f = k.querySelector(tag); if (f) return f; } return null; }
  set innerHTML(_) { this.kids = []; this.append(new El("svg")).append(new El("use")); this.append(new El("span")); }
}
let buzz = 0;
globalThis.window = { innerWidth: 400 };
globalThis.document = { createElement: (tag) => new El(tag) };
Object.defineProperty(globalThis, "navigator", { value: { vibrate: () => { buzz += 1; } }, configurable: true });
const { enableSwipe } = await import("@WEB@/swipe.js");

const list = new El("div", "tracks");
const rows = [0, 1, 2].map((i) => { const r = list.append(new El("div", "row")); r.dataset.i = String(i); r.offsetTop = i * 56; return r; });
const title = rows[1].append(new El("div", "r-title"));
const like = rows[1].append(new El("button", "like"));
const got = [];
enableSwipe(list, { onSwipe: (row, action) => got.push([Number(row.dataset.i), action]) });

function fire(type, target, x, y, fingers = 1) {
  const e = new Event(type, { cancelable: true });
  Object.defineProperty(e, "target", { value: target });
  e.touches = type === "touchend" ? [] : Array.from({ length: fingers }, () => ({ clientX: x, clientY: y }));
  list.dispatchEvent(e);
  return e;
}
// finger down at (x0, 100), moves through the steps, lifts. Returns whether any move stopped the scroll.
function swipe(target, x0, steps, fingers = 1) {
  fire("touchstart", target, x0, 100, fingers);
  let blocked = false;
  for (const [dx, dy] of steps) blocked = fire("touchmove", target, x0 + dx, 100 + dy, fingers).defaultPrevented || blocked;
  fire("touchend", target, 0, 0);
  return blocked;
}
const hints = () => list.kids.filter((k) => k.set.has("swipe-hint"));
"""


@needs_node
def test_swipe_right_queues_and_left_plays_next(tmp_path):
    run_js(tmp_path, FAKE_PAGE + """
      // right, past the line: add to queue
      fire("touchstart", title, 100, 100);
      fire("touchmove", title, 115, 101);
      assert.ok(rows[1].set.has("swiping"));
      assert.equal(rows[1].style.transform, "translateX(15px)");
      const h = hints()[0];
      assert.ok(h, "a hint shows behind the row");
      assert.equal(h.querySelector("span").textContent, "Add to queue");
      assert.equal(h.dataset.side, "left");
      assert.equal(h.style.top, "56px");
      assert.ok(!h.set.has("armed"));
      assert.equal(buzz, 0);
      const move = fire("touchmove", title, 260, 104);
      assert.ok(move.defaultPrevented, "the page doesn't scroll while swiping");
      assert.ok(h.set.has("armed"));
      assert.equal(buzz, 1, "one small buzz when it's far enough");
      fire("touchmove", title, 270, 104);
      assert.equal(buzz, 1);
      fire("touchend", title, 0, 0);
      assert.deepEqual(got, [[1, "queue"]]);
      assert.equal(rows[1].style.transform, "", "the row slides back");
      assert.ok(!rows[1].set.has("swiping"));
      assert.equal(hints().length, 0);
      // the tap the browser may send after a swipe doesn't play the song
      const click = new Event("click", { cancelable: true });
      list.dispatchEvent(click);
      assert.ok(click.defaultPrevented);

      // left, past the line: play next
      swipe(rows[2], 300, [[-12, 0], [-80, 2], [-140, 3]]);
      assert.deepEqual(got[1], [2, "next"]);
      // the hint said so on the way
      fire("touchstart", rows[0], 300, 100);
      fire("touchmove", rows[0], 280, 100);
      assert.equal(hints()[0].querySelector("span").textContent, "Play next");
      assert.equal(hints()[0].dataset.side, "right");
      fire("touchcancel", rows[0], 0, 0);
      assert.equal(hints().length, 0, "a cancelled touch cleans up");
      assert.equal(rows[0].style.transform, "");
      assert.equal(got.length, 2);
      console.log("ok");
    """)


@needs_node
def test_swipe_leaves_scrolls_taps_and_buttons_alone(tmp_path):
    run_js(tmp_path, FAKE_PAGE + """
      assert.equal(swipe(title, 100, [[30, 0]]), true);
      assert.equal(got.length, 0, "a short swipe does nothing");
      assert.equal(swipe(title, 100, [[4, 30], [8, 120], [150, 130]]), false, "scrolling the page isn't a swipe");
      assert.equal(swipe(like, 100, [[150, 0]]), false, "a swipe that starts on the heart is left to the heart");
      assert.equal(swipe(title, 8, [[150, 0]]), false, "the screen's edge is the system's back gesture");
      assert.equal(swipe(title, 100, [[150, 0]], 2), false, "two fingers aren't a swipe");
      assert.equal(swipe(list, 100, [[150, 0]]), false, "only rows swipe");
      assert.equal(got.length, 0);
      assert.equal(hints().length, 0);
      // a plain tap still reaches the song (once the half second after the last swipe is over)
      await new Promise((r) => setTimeout(r, 550));
      fire("touchstart", title, 100, 100);
      fire("touchend", title, 0, 0);
      const click = new Event("click", { cancelable: true });
      list.dispatchEvent(click);
      assert.ok(!click.defaultPrevented);
      console.log("ok");
    """)
