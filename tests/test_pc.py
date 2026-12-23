"""Backups, helper updates, the YouTube light, plain words, the focus timer, hotkeys, Discord, the taskbar menu."""
import asyncio
import datetime as dt
import hashlib
import io
import json
import struct
import threading
import time
import zipfile

import pytest

from pulsar import discord, helpers, hotkeys, jumplist, pc
from pulsar.alarm import Alarm
from pulsar.focus import Focus
from pulsar.health import Health
from tests.conftest import yt_track


def named(i, title, artist="Mara Vale", **k):
    return yt_track(i, title).model_copy(update={"artists": [artist], **k})


# ---- backups ----
def test_backup_and_restore(client):
    st = client.app.state
    st.db.like(named("a", "One"))
    b = client.post("/api/backups").json()
    assert b["kind"] == "hand"
    st.db.like(named("b", "Two"))
    pid = st.db.create_playlist("New", "")
    with st.db.conn() as c:  # downloaded since: the file is on this PC, so that part stays
        need = [r[1] for r in c.execute("PRAGMA table_info(downloads)") if r[3] or r[5]]
        c.execute(f"INSERT INTO downloads ({', '.join(need)}) VALUES ({', '.join('?' * len(need))})", [1] * len(need))
    before = client.post("/api/backups/restore", json={"name": b["name"]}).json()["before"]
    assert [t.title for t in st.db.likes()] == ["One"] and not st.db.playlist(pid)
    with st.db.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM downloads").fetchone()[0] == 1
    assert before["kind"] == "restore"
    client.post("/api/backups/restore", json={"name": before["name"]})  # and that can be undone
    assert len(st.db.likes()) == 2 and st.db.playlist(pid)
    assert client.post("/api/backups/restore", json={"name": "../pulsar.db"}).status_code == 404
    (st.backups.folder / "2020-01-01.zip").write_bytes(b"")
    with zipfile.ZipFile(st.backups.folder / "2020-01-01.zip", "w") as z:
        z.writestr("me.db", "junk") or z.writestr(f"{next(iter(st.people.all))}.db", "junk")
    assert client.post("/api/backups/restore", json={"name": "2020-01-01.zip"}).status_code == 400
    assert len(st.db.likes()) == 2


def test_old_backups_thin_out(client):
    import os
    b = client.app.state.backups
    b.folder.mkdir(parents=True, exist_ok=True)
    first = dt.datetime(2026, 1, 1, 4)
    for n in range(120):
        d = first + dt.timedelta(days=n)
        p = b.folder / f"{d:%Y-%m-%d}.zip"
        p.write_bytes(b"x")
        os.utime(p, (d.timestamp(), d.timestamp()))
    b._tidy()
    days = [x["day"] for x in b.all()]
    assert len(days) == 14 + 4 and days[-4:] == ["2026-04-01", "2026-03-01", "2026-02-01", "2026-01-01"]


# ---- helpers ----
def wheel(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return b.getvalue()


class Pypi:
    """A tiny PyPI with yt-dlp 2099.1.1."""

    def __init__(self, spoil=False, version="2099.1.1", code="class YoutubeDL:\n    def __init__(self, o): pass\n"):
        main = wheel({"yt_dlp/__init__.py": code, "yt_dlp/version.py": f"__version__ = '{version}'\n", f"yt_dlp-{version}.dist-info/METADATA": f"Name: yt-dlp\nVersion: {version}\n"})
        ejs = wheel({"yt_dlp_ejs/__init__.py": "x = 1\n"})
        self.files = {"yt-dlp": (version, main), "yt-dlp-ejs": ("9.9", ejs)}
        self.spoil, self.asked = spoil, []

    def get(self, url):
        import httpx
        self.asked.append(url)
        req = httpx.Request("GET", url)
        for name, (v, data) in self.files.items():
            if url.startswith(helpers.FILES) and url.endswith(f"/{name}.whl"):
                return httpx.Response(200, content=data, request=req)
            if url in (helpers.PYPI.format(name), helpers.PYPI.format(f"{name}/{v}")):
                sha = hashlib.sha256(data).hexdigest() if not self.spoil else "0" * 64
                return httpx.Response(200, request=req, json={"info": {"version": v, "requires_python": ">=3.9", "requires_dist": ["yt-dlp-ejs==9.9; extra == 'default'"]}, "urls": [
                    {"packagetype": "bdist_wheel", "filename": f"{name}-{v}-py3-none-any.whl", "url": f"{helpers.FILES}{name}.whl", "digests": {"sha256": sha}}]})
        raise AssertionError(url)


@pytest.fixture
def modules(monkeypatch):
    import sys
    keep = {k: v for k, v in sys.modules.items() if k.split(".")[0] in helpers.MODULES}
    monkeypatch.setattr(sys, "meta_path", list(sys.meta_path))
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(helpers, "IN_USE", {"version": None, "shipped": None})
    yield
    for k in [k for k in sys.modules if k.split(".")[0] in helpers.MODULES]:
        del sys.modules[k]
    sys.modules.update(keep)


def test_newer_helpers_are_used_next_time(tmp_path, modules):
    assert helpers.update(tmp_path, Pypi()) == "2099.1.1"
    assert helpers.update(tmp_path, Pypi()) is None  # already here
    assert helpers.activate(tmp_path) == "2099.1.1"
    import yt_dlp
    import yt_dlp_ejs
    assert str(tmp_path) in yt_dlp.__file__ and yt_dlp_ejs.x == 1 and helpers._shipped() == "2099.1.1"


def test_a_broken_helper_is_thrown_out(tmp_path, modules):
    helpers.update(tmp_path, Pypi(code="raise RuntimeError('no')\n"))
    assert helpers.activate(tmp_path) is None
    import yt_dlp
    assert str(tmp_path) not in yt_dlp.__file__
    assert (tmp_path / "helpers" / "yt-dlp-2099.1.1" / "bad").exists() and helpers.activate(tmp_path) is None


def test_a_wrong_download_is_never_kept(tmp_path, modules):
    with pytest.raises(RuntimeError):
        helpers.update(tmp_path, Pypi(spoil=True))
    assert helpers.activate(tmp_path) is None
    assert helpers.update(tmp_path, Pypi(version="2001.1.1")) is None  # older than what came with Pulsar


# ---- the light ----
def test_the_light():
    now, told = [1000.0], []
    h = Health(on_change=lambda: told.append(h.light()["light"]), clock=lambda: now[0])
    assert h.light()["light"] == "ok"
    h.note("bad", "x")
    assert h.light()["light"] == "ok"  # one song can just be gone
    h.note("ok")
    h.note("bad", "x")
    assert h.light()["light"] == "amber"
    h.note("bad")
    h.note("bad", "Sign in to confirm you're not a bot")
    assert h.light()["fix"] == "signin" and told == ["amber", "red"]
    for _ in range(6):
        h.heard([])
    assert h.light()["light"] == "ok" and told[-1] == "ok"
    for _ in range(3):
        h.heard(["nsig extraction failed: Some formats may be missing"])
    assert h.light()["light"] == "amber"
    h.waiting = lambda: "2099.1.1"
    assert h.light()["fix"] == "restart"
    now[0] += 7 * 3600
    assert h.light()["light"] == "ok"


# ---- plain words ----
def test_say(client, fake_yt):
    st, p = client.app.state, client.app.state.player
    say = lambda t: client.post("/api/say", json={"text": t}).json()  # noqa: E731
    gym = [named(f"g{i}", f"Lift {i}") for i in range(5)]
    st.db.create_playlist("Gym", "", tracks=gym)
    st.db.create_playlist("Late Night Drive", "", tracks=[named("n", "Night")])
    st.db.like(named("liked", "Golden Ocean", "Kiko Sun"))
    assert say("next") == {"ok": False, "text": "Nothing is playing"}
    assert say("Hey Siri please play my gym playlist.".replace("Hey Siri ", ""))["text"] == "Playing Gym"
    assert [t.id for t in p.queue] == [t.id for t in gym]
    assert say("shuffle gym") == {"ok": True, "text": "Shuffling Gym"} and p.shuffle
    assert say("put on late night")["text"] == "Playing Late Night Drive"
    assert say("play golden ocean by kiko sun")["text"] == "Playing Golden Ocean by Kiko Sun"
    assert say("play something by nobody at all")["ok"] is True and fake_yt.searches >= 1
    assert say("play my liked songs")["text"] == "Playing your Liked Songs"
    assert say("sleep 30")["text"] == "The music stops in 30 minutes" and p.sleep_state()
    assert say("sleep off")["text"] == "Sleep timer off" and not p.sleep_state()
    assert say("set the volume to forty")["text"] == "Volume 40" and p.volume == .4
    assert say("louder")["text"] == "Volume 55"
    assert say("shuffle off")["text"] == "Shuffle off" and not p.shuffle
    assert say("repeat this song")["text"] == "Repeating this song" and p.repeat == "one"
    assert say("what's playing?")["text"] == "Golden Ocean by Kiko Sun"
    assert say("queue gym")["text"] == "Added Gym to the queue" and len(p.queue) == 6
    assert say("speed 1.5x")["text"] == "1.5x speed"
    assert say("make me a sandwich")["ok"] is False


# ---- focus ----
def test_focus_goes_round(client):
    st, now = client.app.state, [0.0]

    async def go():
        st.db.like(named("break", "Banger"))
        pid = st.db.create_playlist("Study", "", tracks=[named(f"s{i}", f"Calm {i}") for i in range(4)])
        f = Focus(st.player, lambda: st.db, st.youtube, clock=lambda: now[0])
        st.player.connect("me", "Test")
        await f.start(25, f"playlist:{pid}")
        f._task.cancel()
        assert f.status()["left"] == 1500 and st.player.current.title.startswith("Calm")
        now[0] = 1501
        f.step()
        assert f.status()["part"] == "break" and st.player.current.title == "Banger"
        f.step()
        assert f.status()["part"] == "break"
        st.player.next()
        f.step()
        assert f.status() == {"part": "focus", "round": 2, "minutes": 25, "left": 1500} and st.player.current.title.startswith("Calm")
        st.player.play([named("x", "Else")])  # put something else on: focus is over
        f.step()
        assert f.status() is None
    client.portal.call(go)


def test_focus_route(client, fake_yt):
    r = client.post("/api/focus", json={"minutes": 10}).json()["focus"]
    assert r["part"] == "focus" and client.app.state.player.queue
    assert client.delete("/api/focus").json() == {"focus": None}
    assert client.post("/api/focus", json={"source": "playlist:nope"}).status_code == 400


# ---- the alarm ----
def test_alarm_snooze_and_days(client, tmp_path):
    st, now = client.app.state, [dt.datetime(2026, 1, 5, 7, 30)]  # a Monday

    async def go():
        st.db.like(named("l", "Liked"))
        pid = st.db.create_playlist("Mondays", "", tracks=[named("m", "Monday")])
        a = Alarm(tmp_path, st.player, st.db, clock=lambda: now[0])
        a.save({"on": True, "time": "07:30", "by_day": {"0": f"playlist:{pid}", "9": "liked", "1": "junk"}, "rise_minutes": 0})
        assert a.settings["by_day"] == {"0": f"playlist:{pid}"}
        st.player.connect("me", "Test")
        assert not a.snooze()  # it isn't ringing
        assert await a.fire() and st.player.current.title == "Monday" and a.status()["ringing"]
        assert a.snooze() and not st.player.playing and a.status()["again_at"] == "2026-01-05T07:39"
        now[0] = dt.datetime(2026, 1, 6, 7, 30)
        await a.fire()
        assert st.player.current.title == "Liked"
        a.done()
        assert not a.status()["ringing"] and a.again_at is None and st.player.playing
    client.portal.call(go)


# ---- hotkeys, the taskbar menu, watchers ----
def test_hotkey_words():
    assert hotkeys.parse("Ctrl+Alt+Right") == (3, 0x27) and hotkeys.parse("F8") == (0, 0x77)
    assert hotkeys.parse("A") is None and hotkeys.parse("Shift+A") is None and hotkeys.parse("Ctrl+Nope") is None
    assert all(hotkeys.parse(v) for v in hotkeys.DEFAULTS.values()) and set(hotkeys.DEFAULTS) == set(hotkeys.ACTIONS)
    assert hotkeys.clean({"on": 1, "keys": {"next": "", "toggle": "Q", "x": "F8"}})["keys"] == {**hotkeys.DEFAULTS, "next": ""}


def test_pc_settings(client):
    d = client.get("/api/pc").json()
    assert d["app"] is False and d["hotkeys"]["on"] is False
    assert client.put("/api/pc/hotkeys", json={"on": True, "keys": {"mini": "Ctrl+Shift+M"}}).json()["hotkeys"]["keys"]["mini"] == "Ctrl+Shift+M"
    assert client.put("/api/pc/hotkeys", json={"keys": {"mini": "M"}}).status_code == 400
    assert pc.load(client.app.state.settings.data_dir)["hotkeys"]["on"]
    assert client.put("/api/pc/discord", json={"on": True}).status_code == 400
    assert client.post("/api/pc/mini").status_code == 409
    assert client.get("/api/health").json()["health"]["light"] == "ok"
    assert client.put("/api/helpers", json={"auto": False}).json()["auto"] is False


def test_taskbar_playlists(client):
    rows = [{"id": "a", "name": "A", "updated_at": 5}, {"id": "b", "name": "B", "updated_at": 1, "pinned_at": 9}, {"id": "b c&", "name": "Bad", "updated_at": 9}]
    assert jumplist.entries(rows) == [("Liked Songs", "liked"), ("B", "playlist/b"), ("A", "playlist/a")]
    assert jumplist.page_from(["Pulsar.exe", "--go", "playlist/abc"]) == "playlist/abc"
    assert jumplist.page_from(["Pulsar.exe", "--go", "x' + alert(1)"]) is None and jumplist.page_from(["--go"]) is None
    st = client.app.state
    pid = st.db.create_playlist("P", "", tracks=[named("p", "Pinned")])
    assert client.post("/api/pc/show", json={"page": f"playlist/{pid}", "play": True}).json() == {"shown": False}
    assert st.player.current.title == "Pinned"
    assert client.post("/api/pc/show", json={"page": "javascript:1"}).status_code == 400


def test_a_little_window_is_not_a_device(client):
    p = client.app.state.player

    async def go():
        w = p.watch("mini")
        p.connect("me", "PC")
        assert [c["id"] for c in p.snapshot()["clients"]] == ["me"] and w.queue.qsize() == 1
        p.disconnect(w)
        assert not p.watchers
    client.portal.call(go)


# ---- Discord ----
class Pipe:
    def __init__(self):
        self.out, self.sent, self.closed = b"", [], False

    def write(self, data):
        op, n = struct.unpack("<II", data[:8])
        self.sent.append((op, json.loads(data[8:8 + n])))
        self.out += discord.pack(1, {"evt": "READY"})

    def read(self, n):
        got, self.out = self.out[:n], self.out[n:]
        return got

    def close(self):
        self.closed = True


def test_discord_gets_the_song():
    t = named("a", "Q", duration=200, cover="https://x/y.jpg", album="LP").model_dump()
    s = {"current": t, "playing": True, "position": 50, "speed": 1, "private": False}
    a = discord.activity(s, now=1000)
    assert a["type"] == 2 and a["details"] == "Q " and a["timestamps"] == {"start": 950000, "end": 1150000} and a["assets"]["large_image"] == "https://x/y.jpg"
    assert discord.activity({**s, "private": True}) is None and discord.activity({**s, "playing": False}) is None
    pipe = Pipe()
    d = discord.Discord(lambda: s, pipe=lambda: pipe)
    d.set(True, "not an id")
    assert d.words == "Off" and not pipe.sent
    d.set(True, "123456789012345678")
    end = time.time() + 5
    while len(pipe.sent) < 2 and time.time() < end:
        time.sleep(.02)
    assert pipe.sent[0] == (0, {"v": 1, "client_id": "123456789012345678"}) and pipe.sent[1][1]["args"]["activity"]["state"] == "Mara Vale" and d.words == "Connected"
    d.set(False, "")
