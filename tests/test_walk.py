"""Opens every page in a real (hidden) Chromium, at the size of a PC and of a phone, with a made-up library.

Each page has to draw something, without an error, without scrolling sideways, without a button nobody can
name, and without "undefined" on it. Needs Chromium like test_visual.py does, and is skipped without it.

    PULSAR_WALK_OUT=<folder>   also saves a picture of each page there, and everything it noticed (walk.json)
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api", reason="pip install -r requirements-test.txt")
pytest.importorskip("PIL.Image", reason="pip install -r requirements-test.txt")

from tests.demo import serve  # noqa: E402
from tests.test_visual import browser  # noqa: E402,F401  (a fixture)

OUT = os.environ.get("PULSAR_WALK_OUT")
SIZES = {"pc": {"viewport": {"width": 1440, "height": 900}},
         "phone": {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True, "device_scale_factor": 2}}
# {playlist}, {song}... come from the made-up library (demo.py)
PAGES = """home search search/orchard explore feed library liked downloads local history stats stats/week timeline new saved
playlist/{playlist} playlist/{empty} folder/{folder} folder/gone artist/UCx album/MPREx ytplaylist/PLx genre/rock1 mygenres mood
tags tags/rated tags/notes trash tidy tidy/duplicates tidy/gone compare picks/unsorted picks/skipped picks/second picks/resting
deep/UCx discography/UCx story/{song} lines chart chart/show versus river yearbook ask look look/song when eras wrapped map/UCx trophies world
games games/daily games/tournament games/higher games/blur games/line games/year guess capsules match
looks shelf coverflow records cd tapes mixtape friends messages concerts profiles profiles/parental labels places apps
podcasts books dj plugin shop cards run intervals ears blind pad breathe words day coming festival picture globe smart swap battle ways year year/2009 swipe party
import debug debug/events debug/speed debug/devices debug/calls checkup notes/MPREx band/UCx player now lyrics
settings settings/playback settings/customize settings/quality settings/devices settings/offline settings/history settings/about""".split()

# Pages that say "Nothing here" on purpose
LOST = {"folder/gone"}

LOOK = r"""(phone) => {
  const main = document.querySelector("#main"), app = document.querySelector("#app") ?? document.body, out = {};
  const seen = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.opacity !== "0" && !e.closest("[hidden],[inert],[aria-hidden=true]"); };
  const say = (e) => `${e.tagName.toLowerCase()}${e.id ? "#" + e.id : ""}${typeof e.className === "string" && e.className ? "." + e.className.trim().split(/\s+/).slice(0, 2).join(".") : ""}`;
  const name = (e) => (e.getAttribute("aria-label") || (e.getAttribute("aria-labelledby") || "").split(" ").map((i) => document.getElementById(i)?.textContent ?? "").join("") || e.title || e.textContent || e.alt
    || [...(e.labels ?? [])].map((l) => l.textContent).join("") || e.placeholder || [...e.querySelectorAll("img[alt],svg title")].map((i) => i.alt ?? i.textContent).join("") || (e.type === "submit" || e.type === "button" ? e.value : "")).trim();
  out.wide = Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - innerWidth;
  const held = (e) => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) { const o = getComputedStyle(p); if (/auto|scroll|hidden|clip/.test(o.overflowX) && p !== main) return true; } return false; };
  const edge = main.getBoundingClientRect().right;
  out.nudged = Math.round(document.scrollingElement.scrollTop || document.body.scrollTop || app.scrollTop || app.getBoundingClientRect().top);
  out.past = [...main.querySelectorAll("*")].filter((e) => seen(e) && e.getBoundingClientRect().right > edge + 2 && !held(e)).slice(0, 5).map(say);
  out.nameless = [...document.querySelectorAll("button,a[href],input:not([type=hidden]),select,textarea,[role=button],[role=slider]")].filter((e) => seen(e) && !name(e)).map(say).slice(0, 8);
  const text = main.innerText;
  out.odd = (text.match(/\b(undefined|NaN|null|\[object \w+\])\b/g) ?? []).slice(0, 3);
  out.empty = !main.innerText.trim() && !main.querySelector("canvas,img,svg");
  out.waiting = !!main.querySelector(".skeleton,.skel");
  out.cut = [...document.querySelectorAll(".cover img")].filter((e) => { const c = e.closest(".cover").getBoundingClientRect(), r = e.getBoundingClientRect(); return seen(e) && (r.height > c.height * 1.1 || r.width > c.width * 1.1); }).slice(0, 3).map((e) => say(e.parentElement));
  out.title = (main.querySelector("h1,h2")?.textContent ?? "").trim().slice(0, 60);
  out.lost = !!main.querySelector(".lost") && main.querySelector(".lost").innerText.slice(0, 160);
  out.small = phone ? [...document.querySelectorAll("#main button,#main a[href],#main input,#main select")].filter((e) => seen(e) && !e.closest("p,li>span,small")).map((e) => [say(e), e.getBoundingClientRect(), name(e)]).filter(([, r]) => r.height < 30 || r.width < 24).map(([s, r, n]) => `${s} "${n.slice(0, 24)}" ${Math.round(r.width)}x${Math.round(r.height)}`).slice(0, 8) : [];
  out.nodes = document.querySelectorAll("*").length;
  return out;
}"""


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg needed to make the test songs")
    with serve(tmp_path_factory.mktemp("walk"), seconds=4) as (base, app):
        yield base, app


DESIGNS = "spotify ytmusic soundcloud pandora applemusic tidal amazon deezer pulsar midnight nebula".split()
NEBULA = {"flood": True, "banner": True, "backdrop": "aurora", "glass": 50, "glow": 80, "round": 1.6, "art": "rounded", "bar": "float", "seek": "glow", "lyrics": "focus", "accent": "song", "beat": True}


class Visit:
    """One browser window on the made-up Pulsar: goes from page to page and writes down what's wrong with each."""

    def __init__(self, browser, demo, size, name, **look):
        self.base, self.app = demo
        self.size, self.name, self.notes, self.wrong, self.said = size, name, {}, [], []
        self.context = browser.new_context(**SIZES[size], color_scheme="dark", locale="en-US", service_workers="block")
        if look:
            self.context.add_init_script(f"localStorage.setItem('pulsar.look', {json.dumps(json.dumps(look))})")
        pg = self.pg = self.context.new_page()
        pg.on("pageerror", lambda e: self.said.append(f"error: {str(e)[:300]}"))
        pg.on("console", lambda m: self.said.append(f"console: {m.text[:300]}") if m.type == "error" and "Failed to load resource" not in m.text else None)
        pg.on("response", lambda r: self.said.append(f"{r.status} {r.request.method} {r.url.removeprefix(self.base)[:120]}") if r.status >= 400 else None)
        pg.goto(f"{self.base}/#/home")
        pg.locator("#main h1, #main h2").first.wait_for()

    def look(self, page: str) -> None:
        pg = self.pg
        self.said.clear()
        pg.evaluate("h => { location.hash = h; }", f"#/{page.format(**self.app.state.demo)}")
        try:
            pg.wait_for_load_state("networkidle", timeout=6000)
        except sync_api.TimeoutError:
            pass  # a page that keeps asking (the live event list) never goes quiet
        try:
            pg.wait_for_function("() => !document.querySelector('#main .skeleton, #main .skel')", timeout=8000)
        except sync_api.TimeoutError:
            pass  # written down below as "waiting"
        pg.wait_for_timeout(250)
        got = self.notes[page] = pg.evaluate(LOOK, self.size == "phone") | {"said": list(self.said)}
        if OUT:
            Path(OUT, self.name).mkdir(parents=True, exist_ok=True)
            pg.screenshot(path=str(Path(OUT, self.name, page.replace("/", "_").replace("{", "").replace("}", "") + ".jpg")), type="jpeg", quality=70, scale="css")
        self.wrong += [f"{page}: {s}" for s in self.said if s.startswith(("error", "console", "5")) and "/artist-facts" not in s]  # MusicBrainz is out of reach here
        self.wrong += [f"{page}: {k} {got[k]}" for k in ("past", "nameless", "odd", "empty", "waiting", "cut") if got[k]]
        if got["wide"] > 1:
            self.wrong.append(f"{page}: {got['wide']} px too wide")
        if got["nudged"]:
            self.wrong.append(f"{page}: the whole window moved by {got['nudged']} px")
        if got["lost"] and page not in LOST:
            self.wrong.append(f"{page}: {got['lost']!r}")

    def done(self) -> None:
        self.context.close()
        if OUT:
            Path(OUT, f"walk-{self.name}.json").write_text(json.dumps(self.notes, ensure_ascii=False, indent=1), encoding="utf-8")
        assert not self.wrong, "\n" + "\n".join(self.wrong)


@pytest.mark.parametrize("size", SIZES)
def test_every_page_opens(browser, demo, size):  # noqa: F811
    v = Visit(browser, demo, size, size)
    for p in PAGES:
        v.look(p)
    v.done()


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("design", DESIGNS)
def test_every_design_with_a_song_playing(browser, demo, design, size):  # noqa: F811
    v = Visit(browser, demo, size, f"{size}-{design}", **({"theme": "spotify", **NEBULA} if design == "nebula" else {"theme": design}))
    v.look("playlist/{playlist}")
    v.pg.locator("#main .big-play").first.click()
    v.pg.wait_for_timeout(900)
    for p in ("home", "library", "playlist/{playlist}", "now", "settings/customize"):
        v.look(p)
    v.done()
