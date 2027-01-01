"""0.18.0: visuals and old players in full screen, the record shelf, lyrics that float, the stream overlay, moving covers."""
import json
import re
import subprocess
from types import SimpleNamespace

import pytest

from pulsar import desktop, pc
from pulsar.desktop import Desk

from .test_looks import WEB, needs_node, node


def song(n, album="Night", album_id=None, artist="Ada"):
    return {"id": f"yt:shelf{n:06d}", "source": "youtube", "title": f"Song {n}", "artists": [artist], "album": album, "album_id": album_id, "duration": 100}


def test_the_shelf_has_every_album_you_have_songs_from(client):
    for t in (song(1), song(2), song(3, "Day", "MPREday"), song(4, None)):
        client.put("/api/likes", json=t)
    albums = {a["title"]: a for a in client.get("/api/shelf").json()["albums"]}
    assert albums["Night"]["count"] == 2 and albums["Day"]["id"] == "MPREday" and None not in albums
    got = client.get("/api/shelf/songs", params={"key": albums["Night"]["key"]}).json()["tracks"]
    assert {t["title"] for t in got} == {"Song 1", "Song 2"}
    assert client.get("/api/shelf/songs", params={"key": "nope"}).status_code == 404


class Event(list):
    def __iadd__(self, f):
        self.append(f)
        return self


class Webview:
    def __init__(self, *screens):
        self.screens, self.made = [SimpleNamespace(x=x, y=0, width=w, height=h) for x, w, h in screens], []

    def create_window(self, title, url, **how):
        w = SimpleNamespace(url=url, how=how, events=SimpleNamespace(closed=Event(), moved=Event()))
        w.destroy = lambda: [f() for f in w.events.closed]
        self.made.append(w)
        return w


def test_floating_lyrics_open_where_you_left_them(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop, "os", SimpleNamespace(name="posix"))  # on Windows frame.py places them: see test_frame.py
    w = Webview((0, 1920, 1080), (1920, 1280, 720))
    d = Desk(w, None, "http://here", SimpleNamespace(data_dir=tmp_path), None)
    d.press("words")
    first = w.made[0]
    assert first.url == "http://here/float.html?as=lyrics"
    assert first.how["transparent"] and first.how["on_top"] and first.how["frameless"]
    assert (first.how["x"], first.how["y"]) == (550, 820)
    for f in first.events.moved:
        f(2000, 40)
    d.float("lyrics")  # the same thing closes it
    assert not d.small and pc.load(tmp_path)["windows"] == {"lyrics": [2000, 40]}
    d.float("lyrics")
    assert (w.made[1].how["x"], w.made[1].how["y"]) == (2000, 40)
    d.float("lyrics")
    w.screens.pop()  # that screen is unplugged
    d.float("lyrics")
    assert w.made[2].how["x"] == 550
    d.float("lyrics")


def test_floating_lyrics_need_the_app_on_this_pc(client):
    assert client.post("/api/pc/float/lyrics").status_code == 409
    assert client.post("/api/pc/float/other").status_code == 422
    seen = []
    client.app.state.desktop = SimpleNamespace(float=seen.append)
    assert client.post("/api/pc/float/taskbar").json() == {"ok": True} and seen == ["taskbar"]


@needs_node
def test_visuals_follow_the_sound_or_the_beat():
    r = subprocess.run(["node", "--input-type=module", "-e", """
      const { bands, SCENES } = await import(process.argv[1]);
      const run = (bins, how) => { const o = new Float32Array(32); for (let i = 0; i < 40; i++) bands(bins, how, o); return [...o]; };
      const bass = new Uint8Array(128); bass.fill(230, 0, 4);
      console.log(JSON.stringify({ bass: run(bass), none: run(null, { playing: false }), on: run(null, { pos: 2, bpm: 120, loud: 1 }), off: run(null, { pos: 2.25, bpm: 120, loud: 1 }), names: Object.keys(SCENES) }));
    """, (WEB / "js/scenes.js").as_uri()], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    r = json.loads(r.stdout)
    assert min(r["bass"][:8]) > 0.7 and max(r["bass"][20:]) < 0.05
    assert max(r["none"]) == 0 and r["on"][0] > r["off"][0] + 0.3  # the kick lands on the beat
    assert r["names"] == ["stars", "tunnel", "liquid", "pulsar"]


@needs_node
def test_moving_covers_are_off_until_you_turn_them_on():
    r = node("""t.applyTheme(); const a = [dataset.drift ?? null]; t.setLook({ drift: true }); a.push(dataset.drift); t.setLook({ drift: false }); a.push(dataset.drift ?? "gone"); console.log(JSON.stringify(a));""")
    assert r[1:] == ["on", "gone"] and r[0] is None


def test_moving_covers_never_show_an_edge():
    """The part you see stays exactly where the cover is, whatever the zoom and the slide."""
    css = (WEB / "extras.css").read_text()
    found = re.findall(r"translate\((-?[\d.]+)%, (-?[\d.]+)%\) scale\(([\d.]+)\); clip-path: inset\(([\d.]+)% ([\d.]+)% ([\d.]+)% ([\d.]+)%", css)
    assert len(found) == 2
    for f in found:
        tx, ty, s, top, right, bottom, left = map(float, f)
        put = lambda p, t: (p - 50) * s + 50 + t
        assert [put(left, tx), put(100 - right, tx), put(top, ty), put(100 - bottom, ty)] == pytest.approx([0, 100, 0, 100], abs=0.01)
