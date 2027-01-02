"""How much work Pulsar asks of the computer: what stops in a game, behind other windows, and when it's closed."""
import io
import re
from pathlib import Path

import pytest

from pulsar import covers, pc
from pulsar.shell import Shell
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
    passing = ("#btn-update", ".spinner", ".app.getting", ".skeleton", ".check-list", ".map-dot.busy", ".cx-page", ".move-dial", ".bubble.typing")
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


def test_a_list_isnt_drawn_again_for_every_song_that_downloads():
    """Only the mark in front of the artist changes, and it goes when the download does."""
    views = (JS / "views.js").read_text("utf-8")
    cls = re.search(r"^class TrackList \{.*?^\}", views, re.S | re.M)[0]
    out = run(f"""
    const {{ srcHTML }} = await import({(JS / 'ui.js').as_uri()!r});
    const store = {{ liked: new Set(["a"]), saved: new Set(["b"]) }}, $$ = (s, el) => el.rows, $ = (s, row) => s === ".src" ? row.src : row.like;
    {cls}
    const row = (i) => ({{ dataset: {{ i }}, src: {{ outerHTML: "" }}, like: {{ sets: 0, v: i ? "false" : "true", getAttribute() {{ return this.v; }}, setAttribute(k, v) {{ this.sets++; this.v = v; }} }} }});
    const tracks = ["a", "b", "c"].map((id) => ({{ id, source: "youtube" }})), list = Object.create(TrackList.prototype), rows = tracks.map((_, i) => row(i));
    let drawn = 0;
    Object.assign(list, {{ tracks, all: tracks, el: {{ rows }}, had: new Set(["b"]), render() {{ drawn++; }} }});
    store.saved.add("a"); list.refresh(); const landed = rows.map((r) => r.src.outerHTML.includes("dl"));
    store.saved.delete("b"); list.refresh(); const gone = rows[1].src.outerHTML;
    rows.forEach((r) => {{ r.src.outerHTML = ""; }}); list.refresh();
    console.log(JSON.stringify({{ drawn, landed, gone, again: rows.map((r) => r.src.outerHTML).join(""), hearts: rows.map((r) => r.like.sets), flag: tracks[1].downloaded }}));""")
    assert out["drawn"] == 0 and out["landed"] == [True, False, False] and "i-yt" in out["gone"]
    assert out["again"] == "" and out["hearts"] == [0, 0, 0] and out["flag"] is False


def test_rows_out_of_sight_cost_nothing():
    css = (WEB / "styles.css").read_text("utf-8")
    rule = re.search(r"^\.tracks > \.row(:not\([^)]*\)) \{([^}]*)\}", css, re.M)
    assert "content-visibility: auto" in rule[2] and "contain-intrinsic-size: auto" in rule[2]
    assert all(x in rule[1] for x in (":hover", ":focus-within", ".is-current", ".swiping")), "a heart's sparks fly out of their row"


def picture(wide=1200, color=(200, 40, 40)):
    Image = pytest.importorskip("PIL.Image")
    out = io.BytesIO()
    Image.new("RGB", (wide, wide), color).save(out, "JPEG")
    return out.getvalue()


def wide(data):
    from PIL import Image
    return Image.open(io.BytesIO(data)).width


def test_your_own_covers_are_sent_as_small_as_theyre_shown(client, tmp_path, monkeypatch):
    app = client.app
    folder = tmp_path / "Album"
    folder.mkdir()
    (folder / "cover.jpg").write_bytes(big := picture())
    for n in "ab":
        (folder / f"{n}.mp3").write_bytes(b"x")
        app.state.db.upsert_local([{"id": f"local:{n}", "path": str(folder / f"{n}.mp3"), "mtime": 1, "title": n, "artists": [], "album": "A", "duration": 1, "has_cover": 1}])
    r = client.get("/api/cover/local:a?s=120")
    assert r.status_code == 200 and wide(r.content) == 120 and len(r.content) < len(big) / 3 and r.headers["cache-control"]
    assert wide(client.get("/api/cover/local:a?s=600").content) == 600
    assert client.get("/api/cover/local:a").content == big and client.get("/api/cover/local:a?s=77").content == big
    kept = app.state.covers.folder
    client.get("/api/cover/local:b?s=120")
    assert len(list(kept.iterdir())) == 2, "one picture for the whole album"
    monkeypatch.setattr(covers.local, "find_cover", lambda p: pytest.fail("the song was opened again for a picture that's there"))
    assert wide(client.get("/api/cover/local:b?s=120").content) == 120


def test_small_covers_dont_pile_up_and_odd_ones_go_out_as_they_are(tmp_path, monkeypatch):
    c = covers.Covers(tmp_path / "small", most=20_000)
    for n in range(40):
        (d := tmp_path / str(n)).mkdir()
        (d / "cover.jpg").write_bytes(picture(400, (n * 6, 90, 200 - n * 3)))
        (d / "x.mp3").write_bytes(b"x")
        assert wide(c.small(d / "x.mp3", 300)[0]) == 300
    assert sum(f.stat().st_size for f in c.folder.iterdir()) <= 20_000
    song = tmp_path / "0" / "x.mp3"
    assert wide(c.small(song, 600)[0]) == 400, "never made bigger"
    (tmp_path / "1" / "cover.jpg").write_bytes(b"not a picture")
    assert covers.Covers(tmp_path / "other").small(tmp_path / "1" / "x.mp3", 120)[0] == b"not a picture"
    assert c.small(tmp_path / "gone.mp3", 120) is None


def test_the_page_asks_for_the_small_ones():
    out = node(f"""const ui = await import({(JS / 'ui.js').as_uri()!r}); console.log(JSON.stringify(ui.pic("/api/cover/local:a")));""")
    assert "/api/cover/local:a?s=120" in out and "120w" in out and "600w" in out


# ---- starting light ----
LATER = re.findall(r'"(\w+)"', re.search(r"LATER = \[(.*?)\]", (JS / "later.js").read_text("utf-8"), re.S)[1])


def test_pages_you_rarely_open_arent_loaded_at_the_start():
    first = {Path(f).stem for f in Shell(WEB).scripts()}
    assert not first & set(LATER), "something loaded at the start imports one of these"
    assert len(first) < 100
    asked = {n for f in JS.glob("*.js") for n in re.findall(r'(?<![\w.])(?:later|lazy|use|setup|loaded)\("(\w+)"', f.read_text("utf-8"))}
    assert asked == set(LATER), "a name with no file behind it, or a file nobody asks for"


def test_every_script_is_there_for_when_the_pc_is_away():
    sw = (WEB / "sw.js").read_text("utf-8")
    missing = [f.name for f in JS.glob("*.js") if f'"js/{f.name}"' not in sw]
    assert not missing


def test_every_page_asks_its_script_for_something_it_has():
    views = (JS / "views.js").read_text("utf-8")
    pages = re.findall(r'lazy\("(\w+)", \([^)]*\) => m\.(\w+)\(', views) + [x for f in JS.glob("*.js") for x in re.findall(r'use\("(\w+)", \((?:m|g)\) => (?:alive\(\) && )?[mg]\.(\w+)\(', f.read_text("utf-8"))]
    assert len(pages) > 50
    for file, name in pages:
        assert re.search(rf"^export (?:async )?(?:function|const) {name}\b", (JS / f"{file}.js").read_text("utf-8"), re.M), f"{file}.js has no {name}"


def test_a_script_is_set_up_once_and_a_failed_one_can_be_tried_again(tmp_path):
    (tmp_path / "later.js").write_text((JS / "later.js").read_text("utf-8"), "utf-8")
    (tmp_path / "ui.js").write_text("export const toast = () => {};", "utf-8")
    (tmp_path / "past.js").write_text("export const log = []; export const init = (x) => log.push(x);", "utf-8")
    (tmp_path / "story.js").write_text("""import { log } from "./past.js"; export const was = () => log.join();""", "utf-8")
    (tmp_path / "package.json").write_text('{"type": "module"}', "utf-8")
    out = node(f"""const l = await import({(tmp_path / 'later.js').as_uri()!r}), fs = await import("node:fs");
    l.setup("past", (m) => m.init("ready"));
    const before = l.loaded("story") === undefined, story = await l.later("story"), was = story.was();
    await l.later("past"); l.setup("past", (m) => m.init("late"));
    const said = await l.later("cards").then(() => "", (e) => e.message);
    fs.writeFileSync({str(tmp_path / 'cards.js')!r}, "export const page = () => 7;");
    const again = (await l.later("cards")).page();
    console.log(JSON.stringify({{ before, was, all: story.was(), said, again }}));""")
    assert out["before"] and out["was"] == "ready" and out["all"] == "ready,late"
    assert "try again" in out["said"] and out["again"] == 7


def test_every_name_a_script_asks_another_for_exists():
    """One that doesn't keeps the whole page (or that part of it) from opening."""
    has = {}
    for f in JS.glob("*.js"):
        s = f.read_text("utf-8")
        has[f.name] = set(re.findall(r"^export (?:async )?(?:function\*?|const|let|class) ([\w$]+)", s, re.M)) | {n.split(" as ")[-1].strip() for b in re.findall(r"^export \{([^}]*)\}", s, re.M) for n in b.split(",")}
        for line in re.findall(r"^export (?:const|let) ([^\n]*);", s, re.M):
            has[f.name] |= set(re.findall(r"(?:^|, )([\w$]+) = ", line))
    for f in JS.glob("*.js"):
        for names, other in re.findall(r'^(?:import|export) \{([^}]*)\} from "\./([\w.-]+)"', f.read_text("utf-8"), re.M):
            for n in names.split(","):
                if n := n.split(" as ")[0].strip():
                    assert n in has[other], f"{f.name} wants {n} from {other}"


def test_the_pcs_settings_are_only_read_again_when_they_changed(tmp_path, monkeypatch):
    pc.save(tmp_path, {"lights": {"on": True}})
    reads, read = [], Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: reads.append(self.name) or read(self, *a, **k))
    for _ in range(5):
        pc.load(tmp_path)["lights"]["on"] = "changed by whoever asked"
    assert pc.load(tmp_path) == {"lights": {"on": True}} and len(reads) == 1
    pc.save(tmp_path, {"lights": {"on": False}})
    assert pc.load(tmp_path) == {"lights": {"on": False}}
    (tmp_path / "pc.json").write_text('{"by": "hand"}', "utf-8")
    assert pc.load(tmp_path) == {"by": "hand"}
    (tmp_path / "pc.json").unlink()
    assert pc.load(tmp_path) == {}


def test_pages_let_go_of_what_they_listened_to():
    """Each of these kept the whole page it was made for, every time you opened it."""
    js = {f: (WEB / "js" / f"{f}.js").read_text("utf-8") for f in ("flow", "charts", "desk", "offline", "library", "views", "scout", "you")}
    assert 'removeEventListener("keydown", keys, true)' in js["flow"]
    assert "wire(main" not in js["charts"] and "main.addEventListener" not in js["charts"] and "main.addEventListener" not in js["views"]
    assert js["desk"].count('addEventListener("pulsar:onair"') == js["offline"].count("store.onChange(") == 1
    assert 'removeEventListener("pulsar:panels", this.onPanels)' in js["library"] and 'leave(() => document.removeEventListener("paste"' in js["scout"]
    assert 'closest("a[data-back]")' in js["you"]  # "Put back" in the trash isn't the way back
