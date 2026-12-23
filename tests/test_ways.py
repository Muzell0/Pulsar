"""0.18.0: tablets, screen readers, your own layout, picking the speaker, and quiet for calls."""
import json
import subprocess

from pulsar import calls

from .test_looks import WEB, needs_node

STUB = """
  const el = () => ({ classList: { contains: () => false, toggle() {} }, dataset: {}, style: { setProperty() {}, removeProperty() {} }, toggleAttribute() {}, setAttribute() {}, addEventListener() {}, querySelectorAll: () => [], querySelector: () => null, append() {} });
  globalThis.document = { querySelector: () => el(), querySelectorAll: () => [], getElementById: () => null, createElement: el, addEventListener() {}, documentElement: el(), body: el() };
  globalThis.localStorage = globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  globalThis.location = { hash: "", search: "", origin: "http://x", href: "http://x/", hostname: "x" }; globalThis.window = globalThis;
  globalThis.matchMedia = () => ({ matches: true, addEventListener() {} }); globalThis.MutationObserver = class { observe() {} };
"""


def node(name, code):
    r = subprocess.run(["node", "--input-type=module", "-e", f"{STUB}\nconst m = await import(process.argv[1]);\nconsole.log(JSON.stringify((() => {{ {code} }})()));", (WEB / "js" / name).as_uri()],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_which_programs_are_calls():
    assert calls.app_of(r"C:#Users#ada#AppData#Local#Discord#app-1.0.9#Discord.exe") == "Discord"
    assert calls.app_of("MSTeams_8wekyb3d8bbwe") == "Teams"
    assert calls.app_of("C:#obs-studio#bin#obs64.exe") is None and calls.app_of("C:#Pulsar#Pulsar.exe") is None
    assert calls.using([("C:#x#Discord.exe", 133), ("C:#x#Zoom.exe", 0)]) == "Zoom"
    assert calls.using([("C:#x#Discord.exe", 133), ("C:#x#game.exe", 0)]) is None


def test_a_call_starts_and_ends():
    told, rows = [], []
    c = calls.Calls(told.append, lambda: rows)
    c.set({"on": True, "how": "pause"})
    rows.append(("C:#x#Discord.exe", 0))
    c.look()
    assert not told                    # one look could be a program checking the microphone
    c.look()
    c.look()
    assert told == [{"type": "call", "app": "Discord", "how": "pause"}]
    rows[0] = ("C:#x#Discord.exe", 133)
    c.look()
    c.look()
    assert told[-1]["app"] is None and len(told) == 2


def test_turning_it_off_in_a_call_brings_the_music_back():
    told = []
    c = calls.Calls(told.append, lambda: [("C:#x#Zoom.exe", 0)])
    c.set({"on": True})
    c.look()
    c.look()
    c.set({"on": False})
    assert [t["app"] for t in told] == ["Zoom", None]


def test_the_setting(client):
    r = client.put("/api/pc/calls", json={"on": True, "how": "pause"}).json()
    assert r["calls"]["on"] and r["calls"]["how"] == "pause"
    assert client.get("/api/pc").json()["calls"]["how"] == "pause"
    assert client.get("/api/pc/call").json()["app"] is None
    assert client.put("/api/pc/calls", json={"on": True, "how": "louder"}).status_code == 422


@needs_node
def test_layouts():
    r = node("layout.js", """const g = (l, off) => m.grid({ ...m.PLAIN, ...l }, off);
      return { plain: g({}), stack: g({ np: "left" }), alone: g({ np: "left" }, true), page: g({ lib: "off", np: "off" }), top: g({ bar: "top" }),
        spots: [m.spot("lib", 10, 50, 1200, 800), m.spot("np", 1100, 50, 1200, 800), m.spot("np", 600, 50, 1200, 800), m.spot("bar", 600, 700, 1200, 800)] };""")
    assert r["plain"]["areas"] == '"top top top" "lib main np" "bar bar bar"'
    assert r["stack"]["areas"] == '"top top" "lib main" "np main" "bar bar"' and r["stack"]["rows"].count("minmax") == 2
    assert r["alone"]["areas"] == '"top top" "lib main" "bar bar"'
    assert r["page"] == {"columns": "minmax(0, 1fr)", "rows": "var(--top-h) minmax(0, 1fr) var(--bar-h)", "areas": '"top" "main" "bar"'}
    assert r["top"]["areas"] == '"top top top" "bar bar bar" "lib main np"'
    assert r["spots"] == ["left", "right", None, "bottom"]


@needs_node
def test_speakers_with_names():
    r = node("speakers.js", """return m.named([{ kind: "audiooutput", deviceId: "default", label: "Default - Headphones" }, { kind: "audiooutput", deviceId: "a", label: "Headphones (0d8c:0014)" },
      { kind: "audiooutput", deviceId: "", label: "" }, { kind: "audioinput", deviceId: "b", label: "Mic" }]);""")
    assert r == [{"id": "a", "name": "Headphones"}]
