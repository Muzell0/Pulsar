"""TVs and speakers (against stand-ins that speak the real protocols), and lights that follow the music."""
import asyncio
import io
import json
import struct
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from pulsar import lights, nearby, pc, speakers
from pulsar.app import create_app
from pulsar.config import Settings
from pulsar.models import Track

from .conftest import FakeSoundCloud, FakeYouTube


def song(i, **more):
    return Track(id=f"yt:{i}", source="youtube", title=f"Song {i}", artists=["Mara"], duration=200, **more)


@pytest.fixture
def world(tmp_path):
    music = tmp_path / "music"
    music.mkdir()
    app = create_app(Settings(host="0.0.0.0", token="secret-token", music_dirs=[music], data_dir=tmp_path / "data", path=tmp_path / "p.toml"), youtube=FakeYouTube(), soundcloud=FakeSoundCloud(), scan_on_start=False)
    (tmp_path / "a.webm").write_bytes(b"x" * 1000)

    async def ensure(t, **_):
        return str(tmp_path / "a.webm")
    app.state.downloads.ensure = ensure
    with TestClient(app, client=("192.168.1.9", 5000), headers={"X-Pulsar-Token": "secret-token"}) as c:
        yield c, app


# ---------- finding ----------
def test_reading_an_mdns_answer():
    def name(n):
        return b"".join(bytes([len(p)]) + p.encode() for p in n.split(".")) + b"\0"
    svc, inst, host = "_googlecast._tcp.local", "Cast-1._googlecast._tcp.local", "abc.local"
    txt = b"".join(bytes([len(x)]) + x for x in (b"id=77", "fn=Zoë's TV".encode(), b"md=Chromecast"))
    rec = lambda n, kind, data: n + struct.pack(">HHIH", kind, 1, 120, len(data)) + data
    first = struct.pack(">6H", 0, 0x8400, 0, 1, 0, 3)
    pointer = b"\xc0\x0c"  # the first name in the packet, written short
    packet = first + rec(name(svc), 12, name(inst)) + rec(name(inst), 16, txt) + rec(name(inst), 33, struct.pack(">3H", 0, 0, 8009) + name(host)) + rec(name(host), 1, bytes([192, 168, 1, 40]))
    assert nearby.answers(packet) == [{"name": inst, "port": 8009, "txt": {"id": "77", "fn": "Zoë's TV", "md": "Chromecast"}, "ip": "192.168.1.40"}]
    assert nearby.answers(first + pointer * 40) == [] and nearby.answers(b"junk") == []
    assert nearby.question(svc).endswith(b"\x05local\x00\x00\x0c\x80\x01")


def test_only_things_at_home():
    assert [nearby.at_home(x) for x in ("192.168.1.4", "10.0.0.2", "127.0.0.1", "8.8.8.8", "169.254.169.254", "224.0.0.1", "nope")] == [True, True, False, False, False, False, False]


DESC = """<root xmlns="urn:schemas-upnp-org:device-1-0"><device><friendlyName>x</friendlyName><manufacturer>Sonos, Inc.</manufacturer><modelName>One</modelName><roomName>Kitchen</roomName><UDN>uuid:RINCON_A</UDN>
<serviceList><service><serviceType>urn:schemas-upnp-org:service:ZoneGroupTopology:1</serviceType><controlURL>/Zone</controlURL></service></serviceList>
<deviceList><device><serviceList><service><serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType><controlURL>/AV</controlURL></service>
<service><serviceType>urn:schemas-upnp-org:service:RenderingControl:1</serviceType><controlURL>http://evil.example/RC</controlURL></service></serviceList></device></deviceList></device></root>"""


def test_a_speakers_own_description():
    s = speakers.described(DESC, "http://192.168.1.5:1400/d.xml")
    assert (s.id, s.name, s.kind, s.port) == ("upnp:RINCON_A", "Kitchen", "sonos", 1400)
    assert "urn:schemas-upnp-org:service:RenderingControl" not in s.urls  # controls somewhere else don't count
    assert speakers.described("<nope", "http://192.168.1.5/") is None and speakers.described("<a/>", "http://192.168.1.5/") is None


def test_sonos_groups():
    xml = '<ZoneGroupState><ZoneGroups><ZoneGroup Coordinator="A"><ZoneGroupMember UUID="A" ZoneName="Kitchen"/><ZoneGroupMember UUID="B" ZoneName="Bath"/><ZoneGroupMember UUID="C" ZoneName="Sub" Invisible="1"/></ZoneGroup></ZoneGroups></ZoneGroupState>'
    assert speakers.zones(xml) == {"A": "Kitchen + 1"}


# ---------- a Chromecast ----------
class FakeCast:
    def __init__(self):
        self.loads, self.did, self.media, self.level = [], [], {}, 0.3

    async def __call__(self, r, w):
        def say(m, d):
            w.write(speakers.pack(m["to"], m["from"], m["space"], json.dumps(d)))
        self.say_volume = lambda v: say({"to": "receiver-0", "from": "pulsar", "space": speakers.Cast.MAIN}, self.receiver(v))
        try:
            while True:
                m = speakers.unpack(await r.readexactly(struct.unpack(">I", await r.readexactly(4))[0]))
                d = json.loads(m["text"])
                n, kind = d.get("requestId"), d["type"]
                if kind in ("LAUNCH", "GET_STATUS") and m["to"] == "receiver-0":
                    say(m, {**self.receiver(self.level), "requestId": n})
                elif kind == "SET_VOLUME":
                    self.level = d["volume"]["level"]
                    say(m, {**self.receiver(self.level), "requestId": n})
                elif m["space"] == speakers.Cast.MEDIA:
                    if kind == "LOAD":
                        self.loads.append(d)
                        if "bad" in d["media"]["metadata"]["title"]:
                            say(m, {"type": "LOAD_FAILED", "requestId": n})
                            continue
                        self.media = {"mediaSessionId": len(self.loads), "playerState": "PLAYING", "currentTime": d["currentTime"]}
                    else:
                        if kind != "GET_STATUS":
                            self.did.append((kind, d.get("currentTime")))
                        self.media.update({"PLAY": {"playerState": "PLAYING"}, "PAUSE": {"playerState": "PAUSED"}, "SEEK": {"currentTime": d.get("currentTime")}}.get(kind, {}))
                    say(m, {"type": "MEDIA_STATUS", "requestId": n, "status": [self.media]})
        except (asyncio.IncompleteReadError, ConnectionError):
            pass

    def receiver(self, level):
        return {"type": "RECEIVER_STATUS", "status": {"volume": {"level": level}, "applications": [{"appId": speakers.Cast.APP, "transportId": "web-1", "sessionId": "s1"}]}}


async def until(check, seconds=4):
    end = time.time() + seconds
    while not check():
        assert time.time() < end, "it never happened"
        await asyncio.sleep(0.02)


def test_playing_on_a_chromecast(world):
    c, app = world
    p, sp, tv = app.state.player, app.state.speakers, FakeCast()

    async def go():
        server = await asyncio.start_server(tv, "127.0.0.1", 0)
        sp.make = lambda s: speakers.Cast(s, secure=False)
        sp.tick = 0.03
        sp.found["cast:1"] = speakers.Speaker("cast:1", "TV", "cast", "127.0.0.1", server.sockets[0].getsockname()[1])
        pc_ = p.connect("pc", "PC")
        p.set_volume(0.9)
        p.play([song(1, cover="https://img.example/1.jpg"), song(2), song("bad"), song(3)], 0, "pc")
        p.seek(50)
        assert sp.status()["speakers"][0]["name"] == "TV"
        assert (await sp.play_on("cast:1"))["on"] == "cast:1"
        await until(lambda: tv.loads)
        m = tv.loads[0]["media"]
        assert p.snapshot()["output"] == {"id": "cast:1", "name": "TV"} and p.playing
        assert 49 < tv.loads[0]["currentTime"] < 52 and m["metadata"]["images"] == [{"url": "https://img.example/1.jpg"}] and m["contentType"] == "audio/webm"
        assert "secret-token" not in json.dumps(tv.loads) and p.volume == 0.3  # the TV's own volume, not the PC's
        p.set_volume(0.5)
        await until(lambda: tv.level == 0.5)
        tv.say_volume(0.2)  # turned down with the TV's own remote
        tv.level = 0.2
        await until(lambda: abs(p.volume - 0.2) < 0.001)
        p.seek(120)
        await until(lambda: ("SEEK", 120) in tv.did)
        p.pause()
        await until(lambda: ("PAUSE", None) in tv.did)
        p.resume()
        await until(lambda: ("PLAY", None) in tv.did)
        await asyncio.sleep(0.1)
        tv.media.update(playerState="IDLE", idleReason="FINISHED")
        await until(lambda: len(tv.loads) > 1)  # GET_STATUS tells it the song ended
        assert tv.loads[1]["media"]["metadata"]["title"] == "Song 2" and p.index == 1
        p.next()  # the one it can't play is skipped
        await until(lambda: len(tv.loads) == 4)
        assert tv.loads[3]["media"]["metadata"]["title"] == "Song 3"
        p.set_output("pc")
        await until(lambda: sp.on is None and "cast:1" not in p.clients)
        assert p.playing and p.output == "pc" and p.volume == 0.9 and pc_
        server.close()
        return m["contentId"]
    url = httpx.URL(c.portal.call(go))
    # The song's address works without the token, and nothing else does.
    assert c.get(url.path, headers={"X-Pulsar-Token": ""}).content == b"x" * 1000
    assert c.get(url.path, headers={"X-Pulsar-Token": "", "Range": "bytes=10-19"}).status_code == 206
    assert c.get("/api/speaker/nope/song.mp3", headers={"X-Pulsar-Token": ""}).status_code == 404
    assert c.get("/api/speakers", headers={"X-Pulsar-Token": ""}).status_code == 401


def test_play_right_after_pause_reaches_the_speaker(world):
    """The play came while the speaker was still pausing, and was lost: it stayed silent."""
    c, app = world
    p, sp, did = app.state.player, app.state.speakers, []

    class Box:
        async def open(self): pass
        async def status(self): return speakers.State(True, 1.0, 0.3)
        async def load(self, *a): did.append("load")
        async def play(self): did.append("play")

        async def pause(self):
            did.append("pause")
            p.resume()  # you changed your mind meanwhile
            await asyncio.sleep(0.01)

        async def volume(self, v): pass
        async def seek(self, at): pass
        async def close(self): pass

    async def go():
        sp.make, sp.tick = lambda s: Box(), 0.02
        sp.found["cast:1"] = speakers.Speaker("cast:1", "TV", "cast", "127.0.0.1", 1)
        pc_ = p.connect("pc", "PC")
        p.play([song(1)], 0, "pc")
        await sp.play_on("cast:1")
        await until(lambda: "load" in did)
        p.pause()
        await until(lambda: did[-1] == "play")
        assert did == ["load", "pause", "play"] and p.playing and pc_
        p.set_output("pc")
        await until(lambda: sp.on is None)
    c.portal.call(go)


def test_a_speaker_is_asked_once_a_tick_and_an_old_answer_changes_nothing(world):
    """Its own answer used to wake Pulsar up to ask again, nonstop. And an answer from before you pressed play undid the play."""
    c, app = world
    p, sp, did = app.state.player, app.state.speakers, []

    class Box:
        on, press, asked = False, False, 0
        async def open(self): pass
        async def load(self, *a): self.on = True
        async def play(self): self.on = True; did.append("play")
        async def pause(self): self.on = False; did.append("pause")
        async def volume(self, v): pass
        async def seek(self, at): pass
        async def close(self): pass

        async def status(self):
            self.asked += 1
            was = self.on
            if self.press:
                self.press = False
                p.resume()
            await asyncio.sleep(0.001)
            return speakers.State(was, 1.0, 0.3)

    async def go():
        box = Box()
        sp.make, sp.tick = lambda s: box, 0.1
        sp.found["cast:1"] = speakers.Speaker("cast:1", "TV", "cast", "127.0.0.1", 1)
        pc_ = p.connect("pc", "PC")
        p.play([song(1)], 0, "pc")
        await sp.play_on("cast:1")
        await until(lambda: box.asked)
        box.asked = 0
        await asyncio.sleep(1)
        assert 3 <= box.asked <= 12 and pc_
        p.pause()
        await until(lambda: did == ["pause"])
        box.press = True
        await until(lambda: did == ["pause", "play"])
        assert p.playing
        p.set_output("pc")
        await until(lambda: sp.on is None)
    c.portal.call(go)


def test_a_speaker_that_goes_away(world):
    c, app = world
    p, sp = app.state.player, app.state.speakers

    class Box:
        async def open(self): pass
        async def load(self, *a): self.loaded = True
        async def close(self): pass
        async def status(self):
            if getattr(self, "loaded", False):
                raise speakers.SpeakerError("TV hung up")
            return speakers.State(volume=0.4)

    async def go():
        sp.make, sp.tick = (lambda s: Box()), 0.02
        sp.found["x"] = speakers.Speaker("x", "TV", "cast", "127.0.0.1", 1)
        pc_ = p.connect("pc", "PC")
        p.play([song(1)], 0, "pc")
        await sp.play_on("x")
        await until(lambda: sp.on is None)
        assert not p.playing and "x" not in p.clients
        while not pc_.queue.empty():
            m = pc_.queue.get_nowait()
        assert m == {"type": "speaker", "text": "TV hung up"}
        app.state.settings.host = "127.0.0.1"
        with pytest.raises(speakers.SpeakerError, match="other devices"):
            await sp.play_on("x")
    c.portal.call(go)


# ---------- Sonos and UPnP ----------
def test_telling_a_sonos_what_to_do():
    did, state = [], {"now": "STOPPED", "at": "0:00:00"}

    def answer(req):
        action = req.headers["soapaction"].strip('"').split("#")[1]
        did.append((action, req.content.decode()))
        if action == "Play":
            state["now"] = "PLAYING"
        body = {"GetTransportInfo": f"<CurrentTransportState>{state['now']}</CurrentTransportState>", "GetPositionInfo": f"<RelTime>{state['at']}</RelTime>", "GetVolume": "<CurrentVolume>25</CurrentVolume>"}.get(action, "")
        return httpx.Response(200, text=f'<s:Envelope xmlns:s="x"><s:Body><u:{action}Response xmlns:u="y">{body}</u:{action}Response></s:Body></s:Envelope>')

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
            av, rc = "urn:schemas-upnp-org:service:AVTransport", "urn:schemas-upnp-org:service:RenderingControl"
            box = speakers.Upnp(speakers.Speaker("u", "Kitchen", "sonos", "192.168.1.5", 1400, urls={av: "http://192.168.1.5:1400/AV", rc: "http://192.168.1.5:1400/RC"}), http)
            await box.open()
            assert not (await box.status()).ended  # stopped before it ever played isn't the end of a song
            t = song(1, album="A & B")
            await box.load("http://192.168.1.2:8765/api/speaker/k/song.mp3", "audio/mpeg", t, None, 0, True)
            state["at"] = "0:03:15"
            st = await box.status()
            assert (st.playing, st.at, st.volume, st.ended) == (True, 195, 0.25, False)
            state["now"] = "STOPPED"
            assert (await box.status()).ended
            await box.seek(3725)
    asyncio.run(go())
    set_ = next(b for a, b in did if a == "SetAVTransportURI")
    assert "&lt;upnp:album&gt;A &amp;amp; B&lt;/upnp:album&gt;" in set_
    assert "<Target>1:02:05</Target>" in did[-1][1] and speakers.unclock("1:02:05") == 3725 and speakers.unclock("NOT_IMPLEMENTED") == 0


# ---------- lights ----------
class Bridge:
    def __init__(self):
        self.pressed, self.put, self.strip = False, [], []

    def __call__(self, req):
        path, body = req.url.path, json.loads(req.content) if req.content else None
        if req.url.host == "192.168.1.60":
            if path == "/json/info":
                return httpx.Response(200, json={"brand": "WLED", "name": "Desk"})
            if req.method == "POST":
                self.strip.append(body)
            return httpx.Response(200, json={"on": False, "bri": 90, "seg": [{"id": 0, "col": [[1, 2, 3]], "fx": 7, "len": 30}]})
        if path == "/json/info":
            return httpx.Response(404, text="no")
        if path == "/api":
            return httpx.Response(200, json=[{"success": {"username": "key"}} if self.pressed else {"error": {"type": 101}}])
        if path == "/api/key/groups":
            return httpx.Response(200, json={"1": {"name": "Bedroom", "type": "Room", "lights": ["1", "2"]}, "2": {"name": "Hall", "type": "Room", "lights": ["2"]}})
        if path == "/api/key/lights":
            return httpx.Response(200, json={"1": {"state": {"xy": [0, 0]}}, "2": {"state": {"bri": 1}}})
        if req.method == "PUT":
            self.put.append((path, body))
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"state": {"on": True, "bri": 200, "colormode": "ct", "ct": 300, "xy": [0.4, 0.4]}})


def test_lights(world):
    c, app = world
    li, b, p = app.state.lights, Bridge(), app.state.player
    li._client = httpx.AsyncClient(transport=httpx.MockTransport(b))
    assert c.post("/api/lights/add", json={"ip": "8.8.8.8"}).status_code == 409
    r = c.post("/api/lights/add", json={"ip": "192.168.1.50"})
    assert r.status_code == 409 and "round button" in r.json()["detail"]
    b.pressed = True
    s = c.post("/api/lights/add", json={"ip": "192.168.1.50"}).json()
    assert [(r["name"], r["on"]) for r in s["rooms"]] == [("Bedroom", True)] and "key" not in json.dumps(s)  # Hall has no colour lights
    assert c.post("/api/lights/add", json={"ip": "192.168.1.60"}).json()["strips"] == [{"ip": "192.168.1.60", "name": "Desk"}]
    c.put("/api/lights", json={"on": True, "style": "calm", "bright": 0.5})
    li._palette = ("yt:1", [(255, 0, 0), (0, 0, 255)])

    async def go():
        p.connect("pc", "PC")
        p.play([song(1)], 0, "pc")
        task = asyncio.create_task(li.background())
        await until(lambda: b.put and b.strip)
        assert b.put[0][0] == "/api/key/lights/1/state" and b.put[0][1]["bri"] == 127 and b.strip[0]["seg"][0]["col"][0] == [255, 0, 0]
        li.set({"on": False})
        await until(lambda: not li._before and len(b.put) == 2 and len(b.strip) == 2)
        assert b.put[1][1] == {"on": True, "bri": 200, "ct": 300}  # just as it was
        assert b.strip[1] == {"on": False, "bri": 90, "seg": [{"id": 0, "col": [[1, 2, 3]], "fx": 7}]}
        task.cancel()
    c.portal.call(go)
    assert c.post("/api/lights/forget", json={"ip": "192.168.1.50"}).json()["bridges"] == []


def test_colours_and_the_beat(world, monkeypatch):
    Image = pytest.importorskip("PIL.Image")
    im = Image.new("RGB", (100, 100), (200, 20, 20))
    im.paste((20, 40, 200), (0, 0, 100, 40))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    got = lights.colours(buf.getvalue(), "x")
    assert len(got) == 2 and got[0][0] == 255 and got[1][2] == 255
    assert lights.colours(b"not a picture", "x") == lights.made_up("x") and len(lights.made_up("x")) == 3
    assert lights.xy((255, 0, 0))[0] > 0.6 and lights.xy((0, 0, 0)) == [0.3127, 0.329]
    _, app = world
    li = app.state.lights
    monkeypatch.setattr(lights.sound, "row", lambda db, i: {"bpm": 180, "steady": 0.9, "beat_in": 0.1})
    app.state.player.position, app.state.player.playing = 10.1 - lights.EARLY, False
    wait, beat = li._next_beat(song(1))
    assert beat and 0 < wait <= 2 / 3 + 0.001  # every second beat: never faster than twice a second
    monkeypatch.setattr(lights.sound, "row", lambda db, i: None)
    assert li._next_beat(song(1)) == (lights.CALM / 2, False)


def test_settings_are_for_this_pc(world):
    _, app = world
    pc.save(app.state.settings.data_dir, {"lights": {"style": "strobe", "bright": 9}})
    s = app.state.lights.status()
    assert (s["on"], s["style"], s["bright"]) == (False, "calm", 1.0)


def test_the_tv_page(world):
    c, _ = world
    r = c.get("/tv", headers={"X-Pulsar-Token": ""})
    assert r.status_code == 200 and "js/tv.js" in r.text  # it asks for the code itself
    js = open("pulsar/web/js/tv.js", encoding="utf-8").read()
    assert not any(x in js for x in ("?.", "??", "=>", "import "))  # TV browsers are old
