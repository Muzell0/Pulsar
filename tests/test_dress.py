"""0.18.0: designs that change by themselves, live previews, seasons, the app icon, and the lyrics window."""
from types import SimpleNamespace

import pytest

from pulsar.desktop import Desk

from .test_looks import WEB, needs_node, node


@needs_node
def test_a_design_by_the_clock_and_for_a_playlist():
    r = node("""
      const at = (h, m = 0) => new Date(2026, 0, 5, h, m), rules = { times: [{ from: "20:00", theme: "tidal" }, { from: "07:30", theme: "applemusic" }], playlists: { gym: "deezer" } };
      const by = [7, 8, 19, 20, 2].map((h) => t.autoTheme(at(h, h === 7 ? 29 : 0), rules));
      t.setLook({ theme: "pandora" });
      t.setAuto({ times: [], playlists: { gym: "deezer" } });
      const seen = [dataset.theme];
      t.playingFrom("gym"); seen.push(dataset.theme);
      t.setLook({ theme: "tidal" }); seen.push(dataset.theme);       // you picked one while it was on
      t.playingFrom(null); seen.push(dataset.theme);
      t.playingFrom("gym"); seen.push(dataset.theme);
      console.log(JSON.stringify({ by, seen, picked: t.look().theme }));
    """)
    assert r["by"] == ["tidal", "applemusic", "applemusic", "tidal", "tidal"]
    assert r["seen"] == ["pandora", "deezer", "tidal", "tidal", "deezer"]
    assert r["picked"] == "tidal"  # what you picked is never overwritten


@needs_node
def test_a_preview_shows_a_design_and_changes_nothing():
    import json
    import subprocess

    from .test_looks import PAGE
    r = subprocess.run(["node", "--input-type=module", "-e", 'globalThis.location = { search: "?preview=tidal" };' + PAGE + """
      t.setLook({ theme: "deezer" });
      console.log(JSON.stringify({ theme: t.look().theme, dataset, saved }));""", (WEB / "js/theme.js").as_uri()], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    r = json.loads(r.stdout)
    assert r["theme"] == r["dataset"]["theme"] == "tidal" and r["saved"] == {}


def test_the_home_screen_icon_can_match_a_design(client):
    plain = client.get("/manifest.webmanifest").json()["icons"]
    mine = client.get("/manifest.webmanifest?icon=tidal").json()["icons"]
    assert mine != plain and all(client.get("/" + i["src"]).status_code == 200 for i in mine)
    for bad in ("nothere", "../../x", "TIDAL"):
        assert client.get("/manifest.webmanifest", params={"icon": bad}).json()["icons"] == plain
    for d in (d for d in (WEB / "icons").iterdir() if d.is_dir()):
        assert {p.name for p in d.iterdir()} == {"192.png", "512.png", "pulsar.ico"}


class Webview:
    def __init__(self, screens):
        self.screens, self.made = screens, []

    def create_window(self, title, url, **how):
        class Closed:
            def __iadd__(self, f):
                return self
        self.made.append((url, how))
        return SimpleNamespace(events=SimpleNamespace(closed=Closed()), destroy=lambda: self.made.append("closed"))


@pytest.mark.parametrize("screens", [["one"], ["one", "two"]])
def test_the_lyrics_window_takes_the_second_screen(screens, tmp_path):
    w = Webview(screens)
    d = Desk(w, None, "http://here", SimpleNamespace(data_dir=tmp_path), None)
    d.wall()
    url, how = w.made[0]
    assert url == "http://here/wall.html" and not how["on_top"] and not how["frameless"]
    assert (how.get("screen"), how.get("fullscreen")) == (("two", True) if len(screens) > 1 else (None, None))
    d.wall()
    assert w.made[-1] == "closed"
    d.toggle("mini", "Mini", "mini.html", width=10)
    assert w.made[-1][1]["on_top"] and w.made[-1][1]["frameless"]


def test_the_second_screen_is_the_one_that_isnt_your_main_one(tmp_path):
    left, main = SimpleNamespace(x=-1920, y=0), SimpleNamespace(x=0, y=0)
    for order in ([left, main], [main, left]):  # Windows lists them in any order
        w = Webview(order)
        Desk(w, None, "http://here", SimpleNamespace(data_dir=tmp_path), None).wall()
        assert w.made[0][1]["screen"] is left


def test_the_window_icon_and_lyrics_need_the_app_on_this_pc(client):
    assert client.post("/api/pc/icon", json={"name": "deezer"}).status_code == 200
    assert client.post("/api/pc/icon", json={"name": "../x"}).status_code == 422
    assert client.post("/api/pc/wall").status_code == 409
