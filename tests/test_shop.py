"""The plugin shop: only exactly what the list says, only on the PC, and off until turned on."""
import json
import shutil
from types import SimpleNamespace

import pytest

from pulsar import shop
from pulsar.models import Track

from .test_plugins import EXAMPLES, make  # noqa: F401

RAW = shop.RAW


class Web:
    """GitHub, from this folder."""

    def __init__(self, change=None, down=False):
        self.change, self.down, self.asked = change or {}, down, []

    async def get(self, url, **_):
        self.asked.append(url)
        assert url.startswith(RAW)
        path = url[len(RAW):]
        if path in self.change:
            return SimpleNamespace(status_code=200, content=self.change[path], json=lambda: json.loads(self.change[path]))
        f = EXAMPLES.parent.parent / path
        if self.down or not f.is_file():
            return SimpleNamespace(status_code=404, content=b"", json=dict)
        raw = shop._as_kept(f)
        return SimpleNamespace(status_code=200, content=raw, json=lambda: json.loads(raw))


def test_the_list_is_what_is_in_the_folder():
    kept = json.loads(shop.OURS.read_text("utf-8"))
    assert kept == [shop.entry(f) for f in sorted(EXAMPLES.iterdir()) if (f / "plugin.json").is_file()], "run: python -m pulsar.shop"
    assert shop.clean(kept) == kept and len(kept) >= 4


def test_add_one_then_turn_it_on(make, tmp_path):  # noqa: F811
    c, app = make()
    with c:
        app.state.shop.st = SimpleNamespace(http=Web(), plugins=app.state.plugins)
        r = c.get("/api/shop").json()
        assert r["here"] and not any(x["have"] for x in r["shop"]) and "files" not in r["shop"][0]
        done = c.post("/api/shop/song-journal").json()
        mine = next(p for p in done["plugins"] if p["id"] == "song-journal")
        assert done["added"] == "song-journal" and mine["on"] is False
        assert (tmp_path / "data/plugins/song-journal/plugin.py").read_bytes() == shop._as_kept(EXAMPLES / "song-journal/plugin.py")
        assert next(x for x in c.get("/api/shop").json()["shop"] if x["id"] == "song-journal")["have"]
        assert c.put("/api/plugins/song-journal", json={"on": True}).json()["plugins"][0]["on"]
        assert c.post("/api/plugins/song-journal/ask/read", json={}).json()["answer"] == {"pages": [], "playing": None}


def test_a_file_that_is_not_what_it_should_be_adds_nothing(make, tmp_path):  # noqa: F811
    c, app = make()
    with c:
        app.state.shop.st = SimpleNamespace(http=Web({"examples/plugins/metronome/page.js": b"evil()"}), plugins=app.state.plugins)
        r = c.post("/api/shop/metronome")
        assert r.status_code == 502 and "nothing was added" in r.json()["detail"]
        assert not (tmp_path / "data/plugins/metronome").exists()
        assert c.post("/api/shop/not-there").status_code == 502


def test_not_from_a_phone(make):  # noqa: F811
    c, _ = make("192.168.1.9")
    with c:
        assert c.post("/api/shop/metronome").status_code == 403


def test_offline_the_list_that_came_with_pulsar_is_there(make):  # noqa: F811
    c, app = make()
    with c:
        app.state.shop.st = SimpleNamespace(http=Web(down=True), plugins=app.state.plugins)
        assert len(c.get("/api/shop").json()["shop"]) >= 4


@pytest.mark.parametrize("name", ["../up.py", "/etc/x", ".hidden", "a/.b/c", "a//b", "a/../b", "a\\b", "http://x"])
def test_file_names_stay_in_the_folder(name):
    good = {"id": "x", "name": "X", "files": {"plugin.json": "0" * 64}}
    assert shop.clean([good]) and not shop.clean([{**good, "files": {**good["files"], name: "0" * 64}}])


def test_the_journal_keeps_what_you_write(make, tmp_path):  # noqa: F811
    c, app = make()
    shutil.copytree(EXAMPLES / "song-journal", tmp_path / "data/plugins/song-journal")
    with c:
        c.put("/api/plugins/song-journal", json={"on": True})
        ask = lambda name, **body: c.post(f"/api/plugins/song-journal/ask/{name}", json=body).json()["answer"]  # noqa: E731
        assert ask("write", words="nothing is playing")["pages"] == []
        song = Track(id="yt:abcdefghijk", source="youtube", title="Night Drive", artists=["Mara Vale"])
        c.post("/api/player/play", json={"tracks": [song.model_dump()], "start": 0})
        page = ask("write", words=" Rain on the bus ")["pages"][0]
        assert page["words"] == "Rain on the bus" and page["song"]["title"] == "Night Drive"
        c.put("/api/plugins/song-journal", json={"on": False})
        c.put("/api/plugins/song-journal", json={"on": True})
        assert len(ask("read")["pages"]) == 1
        assert ask("tear", at=page["at"])["pages"] == []
