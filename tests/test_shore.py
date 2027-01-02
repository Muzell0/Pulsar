"""The seaside background: the right beach at the right hour, drawn without a hitch, and hardly any work. Runs under Node."""
from pathlib import Path

from tests.test_loudness import needs_node
from tests.test_out import node

WEB = Path(__file__).resolve().parents[1] / "pulsar" / "web"
USE = f"const s = await import({(WEB / 'js/shore.js').as_uri()!r});"


@needs_node
def test_the_beach_follows_the_clock_unless_you_pick():
    out = node(USE + """
      const at = (h, m = 0) => s.hourNow("", new Date(2027, 0, 1, h, m));
      console.log(JSON.stringify({ hours: [2, 7, 12, 18, 22].map((h) => s.partAt(at(h))), half: at(6, 30),
        picked: Object.keys(s.PARTS).map((p) => s.partAt(s.hourNow(p))), colors: Array.from({ length: 97 }, (_, i) => s.colorsAt(Math.min(23.99, i / 4))).flat(2).every((v) => v >= 0 && v <= 255) }));""")
    assert out == {"hours": ["night", "morning", "day", "evening", "night"], "half": 6.5,
                   "picked": ["morning", "day", "evening", "night"], "colors": True}


@needs_node
def test_every_hour_draws_and_nothing_is_off_the_scale():
    out = node(USE + """
      let bad = 0, calls = 0;
      const grad = { addColorStop() {} };
      const g = new Proxy({}, { get: (t, k) => (...a) => { calls++; if (a.some((v) => typeof v === "number" && !Number.isFinite(v))) bad++; return /create/.test(String(k)) ? grad : undefined; }, set: () => true });
      let most = 0;
      for (const [w, h] of [[800, 450], [390, 800]]) for (let hour = 0; hour < 24; hour += 0.5) for (const on of [true, false]) { calls = 0; s.shore(g, w, h, hour * 7, hour, on); most = Math.max(most, calls); }
      console.log(JSON.stringify({ bad, most }));""")
    assert out["bad"] == 0 and out["most"] < 4000


def test_it_rests_when_nobody_can_see_it():
    js = (WEB / "js/motion.js").read_text("utf-8")
    part = js[js.index("async function seaside()"):]
    assert "document.hidden" in part and ".stage:not([hidden], .docked)" in part and "frames(draw, 12, { away: 2, game: 0 })" in part
    assert '"js/shore.js"' in (WEB / "sw.js").read_text("utf-8")
