"""Fitting in with the PC (games, a locked PC, headphones, copied links, the wallpaper), the countdown,
the wake-up light, data saver, opening files from a folder, saved lines and an artist's favorite words."""
import asyncio
import datetime as dt
import io
import time
from types import SimpleNamespace

import pytest

from pulsar import jumplist, lore, watch
from pulsar.countdown import Countdown
from pulsar.lights import Lights
from pulsar.player import Player
from tests.conftest import yt_track
from tests.test_out import WEB, node


class PC:
    works = True

    def __init__(self):
        self.is_game = self.is_locked = self.front = False
        self.outs, self.clip, self.wall, self.hung = ["Speakers (Realtek)"], (1, ""), r"C:\me\beach.jpg", []

    game = lambda self: self.is_game  # noqa: E731
    locked = lambda self: self.is_locked  # noqa: E731
    in_front = lambda self: self.front  # noqa: E731
    outputs = lambda self: self.outs  # noqa: E731
    paper = lambda self: self.wall  # noqa: E731
    screen = lambda self: (640, 360)  # noqa: E731

    def copied(self, since):
        n, text = self.clip
        return n, "" if since is None or since == n else text

    def hang(self, path):
        self.hung.append(path)


@pytest.fixture
def w(tmp_path):
    p = Player()
    p.said = []
    p._broadcast = p.said.append
    x = watch.Watch(SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path, port=1), player=p, http=None), PC())
    return x


async def _playing(p):
    p.connect("pc", "This PC", local=True)
    p.play([yt_track("a", "A")], requester="pc")
    p.said.clear()


def test_a_game_turns_the_effects_off(w):
    async def go():
        w.ask.is_game = True
        await w.look()
        assert not w.gaming
        await w.look()
        w.ask.is_game = False
        await w.look()
    asyncio.run(go())
    assert w.app.player.said == [{"type": "gaming", "on": True}, {"type": "gaming", "on": False}]


def test_a_borderless_game_counts_but_the_desktop_doesnt():
    screen = (0, 0, 2560, 1440)
    assert watch.covers((0, 0, 2560, 1440), screen, "TankWindowClass")
    assert watch.covers((-1, -1, 2561, 1441), screen)
    assert not watch.covers((0, 0, 2560, 1400), screen), "the taskbar still shows"
    assert not watch.covers(screen, screen, "WorkerW"), "that's the desktop"
    assert not watch.covers((-8, -8, 2568, 1448), screen, "Chrome_WidgetWin_1", maximized=True), "just a big window"
    assert watch.covers((2560, 0, 4480, 1080), (2560, 0, 4480, 1080)), "on the second screen"


def test_locking_the_pc_pauses_and_coming_back_offers(w):
    async def go():
        p = w.app.player
        await _playing(p)
        w.ask.is_locked = True
        await w.look()
        assert p.playing  # off until you turn it on
        await w.set({"away": True})
        await w.look()
        assert not p.playing
        w.ask.is_locked = False
        await w.look()
        assert p.said[-1] == {"type": "back", "title": "A"}
        n = len(p.said)
        await w.look()
        assert len(p.said) == n
    asyncio.run(go())


def test_pulling_the_headphones_out(w):
    async def go():
        p = w.app.player
        await _playing(p)
        await w.set({"away": True})
        w.ask.outs = ["Headphones (WH-1000XM5)", "Speakers (Realtek)"]
        await w.look()
        w.ask.outs = ["Speakers (Realtek)"]
        await w.look()
        assert not p.playing
        w.ask.outs = ["Headphones (WH-1000XM5)", "Speakers (Realtek)"]
        await w.look()
        assert p.said[-1]["type"] == "back"
    asyncio.run(go())


def test_offers_reach_you_while_you_look_at_something_else(w):
    """Six seconds of a toast in a hidden window is no offer."""
    said, w.app.desktop = [], SimpleNamespace(offer=lambda *a: said.append(a))

    async def go():
        await _playing(w.app.player)
        await w.set({"away": True, "copied": True})
        w.ask.is_locked = True
        await w.look()
        w.ask.is_locked = False
        w.ask.clip = (2, "https://youtu.be/dQw4w9WgXcQ")
        await w.look()
        w.ask.front, w.ask.clip = True, (3, "https://youtu.be/dQw4w9WgXcQ")
        await w.look()  # the page says it
    asyncio.run(go())
    assert [(a[0], a[2]) for a in said] == [("Welcome back", "resume"), ("You copied a song link", "show")] and "keep playing A" in said[0][1]
    assert [m["type"] for m in w.app.player.said].count("copied") == 2


def test_a_click_on_the_notification_does_it(monkeypatch):
    from pulsar import desktop
    asked, shown = [], []
    monkeypatch.setattr(desktop, "call", lambda m, url, **k: asked.append((m, url)))
    d = desktop.Desk(None, None, "http://here", SimpleNamespace(data_dir="."), None)
    d.offer("Hi", "There", "resume")  # no tray: nothing happens
    d.tray = SimpleNamespace(on_offer=None, notify=lambda *a: shown.append(a))
    d.offer("Welcome back", "Click to keep playing A", "resume")
    d.tray.on_offer()
    time.sleep(.1)
    assert asked == [("POST", "http://here/api/player/resume")] and shown == [("Click to keep playing A", "Welcome back")]


@pytest.mark.parametrize("name", ["Kopfhörer (WH-1000XM5 Stereo)", "Casque (Jabra Elite)", "Écouteurs", "Auriculares (USB)", "Fones de ouvido", "Cuffie", "Słuchawki (Realtek)", "Hoofdtelefoon", "Koptelefoon", "ヘッドホン", "イヤホン", "Headset (AirPods)"])
def test_headphones_in_other_languages(name):
    assert watch.ON_HEAD.search(name)


@pytest.mark.parametrize("name", ["Lautsprecher (Realtek)", "Haut-parleurs", "Altavoces", "Głośniki", "スピーカー", "DELL U2720Q", "Speakers (iPhone)"])
def test_speakers_arent_headphones(name):
    assert not watch.ON_HEAD.search(name)


def test_only_links_pulsar_can_follow_are_offered():
    for ok in ("https://music.apple.com/us/album/blinding-lights/1488408555?i=1488408568", "https://music.apple.com/us/song/x/1488408568", "https://tidal.com/browse/track/12345", "https://band.bandcamp.com/track/a-song", "https://open.spotify.com/album/abc"):
        assert watch.LINK.fullmatch(ok), ok
    for no in ("https://music.apple.com/us/album/after-hours/1488408555", "https://tidal.com/browse/album/12", "https://band.bandcamp.com/album/x"):
        assert not watch.LINK.fullmatch(no), no


def test_a_link_without_a_title_gets_it_from_its_page(monkeypatch):
    from pulsar import send

    class Page:
        def __init__(self, text):
            self.text = text

        async def aiter_bytes(self):
            yield self.text.encode()

        async def aclose(self):
            pass
    pages = iter(['<head><title>x</title><meta property="og:title" content="Blinding Lights by The Weeknd on Apple Music"></head>', "<title>A Song, by Ann &amp; Bo</title>", "nothing"])

    async def get(http, url, headers=None):
        return Page(next(pages))
    monkeypatch.setattr(send.webfetch, "get", get)
    asked = []

    async def search(q, limit=3):
        asked.append(q)
        return [yt_track("a", "Blinding Lights")]
    st = SimpleNamespace(http=None, youtube=SimpleNamespace(search=search))
    for _ in range(2):
        assert asyncio.run(send.songs(st, url="https://music.apple.com/us/song/x/1"))[1]
    assert asked == ["Blinding Lights by The Weeknd", "A Song, by Ann & Bo"]
    with pytest.raises(send.CantSend):
        asyncio.run(send.songs(st, url="https://music.apple.com/us/song/x/1"))


def test_offers_on_the_page(tmp_path):
    got = node("""
const said=[]; let focus=null, timers=0;
globalThis.fetch=async(u,o)=>{said.push([u,o?.body?JSON.parse(o.body):null]);return{ok:true,status:200,headers:{get:()=>'application/json'},json:async()=>({text:'Playing it',ok:true})}};
const box={hidden:true,append(b){box.kids.push(b)},kids:[],set textContent(x){box.text=x;box.kids=[]}};
document.querySelector=(q)=>q==='#toast'?box:null; document.hasFocus=()=>false;
globalThis.addEventListener=(n,f)=>{if(n==='focus')focus=f}; globalThis.removeEventListener=()=>{};
document.createElement=()=>({addEventListener(n,f){this.go=f}});
globalThis.setTimeout=()=>{timers++;return 1}; globalThis.clearTimeout=()=>{};
location.hostname='localhost';
const ui=await import('%(web)s/js/ui.js'), w=await import('%(web)s/js/watch.js');
let on=false; w.init({openLink:(...a)=>said.push(a),playing:()=>on});
said.length=0; timers=0;
w.onEvent({type:'back',title:'A'});
const waits=timers===0&&!box.hidden; focus(); const counts=timers===1;
box.kids[0].go(); await 0;
w.onEvent({type:'back',title:'A'}); on=true; focus(); const stale=box.hidden;
const names=(u)=>w.ways(u).map(([n])=>n);
console.log(JSON.stringify({waits,counts,stale,resume:said[0][0],song:names('https://youtu.be/dQw4w9WgXcQ'),sp:names('https://open.spotify.com/playlist/x'),yt:names('https://www.youtube.com/playlist?list=PLx'),apple:names('https://music.apple.com/us/album/x/1?i=2')}));
""" % {"web": WEB.as_uri()})
    assert got.pop("resume").endswith("/api/player/resume")
    assert got == {"waits": True, "counts": True, "stale": True, "song": ["Play it", "Save it"], "sp": ["Save it"], "yt": ["Play it", "Save it"], "apple": ["Play it", "Save it"]}


def test_a_call_reaches_the_code_that_quiets_it():
    js = (WEB / "js/main.js").read_text("utf-8")
    branch = js[js.index('msg.type === "call"'):]
    assert branch[:branch.index("} else")].strip().endswith("speakers.onCall(msg);")
    for f in ("speakers", "watch"):  # starting again needs no songs, unlike /play
        assert 'post("/api/player/play")' not in (WEB / f"js/{f}.js").read_text("utf-8")


def test_music_on_the_phone_keeps_going(w):
    async def go():
        p = w.app.player
        p.connect("phone", "Phone")
        p.play([yt_track("a", "A")], requester="phone")
        await w.set({"away": True})
        w.ask.is_locked = True
        await w.look()
        assert p.playing
    asyncio.run(go())


def test_only_song_links_are_noticed(w):
    async def go():
        await w.set({"copied": True})
        await w.look()
        for n, text in enumerate(("my password", "https://example.com/watch?v=abc", "look https://youtu.be/dQw4w9WgXcQ", "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC?si=x"), 2):
            w.ask.clip = (n, text)
            await w.look()
    asyncio.run(go())
    assert w.app.player.said == [{"type": "copied", "url": "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC?si=x"}]


def test_the_wallpaper_follows_and_goes_back(w):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (80, 80), (200, 40, 90)).save(b, "PNG")

    async def cover(_):
        return b.getvalue()

    async def go():
        p, now = w.app.player, [1000.0]
        w._cover, w.clock = cover, lambda: now[0]
        await w.set({"paper": True})
        await _playing(p)
        p.queue[0].cover = "https://x.test/a.jpg"
        await w.look()
        await w.look()
        assert len(w.ask.hung) == 1
        im = Image.open(w.ask.hung[0])
        assert im.size == (640, 360) and im.getpixel((320, 180))[0] > im.getpixel((320, 180))[1]
        p.pause()
        now[0] += 30
        await w.look()
        assert len(w.ask.hung) == 1
        now[0] += 60
        await w.look()
        assert w.ask.hung[-1] == r"C:\me\beach.jpg"
    asyncio.run(go())


def test_the_switches_are_remembered(client):
    assert client.get("/api/pc/watch").json()["games"] is True
    client.put("/api/pc/watch", json={"games": False, "copied": True})
    assert client.app.state.watch.on == {"games": False, "away": False, "copied": True, "paper": False}


# ---- the countdown ----
def test_the_moment_lands_on_time():
    async def go():
        now, late = [1000.0], 0.4  # a device that takes a moment to start and to jump
        p = Player()
        p.said, p.jumps = [], []
        p._broadcast = p.said.append
        p.connect("pc", "PC")
        began = [0.0, 0.0]

        def start(at):
            began[:] = [at, now[0] + late]
        play = p.play
        p.play = lambda *a, at=None, **k: (play(*a, at=at, **k), start(at))
        p.seek = lambda x: (p.jumps.append(x), start(x))
        p.live_position = lambda: began[0] + max(0, now[0] - began[1])

        async def sleep(s):
            now[0] += s
            await asyncio.sleep(0)
        c = Countdown(p, clock=lambda: now[0], sleep=sleep)
        c.set(yt_track("a", "Drop"), 60, 1000 + 300)
        await asyncio.sleep(0)
        assert c.status()["starts"] == 1240
        seen = None
        while c.on:
            if now[0] <= 1300:
                seen = p.live_position() - (60 - (1300 - now[0])) if now[0] > 1290 else seen
            await asyncio.sleep(0)
        assert abs(seen) < 0.08 and len(p.jumps) <= 2
        assert {"type": "countdown", "countdown": None, "now": True} in p.said
    asyncio.run(go())


def test_the_countdown_route(client):
    t = yt_track("a", "A").model_dump()
    assert client.put("/api/countdown", json={"track": t, "moment": 30, "at": time.time() - 5}).status_code == 400
    assert client.put("/api/countdown", json={"track": t, "moment": 30, "at": time.time() + 500}).json()["countdown"]["moment"] == 30
    assert client.get("/api/countdown").json()["countdown"]["track"]["title"] == "A"
    client.delete("/api/countdown")
    assert client.get("/api/countdown").json()["countdown"] is None


# ---- the wake-up light ----
def test_the_lights_rise_before_the_alarm(client):
    a, seen = client.app.state.alarm, []

    class L:
        async def sunrise(self, part):
            seen.append(round(part, 2))

        def dawn_over(self):
            seen.append("up")
    a.lights = lambda: L()
    a.save({"on": True, "time": "07:00", "days": list(range(7)), "light": True})
    for m in (30, 45, 55):
        a.clock = lambda m=m: dt.datetime(2026, 5, 4, 6, m)
        asyncio.run(a.dawn())
    a.done()
    assert seen == [0.25, 0.75, "up"]
    a.save({"light": False})
    asyncio.run(a.dawn())
    assert len(seen) == 3


def test_sunrise_goes_from_red_to_daylight(tmp_path):
    from pulsar import pc
    pc.save(tmp_path, {"lights": {"on": False, "strips": {"192.168.1.9": "Bed"}}})
    li, sent = Lights(SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path))), []

    async def ask(method, url, body=None):
        sent.append(body)
        return {"on": False}
    li._ask = ask
    asyncio.run(li.sunrise(0))
    asyncio.run(li.sunrise(1))
    first, last = [b for b in sent if b]
    assert first["bri"] < 5 and last["bri"] == 255
    assert first["seg"][0]["col"][0] == [255, 60, 10] and last["seg"][0]["col"][0] == [255, 225, 180]


# ---- data saver ----
def test_data_saver_asks_for_the_small_one(monkeypatch):
    from pulsar.sources import youtube as y
    yt, asked = y.YouTubeSource("compat"), []
    monkeypatch.setattr(yt, "_resolve_blocking", lambda vid, wanted=None: asked.append((vid, wanted)) or y.ResolvedStream(url="u", headers={}, mime="audio/mp4", expires_at=time.time() + 99))

    async def go():
        for small in ("", "aac", "aac", "opus"):
            await yt.resolve("yt:abcdefghijk", small=small)
    asyncio.run(go())
    assert asked == [("yt:abcdefghijk", None), ("yt:abcdefghijk", y.SMALL["aac"]), ("yt:abcdefghijk", y.SMALL["opus"])]
    yt.forget("yt:abcdefghijk")
    assert not yt._cache


# ---- opening a file ----
def test_a_file_from_anywhere_plays_and_stays(client, tmp_path):
    import wave

    from pulsar.sources import local
    f = tmp_path / "elsewhere" / "demo.wav"
    f.parent.mkdir()
    with wave.open(str(f), "wb") as x:
        x.setnchannels(1), x.setsampwidth(2), x.setframerate(8000), x.writeframes(b"\0\0" * 8000)
    (tmp_path / "secret.txt").write_text("no")
    assert client.post("/api/pc/open", json={"paths": [str(f), str(tmp_path / "secret.txt")]}).json()["songs"] == 1
    cur = client.app.state.player.current.model_dump()
    assert cur["id"].startswith("local:")
    local.scan(client.app.state.db, [])
    assert client.app.state.db.local_path(cur["id"]) == str(f)
    f.unlink()
    local.scan(client.app.state.db, [])
    assert client.app.state.db.local_path(cur["id"]) is None
    (tmp_path / "a.mp3").write_bytes(b"x")
    assert jumplist.files_from(["Pulsar.exe", "--tray", str(tmp_path / "a.mp3"), str(tmp_path / "secret.txt"), "gone.mp3"]) == [str(tmp_path / "a.mp3")]


# ---- lines and words ----
def test_lines_you_love(client):
    t = yt_track("a", "A").model_dump()
    a = client.post("/api/lines", json={"text": "one", "track": t, "at": 12}).json()
    client.post("/api/lines", json={"text": "two", "track": t})
    client.post("/api/lines", json={"text": "one", "track": t})
    r = client.get("/api/lines").json()
    assert [x["text"] for x in r["lines"]] == ["one", "two"] and r["today"]
    undo = client.delete(f"/api/lines/{r['lines'][1]['id']}").json()["undo"]
    assert len(client.get("/api/lines").json()["lines"]) == 1
    client.post(f"/api/undo/{undo}")
    assert len(client.get("/api/lines").json()["lines"]) == 2 and a["at"] == 12


def test_an_artists_favorite_words():
    a, b = {"id": "1", "title": "X", "artists": ["Moon"]}, {"id": "2", "title": "Y", "artists": ["Moon"]}
    got = lore.count_words([(a, "River river, the river and moon\nriver of gold"), (b, "River don't you cry, gold gold")])
    assert [w["word"] for w in got] == ["river", "gold"]
    assert got[0]["times"] == 5 and got[0]["songs"][0]["id"] == "1"


def test_artist_words_route(client):
    st = client.app.state
    for i in "ab":
        t = yt_track(i, i.upper(), "Moon")
        st.db.like(t)
        st.lyrics.write(t.id, None, "golden river\ngolden golden sky")
    r = client.get("/api/artist-words", params={"name": "moon"}).json()
    assert r["songs"] == 2 and r["words"][0]["word"] == "golden"
