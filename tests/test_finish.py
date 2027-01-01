"""The small things that make it feel finished: pages that stay put, a way back from everywhere on a phone, and lists that don't jump."""
import re
from pathlib import Path

from tests.test_loudness import needs_node
from tests.test_out import node

WEB = Path(__file__).parents[1] / "pulsar" / "web"
JS = WEB / "js"


def test_a_jump_to_something_on_the_page_cant_move_the_window():
    css = (WEB / "styles.css").read_text("utf-8")
    assert re.search(r"^body \{ position: relative; overflow: clip; \}", css, re.M)
    assert "overflow: clip;" in re.search(r"^\.app \{.*?\}", css, re.S | re.M)[0]


# A page as phoneHeads() sees it: what's in it, and what gets put at the start of it.
PAGE = f"""
const watching = [];
globalThis.innerWidth = 390;
globalThis.MutationObserver = class {{ constructor(f) {{ this.f = f; }} observe(el) {{ watching.push([el, this.f]); }} }};
const changed = (el) => watching.filter(([x]) => x === el).forEach(([, f]) => f());
const you = await import({(JS / 'you.js').as_uri()!r});
function page({{ title, hero, back, had }}) {{
  const h1 = title && {{ textContent: title }}, out = {{ bar: null, h1 }};
  const box = {{
    querySelector: (s) => s.includes(".page-title") ? h1 ?? null : s.includes(".look-back") ? (back ? {{ getAttribute: () => back }} : null) : null,
    insertAdjacentHTML(at, html) {{ const b = {{ textContent: "" }}, c = new Set(); out.bar = {{ href: /href="([^"]*)"/.exec(html)[1], b, c }}; box.firstElementChild = {{ querySelector: () => b, classList: {{ add: (x) => c.add(x) }} }}; }} }};
  out.main = (s) => s === ":scope > .page" ? (hero ? null : box) : s === ":scope > .hero" ? (hero ? {{}} : null) : s.includes("data-back") ? (had || out.bar ? {{}} : null) : box.querySelector(s);
  out.box = box;
  return out;
}}
let now;
const main = {{ dataset: {{}}, querySelector: (s) => now.main(s), querySelectorAll: () => [], insertAdjacentHTML: (...a) => now.box.insertAdjacentHTML(...a), get firstElementChild() {{ return now.box.firstElementChild; }} }};
you.phoneHeads(main, (n) => n === "home");
const show = (name, what) => {{ now = page(what); main.dataset.page = name; changed(main); return now.bar && {{ href: now.bar.href, title: now.bar.b.textContent, over: now.bar.c.has("over") }}; }};
"""


def test_every_page_has_a_way_back_on_a_phone():
    out = node(PAGE + """
    const ways = show("ways", { title: "More ways to play" });
    const game = show("games", { title: "Blurry cover", back: "#/games" });
    now.h1.textContent = "Yes! 120 points"; changed(now.h1); const later = now.bar.b.textContent;
    console.log(JSON.stringify({ ways, game, later, album: show("album", { hero: true }), home: show("home", { title: "Home" }), stats: show("stats", { title: "Stats", had: true }) }));""")
    assert out["ways"] == {"href": "#/home", "title": "More ways to play", "over": False}
    assert out["game"] == {"href": "#/games", "title": "Blurry cover", "over": False} and out["later"] == "Yes! 120 points"
    assert out["album"]["over"] and out["album"]["title"] == ""
    assert out["home"] is None, "a tab is one tap away"
    assert out["stats"] is None, "it has one already"


def test_the_title_isnt_there_twice():
    css = (WEB / "styles.css").read_text("utf-8")
    assert ".sub-head:not(.over) ~ .page-title { display: none; }" in css and ".sub-head:not(.over) ~ .look-back" in css


def test_the_tab_youre_on_is_in_view_on_a_phone():
    out = node(PAGE + """
    const row = { scrollWidth: 900, clientWidth: 360, scrollLeft: 0, getBoundingClientRect: () => ({ left: 0, width: 360 }), querySelector: () => ({ getBoundingClientRect: () => ({ left: 600, width: 100 }) }) };
    const short = { ...row, scrollWidth: 300 }, main2 = { querySelectorAll: () => [row, short] };
    you.showChosen(main2); const phone = [row.scrollLeft, short.scrollLeft];
    row.scrollLeft = 0; globalThis.innerWidth = 1400; you.showChosen(main2);
    console.log(JSON.stringify({ phone, pc: row.scrollLeft }));""")
    assert out == {"phone": [470, 0], "pc": 0}


def test_a_picture_dropped_on_the_window_becomes_a_design_and_music_still_plays():
    js = f"""
    const on = {{}}; globalThis.addEventListener = (k, f) => (on[k] ??= []).push(f);
    let box = null;
    document.createElement = () => ({{ style: {{}}, classList: {{ toggle() {{}} }}, remove() {{ box = null; }}, querySelectorAll() {{ return [...this.innerHTML.matchAll(/data-to="(\\w+)"/g)].map(([, to]) => ({{ dataset: {{ to }}, classList: {{ toggle() {{}} }} }})); }} }});
    document.body.append = (b) => {{ box = b; }};
    const {{ dropZone }} = await import({(JS / 'drop.js').as_uri()!r});
    dropZone(() => {{}});
    const drag = async (...types) => {{
      on.dragover.at(-1)({{ dataTransfer: {{ types: ["Files"], items: types.map((type) => ({{ type }})) }}, target: {{}}, preventDefault() {{}} }});
      const said = box.querySelectorAll().map((x) => x.dataset.to);
      await new Promise((ok) => setTimeout(ok, 450));  // the pointer left
      return said;
    }};
    console.log(JSON.stringify([await drag("image/png"), await drag("image/png", "audio/mpeg"), await drag("audio/mpeg")]));"""
    assert node(js) == [["look"], ["play", "queue"], ["play", "queue"]]


def test_holding_an_album_plays_a_bit_of_a_few_songs():
    out = node(f"""
    document.querySelector = () => ({{ ...document.createElement(), classList: {{ add() {{}}, remove() {{}}, toggle() {{}} }}, append() {{}}, replaceChildren() {{}} }});
    const on = {{}}, heard = [], root = {{ addEventListener: (k, f) => {{ on[k] = f; }} }}, row = {{ addEventListener() {{}} }};
    globalThis.Audio = class {{ set src(v) {{ heard.push(decodeURIComponent(v.split("/").pop())); }} addEventListener() {{}} play() {{ return Promise.resolve(); }} pause() {{ heard.push("stop"); }} removeAttribute() {{}} load() {{}} }};
    const real = setTimeout; globalThis.setTimeout = (f, ms, ...a) => real(f, ms / 100, ...a);
    const wait = (ms) => new Promise((ok) => real(ok, ms)), t = await import({(JS / 'touch.js').as_uri()!r});
    const songs = Array.from({{ length: 12 }}, (_, i) => ({{ id: `yt:${{i}}`, title: "s", artists: [] }}));
    songs[3].blocked = "gone";
    let thing = {{ title: "An album", tracks: async () => songs }};
    t.enableHold(root, ".card", () => thing);
    const hold = async (ms) => {{ on.touchstart({{ touches: [{{ clientX: 0, clientY: 0 }}], target: {{ closest: (s) => s === ".card" ? row : null }} }}); await wait(ms); on.touchend(); const said = heard.splice(0); return said; }};
    const whole = await hold(400), short = await hold(70);
    thing = {{ id: "yt:one", title: "One", artists: [] }};
    console.log(JSON.stringify({{ whole, short, one: await hold(40), few: t.taste(songs.slice(0, 2)).length }}));""")
    assert out["whole"] == ["yt:0", "yt:2", "yt:6", "yt:9", "stop"]
    assert out["short"][-1] == "stop" and 1 <= len(out["short"]) - 1 <= 3, "letting go ends it"
    assert out["one"] == ["yt:one", "stop"] and out["few"] == 2


def test_the_secure_address_at_home_isnt_away():
    js = """
    location.hostname = "%s"; Object.defineProperty(globalThis, "navigator", { value: { userAgent: "", connection: %s }, configurable: true });
    localStorage.getItem = (k) => k === "pulsar.saver" ? "away" : null;
    globalThis.fetch = async () => ({ ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({ home: %s }) });
    const a = await import("%s"), first = a.streamUrl("yt:x").includes("small=");
    await new Promise((ok) => setTimeout(ok, 5));
    console.log(JSON.stringify([first, a.streamUrl("yt:x").includes("small="), a.away()]));"""
    ask = lambda host, net, home: node(js % (host, net, home, (JS / "api.js").as_uri()))
    assert ask("pc.tail1.ts.net", "undefined", "true") == [True, False, False], "an iPhone on your own Wi-Fi"
    assert ask("pc.tail1.ts.net", "undefined", "null") == [True, True, True], "nobody knows: the careful way"
    assert ask("pc.tail1.ts.net", '{ type: "wifi" }', "null") == [False, False, False]
    assert ask("pc.tail1.ts.net", '{ type: "cellular" }', "true") == [True, True, True]
    assert ask("192.168.1.5", "undefined", "null") == [False, False, False]


def test_start_over_in_arrange_home_keeps_the_music():
    home = (JS / "home.js").read_text("utf-8")
    assert "location.reload" not in home and "d.close(); again();" in home
    assert "home.dialog(main, ctx.go)" in (JS / "views.js").read_text("utf-8")


def test_skipping_with_a_swipe_can_be_felt():
    main = (JS / "main.js").read_text("utf-8")
    assert "const skip = (by) => { buzz();" in main and "> 70) skip(dx);" in main and "> 60) skip(by);" in main


@needs_node
def test_a_new_page_comes_with_a_whoosh_only_when_you_want_sounds():
    js = """
    const on = {}, made = []; globalThis.addEventListener = (k, f) => (on[k] ??= []).push(f);
    const line = () => ({ setValueAtTime() {}, linearRampToValueAtTime() {}, exponentialRampToValueAtTime() {} });
    globalThis.AudioContext = class { currentTime = 0; sampleRate = 8000; destination = {}; resume() {} suspend() {}
      createBuffer(c, n) { return { getChannelData: () => new Float32Array(n) }; }
      createBufferSource() { return { connect: (x) => x, start: () => made.push("air") }; }
      createBiquadFilter() { return { Q: {}, frequency: line(), connect: (x) => x }; }
      createGain() { return { gain: line(), connect: (x) => x }; } };
    localStorage.getItem = (k) => k === "pulsar.sounds" ? "%s" : null;
    await import("%s");
    (on.hashchange ?? []).forEach((f) => f({}));
    console.log(JSON.stringify(made)); process.exit(0);"""
    assert node(js % ("1", (JS / "dress.js").as_uri())) == ["air"] and node(js % ("", (JS / "dress.js").as_uri())) == []
