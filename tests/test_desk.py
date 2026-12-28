"""This PC's extras: OpenRGB lights, music per game, "Hey Pulsar", safe for streaming, send to Pulsar, the Stream Deck."""
import asyncio
import io
import json
import struct
import subprocess
import wave
import zipfile
from pathlib import Path

import pytest

from pulsar import deck, gaming, hey, keys, send
from pulsar.models import Track
from tests.conftest import yt_track

WEB = Path(__file__).parents[1] / "pulsar" / "web"


# ---- OpenRGB ----
def _s(t):
    raw = t.encode() + b"\0"
    return struct.pack("<H", len(raw)) + raw


def _device(name, kind, leds, active=1):
    mode = lambda n: _s(n) + struct.pack("<iIIIIIIIII", 3, 0, 0, 100, 1, 2, 50, 0, 2, 0)[:36] + struct.pack("<H", 2) + struct.pack("<II", 255, 65280)
    body = struct.pack("<i", kind) + b"".join(map(_s, (name, "A thing", "1.0", "123", "usb"))) + struct.pack("<Hi", 2, active) + mode("Direct") + mode("Rainbow")
    body += struct.pack("<H", 1) + _s("Keys") + struct.pack("<iIII", 2, 0, leds, leds) + struct.pack("<H", 8 + 4 * leds) + struct.pack("<II", 1, leds) + bytes(4 * leds)
    body += struct.pack("<H", leds) + b"".join(_s(f"K{i}") + struct.pack("<I", i) for i in range(leds)) + struct.pack("<H", leds) + struct.pack(f"<{leds}I", *range(100, 100 + leds))
    return struct.pack("<I", len(body) + 4) + body


class FakeOpenRGB:
    def __init__(self, devices):
        self.devices, self.got = devices, []

    async def serve(self, r, w):
        try:
            while True:
                head = await r.readexactly(16)
                dev, what, size = struct.unpack("<III", head[4:])
                body = await r.readexactly(size)
                self.got.append((dev, what, body))
                if what in (keys.COUNT, keys.DATA):
                    out = struct.pack("<I", len(self.devices)) if what == keys.COUNT else self.devices[dev]
                    w.write(b"ORGB" + struct.pack("<III", 0, 100, 0) + b"ORGB" + struct.pack("<III", dev, what, len(out)) + out)  # "the list changed" may come first
        except (asyncio.IncompleteReadError, ConnectionError):
            w.close()


def test_openrgb_is_painted_and_put_back():
    async def go():
        fake = FakeOpenRGB([_device("Deck 87", 5, 6), _device("Nothing on it", 0, 0)])
        server = await asyncio.start_server(fake.serve, "127.0.0.1", 0)
        link = await keys.OpenRGB.open(port=server.sockets[0].getsockname()[1])
        found = await link.devices()
        assert [(d["name"], d["kind"], d["leds"], d["mode"]) for d in found] == [("Deck 87", "Keyboard", 6, 1)] and found[0]["colors"] == list(range(100, 106))
        link.by_hand(0)
        link.paint(0, [1, 2, 3, 4, 5, 6])
        link.put_back(found[0])
        await link.flush()
        await asyncio.sleep(0.1)
        link.close()
        server.close()
        return fake.got
    got = asyncio.run(go())
    assert got[0][1:] == (keys.NAME, b"Pulsar\0")
    what = [g[1] for g in got[-4:]]
    assert what == [keys.CUSTOM, keys.LEDS, keys.MODE, keys.LEDS]
    painted, mode, back = got[-3][2], got[-2][2], got[-1][2]
    assert struct.unpack("<IH6I", painted) == (30, 6, 1, 2, 3, 4, 5, 6) and struct.unpack("<IH6I", back)[2:] == tuple(range(100, 106))
    assert struct.unpack_from("<Ii", mode) == (len(mode), 1) and b"Rainbow\0" in mode


def test_the_wave_of_colors():
    pal = [(255, 0, 0), (0, 0, 255), (0, 255, 0)]
    a, b = keys.frame(pal, 20, 0, 1, 1), keys.frame(pal, 20, 0, 0, 1)
    assert len(a) == 20 and a[0] == 255 and b[0] == round(255 * 0.72)  # softer between beats, never off
    assert keys.frame(pal, 20, 5, 1, 1) != a and max(c & 255 for c in keys.frame(pal, 20, 0, 1, 0.2)) <= 51


def test_the_lights_say_when_openrgb_isnt_there(client, monkeypatch):
    async def none():
        raise keys.NoKeys("OpenRGB isn't answering")
    client.app.state.keys.connect = none
    assert client.get("/api/pc/keys").json()["on"] is False
    r = client.put("/api/pc/keys", json={"on": True})
    assert r.status_code == 400 and "isn't answering" in r.json()["detail"] and client.get("/api/pc/keys").json()["on"] is False


# ---- music per game ----
def test_a_game_brings_its_playlist_and_gives_yours_back(client):
    st = client.app.state
    st.player.connect("pc", "PC", True)
    mine = [yt_track(f"m{i}", f"Mine {i}") for i in range(3)]
    pid = st.db.create_playlist("Boss fights", tracks=[yt_track(f"b{i}", f"Boss {i}") for i in range(4)])
    pid = pid if isinstance(pid, str) else pid["id"]
    r = client.put("/api/pc/games", json={"games": [{"exe": "Game.EXE", "name": "The Game", "playlist": pid}, {"exe": "../bad", "playlist": "x"}]}).json()
    assert [g["exe"] for g in r["games"]] == ["game.exe"] and r["games"][0]["list"] == "Boss fights"

    async def go(*running):
        st.games.look(set(running))
    client.portal.call(lambda: _play(st, mine))
    client.portal.call(go, "other.exe")
    assert st.player.current.title == "Mine 1"
    client.portal.call(go, "game.exe")
    assert st.player.current.title.startswith("Boss") and st.games.on["exe"] == "game.exe"
    client.portal.call(go, "game.exe")
    client.portal.call(go)
    assert st.player.current.title == "Mine 1" and st.player.playing and st.games.on is None
    # you put on something else while playing: that stays
    client.portal.call(go, "game.exe")
    client.portal.call(lambda: _play(st, mine[2:], 0))
    client.portal.call(go)
    assert st.player.current.title == "Mine 2" and len(st.player.queue) == 1


async def _play(st, tracks, start=1):
    st.player.play(tracks, start)


# ---- "Hey Pulsar" ----
def test_the_wake_words():
    for said, ask in (("Hey Pulsar, skip this song.", "skip this song"), ("hey pulser play my gym playlist", "play my gym playlist"), ("Hey, Pulsar!", ""), ("Okay Pulsar. Pause", "pause".capitalize()),
                      ("I love Pulsar", None), ("Pulsar is a music player", None), ("hey, how are you", None), ("", None)):
        assert hey.after_wake(said) == ask, said


def _wav(secs=1.0, rate=16000):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(bytes(int(secs * rate) * 2))
    return out.getvalue()


def test_what_you_say_happens(client):
    st = client.app.state
    st.player.connect("pc", "PC", True)
    client.portal.call(lambda: _play(st, [yt_track("a", "One"), yt_track("b", "Two")], 0))
    says = []
    st.hey._listen = lambda wav: says.pop(0)
    ask = lambda text: (says.append(text), client.post("/api/hey/heard", content=_wav()).json())[1]
    assert ask("so anyway I told them no") == {"heard": False} and st.player.current.title == "One"
    assert ask("Hey Pulsar, skip")["ok"] and st.player.current.title == "Two"
    assert ask("Hey Pulsar")["waiting"] and ask("pause")["ok"] and not st.player.playing  # the next thing you say counts
    assert ask("pause") == {"heard": False}  # and only that one
    assert ask("Hey Pulsar, blorp the frobnicator into")["heard"]
    assert client.post("/api/hey/heard", content=b"nope").status_code == 400 and client.post("/api/hey/heard", content=_wav(1, 44100)).status_code == 400


def test_talking_is_told_from_noise():
    js = f"""import {{ finder, wav }} from "{(WEB / 'js/hey.js').as_uri()}";
const block = (v) => Float32Array.from({{ length: 1024 }}, () => (Math.random() * 2 - 1) * v), run = (f, v, n) => {{ const out = []; for (let i = 0; i < n; i++) {{ const g = f(block(v)); if (g) out.push(g.length / 16000); }} return out; }};
const f = finder(), a = run(f, .004, 80), b = [...run(f, .2, 20), ...run(f, .004, 20)], c = [...run(f, .3, 2), ...run(f, .004, 20)], w = new DataView(wav(new Float32Array(10)));
console.log(JSON.stringify([a, b, c, w.byteLength, w.getUint32(24, true)]));"""
    fake = "globalThis.location={href:'http://127.0.0.1/',hostname:'127.0.0.1',hash:''};globalThis.history={replaceState(){}};globalThis.sessionStorage={getItem(){return 'x'},setItem(){}};globalThis.localStorage={getItem(){return null},setItem(){}};globalThis.document={querySelector(){return null},querySelectorAll(){return []},addEventListener(){},documentElement:{style:{}}};globalThis.window=globalThis;globalThis.addEventListener=()=>{};globalThis.matchMedia=()=>({matches:false,addEventListener(){}});"
    r = subprocess.run(["node", "--input-type=module", "-e", fake + js.replace("import {", "const {", 1).replace("} from ", "} = await import(", 1).replace('hey.js";', 'hey.js");', 1)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    quiet, talk, cough, size, rate = json.loads(r.stdout)
    assert quiet == [] and len(talk) == 1 and 1.3 < talk[0] < 2.6 and cough == [] and (size, rate) == (64, 16000)


# ---- controllers ----
def test_the_stick_goes_where_you_point():
    js = f"""globalThis.document={{querySelector(){{}},querySelectorAll(){{return []}},addEventListener(){{}},documentElement:{{style:{{setProperty(){{}},removeProperty(){{}}}},dataset:{{}},classList:{{toggle(){{}}}},setAttribute(){{}},removeAttribute(){{}}}}}};globalThis.localStorage={{getItem(){{return null}},setItem(){{}}}};globalThis.window=globalThis;globalThis.addEventListener=()=>{{}};globalThis.matchMedia=()=>({{matches:false,addEventListener(){{}}}});globalThis.location={{href:'http://a/',hash:'',hostname:'a'}};globalThis.history={{replaceState(){{}}}};globalThis.sessionStorage={{getItem(){{return 'x'}},setItem(){{}}}};
const {{ nextIn }} = await import("{(WEB / 'js/gamepad.js').as_uri()}");
const at = (x, y, w = 100, h = 100) => ({{ x, y, w, h }}), grid = [at(0, 0), at(120, 0), at(240, 0), at(0, 120), at(120, 120), at(240, 120)];
console.log(JSON.stringify(["right", "left", "down", "up"].map((d) => nextIn(d, grid[1], grid.map((g, i) => (i === 1 ? at(9999, 9999) : g))))));"""
    r = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    right, left, down, up = json.loads(r.stdout)
    assert (right, left, down, up) == (2, 0, 4, -1)


# ---- safe for streaming ----
def test_only_safe_songs_play_while_streaming(client):
    st = client.app.state
    st.player.connect("pc", "PC", True)
    songs = [yt_track(f"s{i}", f"Song {i}") for i in range(4)]
    raw = [t.model_dump() for t in songs]
    client.portal.call(lambda: _play(st, songs, 0))
    client.post("/api/onair/mark", json={"tracks": raw[1:3]})
    assert client.put("/api/onair", json={"on": True}).json() == {"on": True, "count": 2}
    assert not st.player.playing or st.player.current.title in ("Song 1", "Song 2")
    assert client.post("/api/player/play", json={"tracks": raw, "start": 3}).status_code == 400 or st.player.current.title != "Song 3"
    client.post("/api/onair/mark", json={"tracks": [raw[3]], "once": True})
    client.post("/api/player/play", json={"tracks": [raw[3]], "start": 0})
    assert st.player.current.title == "Song 3" and client.get("/api/onair").json()["count"] == 2
    assert client.post("/api/onair/check", json={"tracks": raw}).json() == {"safe": 2, "of": 4}
    client.put("/api/onair", json={"on": False})
    client.post("/api/player/play", json={"tracks": raw, "start": 0})
    assert st.player.current.title == "Song 0"


# ---- send to Pulsar ----
@pytest.mark.parametrize("tab, name", [
    ("(3) Mara Vale - Night Drive (Official Video) - YouTube", "Mara Vale - Night Drive"), ("Night Drive - song and lyrics by Mara Vale | Spotify", "Night Drive Mara Vale"),
    ("Night Drive by Mara Vale on Apple Music", "Night Drive by Mara Vale"), ("Mara Vale – Night Drive Lyrics | Genius Lyrics", "Mara Vale – Night Drive")])
def test_a_tabs_title_becomes_a_search(tab, name):
    assert send.name_from(tab) == name


def test_send_a_page(client):
    st = client.app.state
    st.player.connect("pc", "PC", True)
    r = client.post("/api/send", json={"url": "https://www.youtube.com/watch?v=abcdefghijk"}).json()
    assert r["ok"] and "Pasted video" in r["text"] and st.player.queue[-1].title == "Pasted video"
    r = client.post("/api/send", json={"url": "https://example.com/x", "title": "Night Drive", "artist": "Mara Vale", "do": "play"}).json()
    assert r["ok"] and st.player.current.title == "Mara Vale Night Drive 0"
    r = client.post("/api/send", json={"title": "listen to this https://youtu.be/abcdefghijk", "do": "like"}).json()  # a phone's share sheet
    assert r["ok"] and "Liked Songs" in r["text"] and "yt:abcdefghijk" in st.db.liked_ids()
    assert client.post("/api/send", json={"title": "nothing"}).json() == {"ok": False, "text": "Couldn't find nothing"}
    assert client.post("/api/send", json={}).json()["ok"] is False


# ---- the files for the browser and the Stream Deck ----
def test_the_files_know_this_pulsar(client):
    st = client.app.state
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/addon.zip").content))
    m = json.loads(z.read("send-to-pulsar/manifest.json"))
    assert m["manifest_version"] == 3 and f"127.0.0.1:{st.settings.port}" in z.read("send-to-pulsar/config.js").decode()
    assert all(f"send-to-pulsar/{f}" in z.namelist() for f in (*m["icons"].values(), "background.js"))
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/pulsar.streamDeckPlugin").content))
    top = "com.pulsar.music.sdPlugin/"
    m = json.loads(z.read(top + "manifest.json"))
    pics = [m["Icon"], m["CategoryIcon"], *(a["Icon"] for a in m["Actions"]), *(a["States"][0]["Image"] for a in m["Actions"])]
    assert all(f"{top}{p}{x}.png" in z.namelist() for p in pics for x in ("", "@2x")) and deck.key(st.settings.data_dir) in z.read(top + "config.js").decode()


def test_the_stream_deck_needs_its_key(client):
    st = client.app.state
    st.player.connect("pc", "PC", True)
    client.portal.call(lambda: _play(st, [yt_track("a", "One"), yt_track("b", "Two")], 0))
    k = deck.key(st.settings.data_dir)
    assert client.get("/api/deck/state?key=wrong").status_code == 403 and client.post("/api/deck/do?act=next").status_code == 403
    r = client.get(f"/api/deck/state?key={k}")
    assert r.headers["access-control-allow-origin"] == "*" and r.json()["song"]["title"] == "One" and r.json()["song"]["liked"] is False
    do = lambda act, more="": client.post(f"/api/deck/do?key={k}&act={act}{more}").json()
    assert do("next")["ok"] and st.player.current.title == "Two"
    assert do("like")["ok"] and client.get(f"/api/deck/state?key={k}").json()["song"]["liked"]
    assert do("toggle")["ok"] and not st.player.playing
    assert do("list", "&id=liked")["ok"] and st.player.playing and do("list", "&id=gone")["ok"] is False
    v = st.player.volume
    assert do("quieter")["ok"] and st.player.volume < v and do("dance")["ok"] is False
    assert client.get(f"/api/deck/lists?key={k}").json()["lists"][0]["id"] == "liked"


def test_songs_that_arent_safe_are_dimmed_everywhere(client):
    t = yt_track("a", "One")
    client.app.state.db.like(t)
    client.put("/api/onair", json={"on": True})
    assert client.get("/api/likes").json()["tracks"][0]["blocked"] == "Not marked safe for streaming"
