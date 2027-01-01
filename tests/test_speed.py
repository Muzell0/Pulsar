"""How much work Pulsar asks of the computer: what stops in a game, behind other windows, and when it's closed."""
import re
from pathlib import Path

from tests.test_out import node

WEB = Path(__file__).parents[1] / "pulsar" / "web"
JS = WEB / "js"

# A clock that only moves when told to, with a screen that draws 240 times a second.
CLOCK = """
let now = 0, queue = [], n = 0;
const at = (t, f, ...a) => { queue.push([t, ++n, f, a]); return n; }, drop = (id) => { queue = queue.filter((q) => q[1] !== id); };
globalThis.performance = { now: () => now };
globalThis.requestAnimationFrame = (f) => at((Math.floor(now * 0.24 + 1e-6) + 1) / 0.24, (t) => f(t));
globalThis.setTimeout = (f, ms = 0, ...a) => at(now + ms, f, ...a);
globalThis.clearTimeout = globalThis.clearInterval = drop;
globalThis.setInterval = (f, ms) => { const id = ++n, go = () => { queue.push([now + ms, id, go, []]); f(); }; queue.push([now + ms, id, go, []]); return id; };
const pass = (ms) => { const end = now + ms; for (;;) { queue.sort((a, b) => a[0] - b[0] || a[1] - b[1]); if (!queue.length || queue[0][0] > end) break; const [t, , f, a] = queue.shift(); now = t; f(...(a.length ? a : [now])); } now = end; };
const tags = new Set(), on = {};
document.documentElement.hasAttribute = (k) => tags.has(k);
document.documentElement.toggleAttribute = (k, v = !tags.has(k)) => { v ? tags.add(k) : tags.delete(k); return v; };
globalThis.addEventListener = (k, f) => (on[k] ??= []).push(f);
globalThis.dispatchEvent = (e) => { for (const f of on[e.type] ?? []) f(e); };
let here = true;
document.hasFocus = () => here;
const go = (k, detail) => dispatchEvent({ type: k, detail });
const game = (v) => { document.documentElement.toggleAttribute("data-gaming", v); go("pulsar:gaming", v); };
"""


def run(js):
    return node(CLOCK + js)


def test_what_waits_for_a_game_starts_again_after_it():
    out = run(f"""const m = await import({(JS / 'pace.js').as_uri()!r});
    let drawn = 0;
    const end = m.frames(() => drawn++, 30, {{ away: 5, game: 0 }}), count = (ms) => {{ const was = drawn; pass(ms); return drawn - was; }};
    const front = count(2000); here = false; count(500); const away = count(2000); here = true; count(500);
    tags.add("data-gaming"); count(500); const busy = count(5000); tags.delete("data-gaming"); count(1500);
    const after = count(2000); end(); pass(100); const ended = count(2000);
    console.log(JSON.stringify({{ front, away, game: busy, after, ended, left: queue.length }}));""")
    assert 50 <= out["front"] <= 72 and 8 <= out["away"] <= 12 and out["game"] == 0, "nothing at all in a game"
    assert 50 <= out["after"] <= 72 and out["ended"] == 0 and out["left"] == 0


def test_everything_that_moves_can_be_stopped():
    """Each visit to the player page used to leave a loop running for good."""
    for f in JS.glob("*.js"):
        if f.name == "pace.js":
            continue
        for line in re.findall(r"^.*\bframes\(.*$", f.read_text("utf-8"), re.M):
            if "import " in line or f.name in ("engine.js", "wall.js"):  # these run as long as the page does
                continue
            assert re.search(r"(=|return) *frames\(", line), f"{f.name} throws away the way to stop: {line.strip()}"


def test_the_music_video_stops_for_a_game_and_behind_other_windows():
    out = run(f"""
    let made = 0, gone = 0, st = 1, calls = [];
    const box = {{ hidden: true, set innerHTML(x) {{}} }}, btn = {{ addEventListener() {{}}, setAttribute() {{}} }};
    document.querySelector = (s) => s === "#np-video" ? box : s === "#np-video-btn" ? btn : s === ".np" ? {{}} : null;
    globalThis.getComputedStyle = () => ({{ display: "block", visibility: "visible" }});
    globalThis.fetch = async () => ({{ ok: true, status: 200, headers: {{ get: () => "application/json" }}, json: async () => ({{ video: "v1" }}) }});
    globalThis.YT = {{ Player: class {{ constructor() {{ made++; st = 1; }} destroy() {{ gone++; }} getCurrentTime() {{ return 0; }} getDuration() {{ return 200; }} getPlayerState() {{ return st; }} playVideo() {{ st = 1; }} pauseVideo() {{ st = 2; }} seekTo() {{}} mute() {{}} }} }};
    const v = await import({(JS / 'video.js').as_uri()!r});
    const settle = async () => {{ for (let i = 0; i < 20; i++) await null; }};
    await v.follow({{ playing: true, current: {{ id: "yt:a", source: "youtube" }} }}); await settle();
    const first = {{ made, st }};
    here = false; go("blur"); pass(4000); const glance = st; pass(4000); const away = {{ st, hidden: box.hidden }};
    await v.follow({{ playing: true, current: {{ id: "yt:a", source: "youtube" }} }}); const still = st;
    here = true; go("focus"); const back = {{ st, hidden: box.hidden }};
    game(true); pass(6000); await settle(); const inGame = {{ made, gone }};
    game(false); pass(4000); await settle();
    console.log(JSON.stringify({{ first, glance, away, still, back, inGame, after: made }}));""")
    assert out["first"] == {"made": 1, "st": 1}
    assert out["glance"] == 1, "a quick look at another window doesn't stop it"
    assert out["away"] == {"st": 2, "hidden": True} and out["still"] == 2, "a message from the server doesn't start it again"
    assert out["back"] == {"st": 1, "hidden": False}
    assert out["inGame"] == {"made": 1, "gone": 1} and out["after"] == 2


def test_the_wall_of_lyrics_is_drawn_small():
    css, js = (WEB / "wall.css").read_text("utf-8"), (JS / "wall.js").read_text("utf-8")
    assert "blur(80px)" not in css and "infinite" not in css
    assert 'width="96"' in (WEB / "wall.html").read_text("utf-8") and "game: 0" in js


def test_what_turns_forever_waits_while_youre_away():
    """Every endless animation is either short-lived (a spinner) or on the list in extras.css."""
    rest = re.search(r":root\[data-away\] :is\(([^)]*)\)", (WEB / "extras.css").read_text("utf-8"))[1]
    passing = ("#btn-update", ".spinner", ".skeleton", ".check-list", ".map-dot.busy", ".cx-page", ".move-dial", ".bubble.typing")
    for f in ("styles", "polish", "extras", "gadgets", "cinema", "more"):
        css = re.sub(r"/\*.*?\*/", "", (WEB / f"{f}.css").read_text("utf-8"), flags=re.S)
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            if re.search(r"animation:[^;]*infinite", body) and not any(p in sel for p in passing):
                last = sel.strip().split()[-1]
                assert re.search(r"(^|[\s,])" + re.escape(last.split(":")[0]) + r"(,|$)", rest) or any(last in x for x in rest.split(",")), f"{f}.css: {sel.strip()}"


def test_a_new_songs_color_is_set_on_the_page_once():
    out = run(f"""
    const made = (name) => {{ const e = {{ name, set: [], dataset: {{}}, hidden: false, getAttribute: () => null, setAttribute() {{}}, removeAttribute() {{}}, classList: {{ add() {{}}, remove() {{}}, toggle() {{}} }} }}; e.style = {{ setProperty: (k, v) => e.set.push(v), removeProperty: () => e.set.push(null) }}; return e; }};
    const np = made("np"), bar = made("bar"), halo = made("halo"), app = made("app");
    globalThis.MutationObserver = class {{ observe() {{}} }};
    document.documentElement.dataset.motion = "full";
    document.querySelectorAll = (s) => s.startsWith(".np, .bar") ? [np, bar] : [];
    document.querySelector = (s) => s === "#np-halo" ? halo : made(s);
    const m = await import({(JS / 'motion.js').as_uri()!r});
    m.songColor(app, "hsl(10 50% 50%)", null); app.set.length = np.set.length = 0;
    m.songColor(app, "hsl(200 50% 50%)", null); pass(1000);
    console.log(JSON.stringify({{ app: app.set, steps: np.set.length, last: np.set.at(-1) }}));""")
    assert out["app"] == ["hsl(200 50% 50%)"] and out["steps"] > 10 and out["last"] is None
