"""Plugins: off until turned on, able to add songs and pages, and never able to take Pulsar down."""
import io
import json
import shutil
import time
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from pulsar.app import create_app
from pulsar.config import Settings
from pulsar.models import Track

from .conftest import FakeSoundCloud, FakeYouTube

EXAMPLES = Path(__file__).parent.parent / "examples" / "plugins"


@pytest.fixture
def make(tmp_path):
    def _make(ip="127.0.0.1"):
        app = create_app(Settings(host="0.0.0.0", token="secret-token", music_dirs=[], data_dir=tmp_path / "data", path=tmp_path / "p.toml"), youtube=FakeYouTube(), soundcloud=FakeSoundCloud(), scan_on_start=False)
        app.state.secure._find = lambda: None
        return TestClient(app, client=(ip, 5000), headers={"X-Pulsar-Token": "secret-token"}), app
    return _make


def write(tmp_path, pid, code="", page="", **about):
    f = tmp_path / "data" / "plugins" / pid
    f.mkdir(parents=True, exist_ok=True)
    (f / "plugin.json").write_text(json.dumps({"name": pid.title(), **about}))
    if code:
        (f / "plugin.py").write_text(code)
    if page:
        (f / "page.js").write_text(page)
    return f


def zipped(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, t in files.items():
            z.writestr(n, t)
    return b.getvalue()


def test_nothing_runs_until_you_turn_it_on(make, tmp_path):
    mark = tmp_path / "ran"
    write(tmp_path, "one", f"open({str(mark)!r}, 'w').close()\ndef setup(p): pass", page="export default () => {}")
    c, _ = make()
    with c:
        assert c.get("/api/plugins").json()["plugins"][0]["on"] is False and not mark.exists()
        assert c.get("/plugin/one/page.js").status_code == 404
        assert c.put("/api/plugins/one", json={"on": True}).json()["plugins"][0]["page"] and mark.exists()
        assert c.get("/plugin/one/page.js").headers["content-type"].startswith("text/javascript")
        for hidden in ("plugin.py", "plugin.json", "../../pulsar.db", "%2e%2e/%2e%2e/plugins.json"):
            assert c.get(f"/plugin/one/{hidden}").status_code == 404
    c, _ = make()
    mark.unlink()
    with c:  # stays on after a restart
        assert mark.exists()
        assert c.delete("/api/plugins/one").json()["plugins"] == []


def test_only_from_the_pc_itself(make, tmp_path):
    write(tmp_path, "one")
    c, _ = make("192.168.1.9")
    with c:
        r = c.get("/api/plugins").json()
        assert r["here"] is False and r["folder"] is None
        assert c.put("/api/plugins/one", json={"on": True}).status_code == 403
        assert c.post("/api/plugins", content=b"x").status_code == 403 and c.delete("/api/plugins/one").status_code == 403


def test_a_broken_plugin_only_breaks_itself(make, tmp_path):
    write(tmp_path, "bad", "import sys; sys.exit(1)")
    write(tmp_path, "worse", "def setup(p):\n p.search('W', lambda q: 1/0)\n p.audio(lambda i: None)\n p.on_song(lambda s: 1/0)")
    c, app = make()
    with c:
        c.put("/api/plugins/bad", json={"on": True})
        c.put("/api/plugins/worse", json={"on": True})
        assert "SystemExit" in {p["id"]: p for p in c.get("/api/plugins").json()["plugins"]}["bad"]["wrong"]
        assert c.get("/api/search", params={"q": "x", "kind": "plug:worse"}).status_code == 502
        assert c.get("/api/search", params={"q": "x", "kind": "plug:nope"}).status_code == 502
        assert c.get("/api/stream/plug:worse:1").status_code == 502 and c.get("/api/stream/plug:x").status_code == 502
        assert "division" in {p["id"]: p for p in c.get("/api/plugins").json()["plugins"]}["worse"]["wrong"]


def test_adding_a_zip(make, tmp_path):
    c, app = make()
    with c:
        send = lambda files, name="x.zip": c.post("/api/plugins", params={"name": name}, content=zipped(files) if isinstance(files, dict) else files)
        assert send({"My Plugin-1.0/plugin.json": '{"name": "Mine"}', "My Plugin-1.0/web/a.png": "p"}).json()["added"] == "my-plugin-1-0"
        assert send({"plugin.json": '{"name": "Flat"}'}, "Flat One.zip").json()["added"] == "flat-one"
        assert send(b"nope").status_code == 400 and send({"a.txt": "x"}).status_code == 400 and send({"p/plugin.json": "[]"}).status_code == 400
        assert send({"p/plugin.json": '{"name": "P"}', "p/../../../out.txt": "x"}).status_code == 400
        assert not (tmp_path / "out.txt").exists() and not (tmp_path / "data" / "out.txt").exists()
        c.put("/api/plugins/flat-one", json={"on": True})
        (tmp_path / "data" / "plugins" / "flat-one" / "saved.json").write_text("1")
        send({"plugin.json": '{"name": "Flat two"}'}, "Flat One.zip")  # a newer one asks again
        p = next(p for p in c.get("/api/plugins").json()["plugins"] if p["id"] == "flat-one")
        assert p["name"] == "Flat two" and p["on"] is False and (tmp_path / "data" / "plugins" / "flat-one" / "saved.json").exists()


def test_the_internet_archive_example(make, tmp_path, monkeypatch):
    shutil.copytree(EXAMPLES / "internet-archive", tmp_path / "data" / "plugins" / "internet-archive")
    monkeypatch.setattr("pulsar.webfetch.is_public", lambda *_: True)

    def site(r):
        if "advancedsearch" in r.url.path:
            return httpx.Response(200, json={"response": {"docs": [{"identifier": "show1"}]}})
        if "metadata" in r.url.path:
            return httpx.Response(200, json={"metadata": {"title": "Live in Oslo", "creator": "Mara"}, "files": [{"name": "a b.mp3", "title": "Opener", "length": "3:25"}, {"name": "x.flac"}]})
        return httpx.Response(200, stream=httpx.ByteStream(b"music"), headers={"content-type": "audio/mpeg"}) if r.url.raw_path == b"/download/show1/a%20b.mp3" else httpx.Response(404)
    c, app = make()
    with c:
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(site))
        assert c.put("/api/plugins/internet-archive", json={"on": True}).json()["plugins"][0]["search"] == "Internet Archive"
        t = c.get("/api/search", params={"q": "mara", "kind": "plug:internet-archive"}).json()["tracks"][0]
        assert (t["id"].startswith("plug:internet-archive:") and "/" not in t["id"], t["source"], t["artists"], t["duration"]) == (True, "plugin", ["Mara"], 205)
        assert c.get(f"/api/stream/{t['id']}").content == b"music"
        assert c.get(f"/api/format/{t['id']}").json()["where"] == "A plugin" and c.get("/api/format/plug:x").status_code == 502
        track = {k: v for k, v in t.items() if k not in ("liked", "downloaded")}
        path = c.portal.call(app.state.downloads.ensure, Track(**track))
        assert c.get("/api/stream/plug:internet-archive:!!").status_code == 502
        assert Path(path).read_bytes() == b"music" and path.endswith(".mp3")


def test_the_play_counter_example(make, tmp_path):
    shutil.copytree(EXAMPLES / "play-counter", tmp_path / "data" / "plugins" / "play-counter")
    c, app = make()
    with c:
        c.put("/api/plugins/play-counter", json={"on": True})
        app.state.plugins.song_started(Track(id="yt:a", source="youtube", title="Blue"))
        for _ in range(50):
            got = c.post("/api/plugins/play-counter/ask/count", json={}).json()["answer"]
            if got["songs"]:
                break
            time.sleep(.02)
        assert got == {"songs": 1, "last": "Blue"}
        assert c.post("/api/plugins/play-counter/ask/nope", json={}).status_code == 502
