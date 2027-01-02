"""0.15.0: finishes, motion and the other choices in Settings > Customize (theme.js, polish.css)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "pulsar" / "web"
CSS = (WEB / "polish.css").read_text("utf-8")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

PAGE = """
  const saved = {};
  globalThis.localStorage = { getItem: (k) => saved[k] ?? null, setItem: (k, v) => { saved[k] = v; }, removeItem: (k) => { delete saved[k]; } };
  let reduce = false;
  globalThis.matchMedia = (q) => ({ matches: /reduced-motion/.test(q) ? reduce : !/prefers-contrast/.test(q) });
  const dataset = {}, vars = {};
  globalThis.document = { documentElement: { dataset, style: { setProperty(k, v) { vars[k] = v; }, removeProperty(k) { delete vars[k]; } } }, querySelector: () => null };
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => "" });
  const t = await import(process.argv[1]);
"""


def node(script):
    r = subprocess.run(["node", "--input-type=module", "-e", PAGE + script, (WEB / "js/theme.js").as_uri()],
                       capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_every_finish_only_uses_real_choices_and_undoes_the_last_one():
    r = node("""
      const bad = [], on = [];
      for (const f of t.FINISHES) {
        for (const [k, v] of Object.entries(f.look)) {
          const list = t.OPTIONS[k]?.map(([id]) => id) ?? { font: t.FONTS, art: t.ART, accent: t.ACCENTS }[k]?.map((x) => x.id);
          if (list && !list.includes(v)) bad.push([f.id, k, v]);
          if (t.SLIDERS[k] && (v < t.SLIDERS[k][0] || v > t.SLIDERS[k][1])) bad.push([f.id, k, v]);
          if (!(k in t.FINISH) && k !== "accent") bad.push([f.id, k]);
        }
      }
      t.setLook({ theme: "tidal", size: "110" });
      for (const f of t.FINISHES) { t.useFinish(f); on.push(t.currentFinish()?.id); }
      t.useFinish(t.FINISHES[0]);
      console.log(JSON.stringify({ bad, on, ids: t.FINISHES.map((f) => f.id), theme: t.look().theme, size: t.look().size, dataset, zoom: document.documentElement.style.zoom }));
    """)
    assert r["bad"] == [] and r["on"] == r["ids"]
    assert r["theme"] == "tidal" and r["size"] == "110" and r["zoom"] == "1.1", "a finish keeps the design and the size"
    assert r["dataset"] == {"motion": "full", "theme": "tidal"}, "nothing left over from the finishes before"


MOTION = (Path(__file__).parent.parent / "pulsar/web/js/motion.js").read_text("utf-8")


@needs_node
def test_every_choice_does_something():
    options = node("console.log(JSON.stringify(t.OPTIONS))")
    for key, choices in options.items():
        for value, _ in choices:
            if key == "shore":  # drawn by shore.js
                continue
            if key == "heart":  # moved by motion.js, not by the styles
                assert not value or re.search(rf"^  {value}: \(", MOTION, re.M), value
            elif value and value not in ("plain", "full", "rounded") or (key, value) in (("hero", "plain"), ("covers", "rounded")):
                assert f'[data-{key}="{value}"]' in CSS or key == "backdrop", (key, value)
    for part, _ in node("console.log(JSON.stringify(t.PARTS))"):
        assert f'[data-hide~="{part}"]' in CSS, part


@needs_node
def test_looks_saved_before_this_still_work():
    r = node("""
      saved["pulsar.look"] = JSON.stringify({ theme: "spotify", accent: "#ff6fb5", font: "figtree", corners: "soft", art: "round", size: "90" });
      const r = t.resolve();
      console.log(JSON.stringify({ round: r.vars["--round"], art: r.vars["--art-radius"], zoom: r.zoom, beam: r.vars["--beam"], attrs: r.attrs }));
    """)
    assert r == {"round": "1.8", "art": "50%", "zoom": 0.9, "beam": "#ff6fb5", "attrs": {"motion": "full", "art": "round"}}


@needs_node
def test_motion_follows_the_device_until_you_choose():
    r = node("""
      reduce = true;
      const auto = t.motion(); t.setLook({ motion: "full" }); const mine = t.motion();
      console.log(JSON.stringify([auto, mine]));
    """)
    assert r == ["calm", "full"]


@needs_node
def test_look_codes():
    r = node("""
      t.setLook({ theme: "deezer", accent: "song", glow: 80, round: 2, hide: ["album"], beat: true, lyrics: "focus" });
      const same = JSON.stringify(t.readLook(t.lookCode()).look) === JSON.stringify(t.look());
      const make = (o) => t.LOOK_CODE + btoa(JSON.stringify(o));
      const odd = t.readLook(make({ theme: "x", accent: "red;}", glow: 9999, font: "<b>", hide: ["album", "everything"], beat: "yes", backdrop: "url(evil)" })).look;
      console.log(JSON.stringify({ same, odd, junk: [t.readLook("pulsar-look:%%%"), t.readLook("pulsar-look:")] }));
    """)
    assert r["same"] and r["junk"] == [None, None]
    o = r["odd"]
    assert (o["theme"], o["accent"], o["glow"], o["font"], o["hide"], o["beat"], o["backdrop"]) == ("spotify", "", 100, "", ["album"], None, "")


@needs_node
def test_accent_from_the_cover():
    script = """
      const { accentOf } = await import(process.argv[1]);
      console.log(JSON.stringify([accentOf("hsl(50 60% 35%)"), accentOf("hsl(230 60% 35%)", true), accentOf("hsl(0 3% 40%)"), accentOf(null)]));
    """
    src = (WEB / "js/tint.js").read_text("utf-8").replace('import { getToken } from "./api.js";', "")
    url = "data:text/javascript;base64," + __import__("base64").b64encode(src.encode()).decode()
    r = subprocess.run(["node", "--input-type=module", "-e", script, url], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    yellow, blue, gray, none = json.loads(r.stdout)
    assert yellow["on"] == "#000000" and blue["on"] == "#ffffff"
    assert gray is None and none is None, "a gray cover keeps the theme's own accent"


def test_the_page_gets_the_finish_before_it_draws():
    index = (WEB / "index.html").read_text("utf-8")
    assert "look.attrs" in index and index.index("soundcloud.css") < index.index("polish.css")
    fonts = set(re.findall(r'url\("(fonts/[^"]+)"\)', CSS))
    assert len(fonts) == 6
    for f in fonts:
        assert (WEB / f).is_file() and (WEB / "fonts" / f"OFL-{Path(f).stem}.txt").is_file()


@needs_node
def test_the_pulsing_can_be_turned_off_in_every_theme():
    """The Pulsar theme pulsed with the music whatever the switch said."""
    r = node("""
      const at = (look) => { saved["pulsar.look"] = JSON.stringify(look); const a = t.resolve().attrs; return [t.lookSwitch("beat"), a.beat ?? null, t.lookSwitch("bars"), a.bars ?? null]; };
      console.log(JSON.stringify([at({ theme: "spotify" }), at({ theme: "pulsar" }), at({ theme: "pulsar", beat: false }), at({ theme: "spotify", beat: true, bars: false })]));
    """)
    assert r == [[False, None, True, None], [True, None, True, None], [False, "off", True, None], [True, "on", False, "off"]]
    assert 'root.dataset.beat === "on"' in MOTION and ':root[data-beat]' not in CSS
    assert ':root[data-bars="off"] .app .row.is-current .r-num .eq' in (WEB / "styles.css").read_text("utf-8")


@needs_node
def test_reset_puts_every_switch_back():
    r = node("""
      t.setLook(Object.fromEntries(t.SWITCHES.map(([k, , , on]) => [k, !on])));
      t.resetLook();
      console.log(JSON.stringify(t.SWITCHES.filter(([k, , , on]) => t.lookSwitch(k) !== on).map(([k]) => k)));
    """)
    assert r == []
