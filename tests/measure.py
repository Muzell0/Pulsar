"""What Pulsar costs while it plays: CPU, memory and how much a page leaves behind.

    python -m tests.measure [folder with another copy of Pulsar]

Opens the made-up library (demo.py) in a hidden Chromium, plays a song and reads what the browser's own processes use,
in the states that matter: in front, behind another window, with a game on. Without a graphics card everything is drawn
by the processor, so the numbers are only good for comparing two versions on the same machine.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

if len(sys.argv) > 1:
    sys.path.insert(0, sys.argv[1])

from playwright.sync_api import sync_playwright  # noqa: E402

from tests.demo import serve  # noqa: E402
from tests.test_walk import NEBULA  # noqa: E402

TICK = os.sysconf("SC_CLK_TCK")


def family(me: int) -> list[int]:
    up = {}
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                up[int(p.name)] = int(re.search(r"^PPid:\s+(\d+)", (p / "status").read_text(), re.M)[1])
            except (OSError, TypeError):
                pass
    mine = {me}
    while more := {p for p, u in up.items() if u in mine} - mine:
        mine |= more
    return [p for p in mine if p != me and "chrom" in _name(p)]


def _name(p: int) -> str:
    try:
        return Path(f"/proc/{p}/cmdline").read_text().lower()
    except OSError:
        return ""


def used(pids: list[int]) -> tuple[float, float]:
    """(seconds of processor, MB of memory)"""
    cpu = mem = 0.0
    for p in pids:
        try:
            f = Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()
            cpu += (int(f[11]) + int(f[12])) / TICK
            mem += int(re.search(r"^Pss:\s+(\d+)", Path(f"/proc/{p}/smaps_rollup").read_text(), re.M)[1]) / 1000
        except (OSError, TypeError):
            pass
    return cpu, mem


def main() -> None:
    out = {}
    with tempfile.TemporaryDirectory() as tmp, serve(Path(tmp), seconds=120) as (base, app), sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        for name, look in (("Spotify's design", {"theme": "spotify"}), ("Nebula", {"theme": "spotify", **NEBULA})):
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, service_workers="block")
            ctx.add_init_script(f"localStorage.setItem('pulsar.look', {json.dumps(json.dumps(look))})")
            pg = ctx.new_page()
            pg.goto(f"{base}/#/home")
            pg.locator("#main h1:visible, #main h2:visible").first.wait_for()

            def cost(what: str, wait: float = 1.5, span: float = 5) -> None:
                pg.wait_for_timeout(wait * 1000)
                pids = family(os.getpid())
                a = used(pids)[0]
                t = time.perf_counter()
                pg.wait_for_timeout(span * 1000)
                b, mem = used(pids)
                out[f"{name}: {what}"] = {"cpu %": round((b - a) / (time.perf_counter() - t) * 100), "MB": round(mem)}

            cost("nothing playing")
            pg.evaluate("h => { location.hash = h; }", f"#/playlist/{app.state.demo['playlist']}")
            pg.locator("#main .big-play").first.click()
            cost("a playlist, playing")
            pg.evaluate("location.hash = '#/home'")
            cost("Home, playing")
            pg.evaluate("location.hash = '#/player'")
            cost("the player page")
            pg.evaluate("location.hash = '#/home'")
            pg.evaluate("document.hasFocus = () => false; dispatchEvent(new Event('blur'))")
            cost("Home, another window in front")
            pg.evaluate("document.documentElement.toggleAttribute('data-gaming', true); dispatchEvent(new Event('pulsar:look')); dispatchEvent(new Event('pulsar:gaming'))")
            cost("Home, a game on")
            ctx.close()
        # does walking around leave things behind?
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, service_workers="block")
        pg = ctx.new_page()
        pg.goto(f"{base}/#/home")
        cdp = ctx.new_cdp_session(pg)
        size = []
        for _ in range(3):
            for h in ("home", "liked", "stats", "player", "look", "library", "settings", "player", "local", "history"):
                pg.evaluate("h => { location.hash = '#/' + h; }", h)
                pg.wait_for_timeout(250)
            pg.evaluate("location.hash = '#/home'")
            pg.wait_for_timeout(400)
            cdp.send("HeapProfiler.collectGarbage")
            m = {x["name"]: x["value"] for x in cdp.send("Performance.enable") or cdp.send("Performance.getMetrics")["metrics"]}
            size.append({"heap MB": round(m["JSHeapUsedSize"] / 1e6, 1), "nodes": m["Nodes"], "listeners": m["JSEventListeners"]})
        out["after one, two and three walks around"] = size

        def nodes() -> int:
            pg.evaluate("location.hash = '#/home'")
            pg.wait_for_timeout(300)
            cdp.send("HeapProfiler.collectGarbage")
            return next(x["value"] for x in cdp.send("Performance.getMetrics")["metrics"] if x["name"] == "Nodes")
        left, before = {}, nodes()
        for h in ("liked", "stats", "player", "look", "library", "settings", "local", "history", "search", "explore", "playlist/%s" % app.state.demo["playlist"], "friends", "trophies", "debug"):
            for _ in range(4):
                pg.evaluate("h => { location.hash = '#/' + h; }", h)
                pg.wait_for_timeout(250)
                after = nodes()
            left[h] = round((after - before) / 4)
            before = after
        out["nodes one visit leaves behind"] = left
        pg.goto("about:blank")
        t = []
        for _ in range(4):
            pg.goto(f"{base}/#/home")
            pg.locator("#main h2:visible").first.wait_for()
            t.append(pg.evaluate("performance.now()"))
            pg.goto("about:blank")
        pg.goto(f"{base}/#/home")
        pg.locator("#main h2:visible").first.wait_for()
        out["opening"] = {"ms until Home shows (best of 4)": round(min(t)), "scripts": pg.evaluate("performance.getEntriesByType('resource').filter(r => /\\.js/.test(r.name)).length"),
                          "script KB": round(pg.evaluate("performance.getEntriesByType('resource').filter(r => /\\.js/.test(r.name)).reduce((a, r) => a + r.decodedBodySize, 0)") / 1000)}
        browser.close()
    print("MEASURED " + json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
