"""Cards you scan, running mode, intervals, songs picked for the phone, the trackpad and sharing to Pulsar."""
import json
import re
import subprocess
import time
from pathlib import Path

import pytest

from pulsar import running
from pulsar.cards import code_path
from pulsar.models import Track
from tests.conftest import yt_track

WEB = Path(__file__).parents[1] / "pulsar" / "web"
FAKE = """const el=()=>({style:{setProperty(){},removeProperty(){}},dataset:{},classList:{toggle(){},add(){}},setAttribute(){},removeAttribute(){}});
Object.assign(globalThis,{window:globalThis,addEventListener(){},matchMedia:()=>({matches:false,addEventListener(){}}),location:{href:'http://a/',hash:'',hostname:'a',search:''},history:{replaceState(){}},
sessionStorage:{getItem:()=>'x',setItem(){}},localStorage:{getItem:()=>null,setItem(){}},getComputedStyle:()=>({getPropertyValue:()=>''}),document:{querySelector(){return null},querySelectorAll(){return []},addEventListener(){},createElement:el,documentElement:el(),head:{append(){}},body:{append(){}}}});
"""


def node(js):
    r = subprocess.run(["node", "--input-type=module", "-e", FAKE + js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# ---- cards ----
def test_the_code_on_a_card_can_be_read_back():
    q = code_path("http://192.168.1.20:8765/card.html?c=abc")
    dark = set()
    for x, y, n in re.findall(r"M(\d+) (\d+)h(\d+)v1h-\3z", q["d"]):
        dark |= {(int(x) + i, int(y)) for i in range(int(n))}
    n = q["size"]
    for cx, cy in ((0, 0), (n - 7, 0), (0, n - 7)):  # the three corner squares every camera looks for
        assert all(((cx + i, cy + j) in dark) == (i in (0, 6) or j in (0, 6) or (2 <= i <= 4 and 2 <= j <= 4)) for i in range(7) for j in range(7))


def test_a_card_plays_its_playlist_and_nothing_else(client, monkeypatch):
    st = client.app.state
    st.player.connect("pc", "PC", True)
    pid = st.db.create_playlist("Sunday", tracks=[yt_track(f"s{i}", f"Sun {i}") for i in range(3)])
    pid = pid if isinstance(pid, str) else pid["id"]
    c = client.post("/api/cards", json={"kind": "playlist", "id": pid, "title": "Sunday", "sub": "3 songs"}).json()
    assert client.post("/api/cards", json={"kind": "playlist", "id": pid, "title": "Sunday"}).json()["code"] == c["code"]  # one card each
    r = client.post(f"/api/guest/card/{c['code']}").json()
    assert r["playing"] and r["title"] == "Sunday" and st.player.current.title.startswith("Sun")
    assert client.post(f"/api/guest/card/{c['code']}").json()["playing"] is False and not st.player.playing
    assert client.post(f"/api/guest/card/{c['code']}").json()["playing"] and st.player.playing
    assert client.post("/api/guest/card/guess").status_code == 404
    undo = client.delete(f"/api/cards/{c['code']}").json()["undo"]
    assert client.get("/api/cards").json()["cards"] == [] and client.post(f"/api/guest/card/{c['code']}").status_code == 404
    client.post(f"/api/undo/{undo}")
    assert len(client.get("/api/cards").json()["cards"]) == 1


# ---- running ----
def test_beats_land_on_steps():
    assert running.match(170, 170) == 1 and running.match(85, 170) == 1 and running.match(82, 170) == pytest.approx(1.037, abs=.001)
    assert running.match(120, 170) is None and running.match(None, 170) is None
    songs = [yt_track(f"r{i}", f"R{i}", f"A{i}", 200) for i in range(60)]
    sounds = {t.id: {"bpm": 60 + i * 2, "energy": i / 60} for i, t in enumerate(songs)}
    got, speeds = running.pick(songs, sounds, 166, 1800, lambda t: t.duration)
    assert got and all(any(abs(sounds[t.id]["bpm"] * speeds[t.id] * k - 166) < 0.3 for k in (.5, 1, 2)) and abs(speeds[t.id] - 1) <= running.FAR for t in got)


def test_a_run_sets_each_songs_speed_and_gives_yours_back(client):
    st = client.app.state
    st.player.connect("pc", "PC", True)
    songs = [yt_track(f"r{i}", f"R{i}", f"A{i}", 200) for i in range(20)]
    for t in songs:
        st.db.like(t)
    assert client.post("/api/player/run", json={"steps": 165, "minutes": 30, "source": "liked"}).status_code == 400  # nothing is known about them yet
    st.ear.all = lambda: {t.id: {"bpm": 160 + i % 5, "energy": .5} for i, t in enumerate(songs)}
    r = client.post("/api/player/run", json={"steps": 165, "minutes": 30, "source": "liked"})
    assert r.status_code == 200, r.text
    bpm = lambda: st.ear.all()[st.player.current.id]["bpm"]
    assert st.player.speed_song == round(165 / bpm(), 2)
    client.post("/api/player/next")
    assert st.player.speed_song == round(165 / bpm(), 2)
    client.post("/api/player/play", json={"tracks": [yt_track("zz", "Other").model_dump()], "start": 0})
    assert st.player.speed_song == 1.0


def test_steps_are_counted_from_shaking():
    js = f"""const {{ cadence, at }} = await import("{(WEB / 'js/run.js').as_uri()}");
const walk = (spm) => Array.from({{ length: 600 }}, (_, i) => ({{ t: i * 16.7, v: 9.8 + 3 * Math.sin(i * 16.7 / 60000 * spm * 2 * Math.PI) + Math.random() }}));
const w = {{ ready: 10, work: 40, rest: 20, rounds: 2 }};
console.log(JSON.stringify([cadence(walk(165)), cadence(walk(120)), cadence(Array.from({{ length: 600 }}, (_, i) => ({{ t: i * 16.7, v: 9.8 + Math.random() }}))), [0, 10, 49.5, 50, 70, 109, 110, 500].map((s) => {{ const x = at(s, w); return `${{x.part}}${{x.round}}`; }})]));"""
    a, b, still, parts = node(js)
    assert abs(a - 165) <= 2 and abs(b - 120) <= 2 and still == 0
    assert parts == ["ready1", "work1", "work1", "rest1", "work2", "work2", "done2", "done2"]


# ---- for the phone ----
def test_what_you_play_now_is_picked_for_the_phone(client):
    from pulsar.routes.out import pick_for_phone
    st, now = client.app.state, time.time()
    songs = [yt_track(f"p{i}", f"P{i}", f"A{i}", 200) for i in range(30)]
    for t in songs:
        st.db.like(t)
    with st.db.conn() as c:
        c.execute("UPDATE likes SET liked_at = ?", (now - 400 * 86400,))
    for i in range(6):
        for k in range(8):
            st.db.add_history(songs[i], at=now - 86400 * (1 + k / 4))
    got = pick_for_phone(st, 10 * 200 * 17_000)
    assert len(got) == 10 and {t.id for t in got[:6]} == {t.id for t in songs[:6]}
    assert len(client.get("/api/pocket/picks?mb=50").json()["tracks"]) == 14


# ---- the trackpad ----
def test_the_phone_steers_one_screen(client):
    p = client.app.state.player
    tv, phone = p.connect("tv", "TV", True), p.connect("ph", "iPhone", False)
    r = client.get("/api/pad", headers={"X-Pulsar-Client": "ph"}).json()
    assert [s["name"] for s in r["screens"]] == ["TV"]
    before = p.clients["ph"].queue.qsize()
    assert client.post("/api/pad", json={"to": "tv", "do": "left"}).json() == {"ok": True}
    sent = []
    while p.clients["tv"].queue.qsize():
        sent.append(p.clients["tv"].queue.get_nowait())
    assert sent[-1]["type"] == "pad" and sent[-1]["do"] == "left" and p.clients["ph"].queue.qsize() == before
    assert client.post("/api/pad", json={"to": "gone", "do": "ok"}).status_code == 404 and client.post("/api/pad", json={"to": "tv", "do": "format"}).status_code == 422


# ---- sharing ----
def test_whatever_an_app_shares_is_understood():
    js = f"""const {{ shared }} = await import("{(WEB / 'js/sharein.js').as_uri()}");
const q = (o) => shared('?' + new URLSearchParams(o));
console.log(JSON.stringify([q({{ text: 'https://youtu.be/abcdefghijk?si=x' }}), q({{ title: 'Night Drive', text: 'Listen to Night Drive by Mara Vale https://open.spotify.com/track/123' }}), q({{ text: 'mara vale night drive' }}), shared('?token=abc&v=31')]));"""
    a, b, c, d = node(js)
    assert a == {"url": "https://youtu.be/abcdefghijk?si=x", "title": ""} and b["url"].endswith("/track/123") and b["title"] == "Night Drive"
    assert c == {"url": "", "title": "mara vale night drive"} and d is None
    m = json.loads((WEB / "manifest.webmanifest").read_text())
    assert m["share_target"]["params"] == {"title": "title", "text": "text", "url": "url"}
