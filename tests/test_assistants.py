"""Claude's way in, the DJ, and the panel for other apps."""
import json
import random
import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from pulsar import dj
from pulsar.app import create_app
from pulsar.config import Settings
from pulsar.models import Track
from pulsar.past import Play
from pulsar.db import song_key

from .conftest import FakeSoundCloud, FakeYouTube
from .test_phone import Tailscale


def song(i, artist="Mara", **more):
    return Track(id=f"yt:s{i}", source="youtube", title=f"Song {i}", artists=[artist], duration=200, **more)


@pytest.fixture
def make(tmp_path):
    def _make(ip="127.0.0.1"):
        app = create_app(Settings(host="0.0.0.0", token="secret-token", music_dirs=[], data_dir=tmp_path / "data", path=tmp_path / "p.toml"), youtube=FakeYouTube(), soundcloud=FakeSoundCloud(), scan_on_start=False)
        app.state.secure._find = lambda: None
        return TestClient(app, client=(ip, 5000)), app
    return _make


# ---------- Claude ----------
def test_claude_only_gets_in_with_the_address(make):
    c, app = make()
    hello = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    with c:
        assert c.get("/api/claude").json()["on"] is False
        assert c.post("/claude/None", json=hello).status_code == 404
        cmd = c.put("/api/claude", json={"on": True}).json()["command"]
        path = cmd.split(str(app.state.settings.port))[1]
        assert len(path) > 45 and c.post(path, json=hello).json() == {"jsonrpc": "2.0", "id": 1, "result": {}}
        assert c.post(path[:-1], json=hello).status_code == 404 and c.get(path).status_code == 405
        assert c.post(path, json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
        assert c.post(path, content=b"nope").status_code == 400 and c.post(path, content=b" " * 400_000).status_code == 413
        c.put("/api/claude", json={"new_address": True})
        assert c.post(path, json=hello).status_code == 404
        path = c.get("/api/claude").json()["command"].split(str(app.state.settings.port))[1]
        c.put("/api/claude", json={"on": False})
        assert c.post(path, json=hello).status_code == 404


def test_other_devices_never_see_the_address(make):
    c, app = make("192.168.1.9")
    app.state.claude.turn(True)
    with c:
        assert c.get("/api/claude", headers={"X-Pulsar-Token": "secret-token"}).json() == {"here": False, "on": True}
        assert c.put("/api/claude", json={"on": False}, headers={"X-Pulsar-Token": "secret-token"}).status_code == 403


def test_what_claude_can_do(make):
    c, app = make()
    st = app.state
    with c:
        path = c.put("/api/claude", json={"on": True}).json()["command"].split(str(st.settings.port))[1]
        for i in range(4):
            c.put("/api/likes", json=song(i).model_dump())
        st.db.add_history(song(1), at=time.time() - 60)

        async def search(q, kind="songs", limit=20):
            return [song(50, "Zed")] if "Song 50" in q else []
        st.youtube.search = search

        def call(tool, **args):
            r = c.post(path, json={"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": tool, "arguments": args}}).json()["result"]
            text = r["content"][0]["text"]
            return text if r.get("isError") else json.loads(text)
        tools = c.post(path, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).json()["result"]["tools"]
        assert all(not t["annotations"]["destructiveHint"] and t["inputSchema"]["type"] == "object" for t in tools)
        assert not any(w in t["name"] for t in tools for w in ("delete", "remove", "setting", "message"))

        assert call("search", query="Song 2", mine_only=True)["yours"][0]["id"] == "yt:s2"
        made = call("create_playlist", name="Evening", songs=["yt:s2", "Song 50 by Zed", "Song 9 by Nobody", "yt:never"])
        assert made["songs"] == 2 and made["not_found"] == ["Song 9 by Nobody", "yt:never"]
        assert call("add_to_playlist", name="evening", songs=["yt:s2", "Song 3 by Mara"])["added"] == 1
        assert [s["title"] for s in call("get_playlist", name="Evening")["songs"]] == ["Song 2", "Song 50", "Song 3"]
        assert call("play_playlist", name="Evening")["songs"] == 3 and st.player.current.id == "yt:s2"
        assert call("play", songs=["Song 0 by Mara"], when="next")["added"][0]["id"] == "yt:s0" and st.player.queue[1].id == "yt:s0"
        assert call("control", action="volume", value=25) == {"done": "Volume 25"} and st.player.volume == .25
        assert {"title": "Song 1", "artist": "Mara", "plays": 1} in call("listening_stats")["top_songs"]
        assert call("history", day=datetime.now().strftime("%Y-%m-%d"))["plays"][-1]["title"] == "Song 1"
        assert call("play_playlist", name="Zzzzz") == "There's no playlist called Zzzzz"
        assert "missing" in call("search") and "one of" in call("control", action="format") and "no path" in call("search", query="x", path="/etc")
        assert "0 to 100" in call("control", action="volume", value=400)


def test_one_address_on_the_internet_and_nothing_else(make):
    c, app = make()
    ts = Tailscale()
    link, claude = app.state.secure, app.state.claude
    calls = []

    def run(args):
        calls.append(args)
        if args[0] == "funnel" and args[1] == "status":
            return 0, json.dumps(ts.serving)
        if args[0] == "funnel" and args[-1] == "off":
            ts.serving = {"TCP": {"443": {}}, "Web": {}}
            return 0, ""
        if args[0] == "funnel":
            port, spot = args[2].split("=")[1], args[3].split("=")[1]
            ts.serving = {"TCP": {"443": {}, port: {}}, "Web": {f"pc.tail1.ts.net:{port}": {"Handlers": {spot: {"Proxy": args[4]}}}}, "AllowFunnel": {f"pc.tail1.ts.net:{port}": True}}
            return 0, ""
        return ts(args)
    ts.serving = {"TCP": {"443": {}}, "Web": {}}  # the secure link, or something of yours
    link._run, link._find = run, lambda: "tailscale"
    with c:
        c.put("/api/claude", json={"on": True})
        s = c.put("/api/claude", json={"outside": True}).json()
        key = claude.data["key"]
        assert s["public"] == f"https://pc.tail1.ts.net:8443/claude/{key}"
        opened = next(a for a in calls if a[:2] == ["funnel", "--bg"])
        assert f"--set-path=/claude/{key}" in opened and opened[-1].endswith(f"/claude/{key}")
        away = {"Host": "pc.tail1.ts.net:8443", "X-Forwarded-For": "1.2.3.4"}
        assert c.get("/api/player", headers=away).status_code == 401
        assert c.post(f"/claude/{key}", headers=away, json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 200
        assert c.put("/api/claude", json={"on": False}).json()["public"] is None
        assert calls[-1][-1] == "off" or any(a[-1] == "off" for a in calls)


# ---------- the DJ ----------
NOW = datetime(2026, 12, 20, 20, 0).timestamp()


def history():
    plays = []

    def add(i, at, artist="Mara"):
        t = song(i, artist)
        plays.append(Play(at, song_key(t.model_dump()), t.title, artist, 200, "pulsar", t.model_dump_json()))
    for i in range(5):
        for d in range(4 + i):
            add(i, NOW - d * 86400 - 3600 * 9)                                   # on repeat this month
    for i in range(10, 16):
        for d in range(4):
            add(i, datetime(2024, 7, 3 + d, 13).timestamp(), "Novak")             # a summer
    for i in range(20, 24):
        add(i, NOW - 200 * 86400, "Ivy")                                          # liked, then forgotten
    for i in range(30, 34):
        for d in range(4):
            add(i, datetime(2026, 8, 3 + d, 20, 10).timestamp(), "Kiko")          # evenings
    return sorted(plays, key=lambda p: p.at)


def test_the_dj_has_a_reason_for_every_set():
    likes = [song(i, "Ivy").model_dump() for i in range(20, 24)]
    got = dj.sets(history(), likes, lambda p: json.loads(p.track), NOW, random.Random(3), set())
    assert set(got) == {"lately", "then", "asleep", "hour", "artist"}
    for s in got.values():
        assert 3 <= len(s.songs) <= 4 and len({t["id"] for t in s.songs}) == len(s.songs)
    assert "summer 2024" in got["then"].line and all(t["artists"] == ["Novak"] for t in got["then"].songs)
    first = got["lately"].songs[0]
    assert first["title"] in got["lately"].line and f"{4 + int(first['id'][4:])} times" in got["lately"].line
    assert "months" in got["asleep"].line and all(t["artists"] == ["Kiko"] for t in got["hour"].songs)


def test_the_dj_says_nothing_without_a_history():
    assert dj.sets([], [], lambda p: None, NOW, random.Random(1), set()) == {}
    assert dj.names([{"artists": ["A"]}, {"artists": ["B"]}, {"artists": ["A"]}, {"artists": ["C"]}]) == "A, B and C"


def test_starting_the_dj(make):
    c, app = make()
    st = app.state
    with c:
        assert c.post("/api/dj/start").status_code == 409
        for i in range(12):
            c.put("/api/likes", json=song(i, f"Artist {i}").model_dump())
        for i in range(5):
            for d in range(4):
                st.db.add_history(song(i, f"Artist {i}"), at=time.time() - d * 86400 - 60)

        async def similar(tracks, count=10, seeds=3):
            return [song(100 + i, f"New {i}") for i in range(6)]
        st.mixes.similar_to = similar
        assert c.post("/api/dj/start").status_code == 200
        ids = [t.id for t in st.player.queue]
        assert st.dj.on and len(ids) >= 9 and len(set(ids)) == len(ids)
        first = c.get("/api/dj", params={"id": ids[0]}).json()
        assert first["on"] and first["line"].startswith(("Good", "Still up"))
        assert c.get("/api/dj", params={"id": ids[1]}).json()["line"] is None
        said = [i for i in ids if st.dj.lines.get(i)]
        assert any("New" in st.dj.lines[i] or "haven't heard" in st.dj.lines[i] for i in said)
        assert c.post("/api/dj/another").status_code == 200 and st.player.current.id == said[1]
        assert c.post("/api/say", json={"text": "start the DJ"}).json()["text"] == "The DJ is on"
        c.post("/api/player/play", json={"tracks": [song(1).model_dump()]})
        assert c.get("/api/dj").json() == {"on": False, "line": None} and c.post("/api/dj/another").status_code == 409
