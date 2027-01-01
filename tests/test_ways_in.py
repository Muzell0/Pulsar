"""TIDAL (against a stand-in of its API), music you download, and the list Claude reads out of another app."""
import json
import os
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from pulsar import incoming, tidal
from pulsar.app import create_app
from pulsar.config import Settings, load_settings, save_settings
from pulsar.importers import Wanted
from pulsar.models import Track

from .conftest import FakeSoundCloud, FakeYouTube


def track(i, title, artist, **more):
    return {"type": "tracks", "id": str(i), "attributes": {"title": title, "duration": "PT3M20S", "explicit": False, **more}, "relationships": {"artists": {"data": [{"type": "artists", "id": f"a{artist}"}]}, "albums": {"data": [{"type": "albums", "id": "b1"}]}}}


def page(rows, cursor=None):
    return {"data": [{"type": "tracks", "id": r["id"], "meta": {"addedAt": f"2020-01-0{n + 1}T00:00:00Z"}} for n, r in enumerate(rows)],
            "included": [*rows, *({"type": "artists", "id": f"a{n}", "attributes": {"name": n}} for n in ("Mara", "Novak")), {"type": "albums", "id": "b1", "attributes": {"title": "LP"}}],
            "links": {"meta": {"nextCursor": cursor}} if cursor else {}}


class Api:
    def __init__(self):
        self.posts, self.refreshed, self.limited, self.there = [], 0, 1, []

    def __call__(self, req):
        path, q = req.url.path, req.url.params
        if req.url.host == "auth.tidal.com":
            form = dict(x.split("=") for x in req.content.decode().split("&"))
            assert "client_secret" not in form and form["client_id"] == "client12345"
            self.refreshed += form["grant_type"] == "refresh_token"
            return httpx.Response(200, json={"access_token": "tok", "refresh_token": "ref", "expires_in": 3600})
        assert req.headers["authorization"] == "Bearer tok"
        path = path.removeprefix("/v2")
        if path == "/users/me":
            return httpx.Response(200, json={"data": {"id": "1", "type": "users", "attributes": {"username": "alex", "country": "US"}}})
        if path == "/userCollectionTracks/me/relationships/items":
            if self.limited:
                self.limited -= 1
                return httpx.Response(429, headers={"retry-after": "0"})
            return httpx.Response(200, json=page([track(2, "Two", "Novak", version="Live")]) if q.get("page[cursor]") else page([track(1, "One", "Mara")], "next"))
        if path == "/playlists" and req.method == "GET":
            assert q["filter[owners.id]"] == "me"
            return httpx.Response(200, json={"data": [{"type": "playlists", "id": i, "attributes": {"name": n, "createdAt": "2019-03-01T10:00:00Z", "numberOfTrackItems": c}} for i, n, c in (("p1", "Night", 1), ("p2", "Empty", 0), ("made", "Copy", 1))]})
        if path == "/playlists":
            self.posts.append(json.loads(req.content))
            return httpx.Response(201, json={"data": {"id": "made", "type": "playlists"}})
        if path == "/playlists/made/relationships/items":
            if req.method == "POST":
                self.there += [x["id"] for x in json.loads(req.content)["data"]]
                return httpx.Response(201)
            return httpx.Response(200, json=page([track(i, "x", "Mara") for i in self.there]))
        if path.startswith("/playlists/p1/"):
            return httpx.Response(200, json=page([track(3, "Three", "Mara")]))
        if path.startswith("/searchResults/"):
            words = path.split("/")[2]
            return httpx.Response(200, json=page([track(9, "Hello", "Mara"), track(8, "Hello (Karaoke)", "Novak")] if "Hello" in words else [track(7, "Something else", "Novak")]))
        return httpx.Response(404)


@pytest.fixture
def world(tmp_path):
    music = tmp_path / "music"
    music.mkdir()
    app = create_app(Settings(music_dirs=[music], data_dir=tmp_path / "data", path=tmp_path / "p.toml"), youtube=FakeYouTube(), soundcloud=FakeSoundCloud(), scan_on_start=False)
    fake = Api()
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as c:
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
        yield c, app, fake


def sign_in(c, app, monkeypatch):
    monkeypatch.setattr("webbrowser.open", lambda url: True)
    assert c.post("/api/tidal/connect").status_code == 400
    assert c.put("/api/tidal/client", json={"client_id": "no spaces please"}).status_code == 400
    c.put("/api/tidal/client", json={"client_id": "client12345"})
    url = httpx.URL(c.post("/api/tidal/connect").json()["url"])
    assert url.params["code_challenge_method"] == "S256" and url.params["redirect_uri"].endswith("/api/tidal/callback")
    app.state.platforms.bring_in = lambda *a, **k: None
    assert "expired" in c.get("/api/tidal/callback?code=x&state=wrong").text
    url = httpx.URL(c.post("/api/tidal/connect").json()["url"])
    assert "Connected as alex" in c.get(f"/api/tidal/callback?code=x&state={url.params['state']}").text


def test_reading_tidal(world, monkeypatch):
    c, app, fake = world
    sign_in(c, app, monkeypatch)
    s = c.get("/api/platforms").json()
    assert s["tidal"]["connected"] and "tidal" in s["follow"] and c.get("/api/library/summary").json()["tidal"]
    t = app.state.platforms.tidal
    t._token["expires_at"] = 0
    liked, lists = c.portal.call(t.library, {"made"})
    assert fake.refreshed == 1
    assert [(w.title, w.artists, w.album, w.duration) for w in liked] == [("One", ["Mara"], "LP", 200), ("Two (Live)", ["Novak"], "LP", 200)] and liked[0].added_at
    assert [(x.name, x.url) for x in lists] == [("Night", "https://tidal.com/playlist/p1")] and lists[0].made_at
    c.post("/api/tidal/disconnect")
    assert not c.get("/api/platforms").json()["tidal"]["connected"] and not t.path.exists()


def test_a_copy_on_tidal(world, monkeypatch):
    c, app, fake = world
    db = app.state.db
    pid = db.create_playlist("Gym", tracks=[Track(id="yt:1", source="youtube", title="Hello", artists=["Mara"], duration=200), Track(id="yt:2", source="youtube", title="Nowhere", artists=["Zed"], duration=100)])
    assert c.post(f"/api/platforms/copies/{pid}/tidal").status_code == 409
    sign_in(c, app, monkeypatch)
    pl = app.state.platforms

    async def copy():
        await pl.copy(pid, "tidal").task
    c.portal.call(copy)
    job = pl.jobs[pid, "tidal"]
    assert (job.status, job.added, job.missed) == ("done", 1, ["Nowhere by Zed"]) and fake.there == ["9"]
    assert fake.posts[0]["data"]["attributes"]["name"] == "Gym"
    assert pl.copies(pid)["tidal"]["url"] == "https://tidal.com/playlist/made" and pl.copy_ids("tidal") == {"made"}
    c.portal.call(copy)
    assert fake.there == ["9"] and len(fake.posts) == 1  # nothing twice


def test_lengths_and_settings(tmp_path):
    assert [tidal.seconds(x) for x in ("PT3M20S", "PT1H", "PT45.5S", "", None, "soon")] == [200, 3600, 45.5, None, None, None]
    s = Settings(path=tmp_path / "p.toml", tidal_client_id="abc")
    assert load_settings(save_settings(s)).tidal_client_id == "abc"


# ---------- music you download ----------
@pytest.fixture(scope="module")
def album(tmp_path_factory):
    if not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg")
    d = tmp_path_factory.mktemp("album")
    for i in (1, 2):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", "-metadata", f"title=Song {i}", "-metadata", "artist=Mara: Vale", "-metadata", "album=Night?", str(d / f"Mara - Night - 0{i} Song {i}.flac")], check=True)
    with zipfile.ZipFile(d / "Mara - Night.zip", "w") as z:
        z.write(d / "Mara - Night - 01 Song 1.flac", "../../../evil/01.flac")
        z.write(d / "Mara - Night - 02 Song 2.flac", "02.flac")
        z.writestr("cover.jpg", b"pic")
        z.writestr("run.exe", b"no")
        z.writestr("broken.mp3", b"not music")
    return d


def test_a_zip_from_a_store(tmp_path, album):
    root = tmp_path / "in"
    out = incoming.unpack(album / "Mara - Night.zip", root)
    assert sorted(p.relative_to(root).as_posix() for p in out) == ["Mara Vale/Night/01.flac", "Mara Vale/Night/02.flac"]
    assert sorted(p.name for p in root.rglob("*") if p.is_file()) == ["01.flac", "02.flac", "cover.jpg"]  # nothing else, nowhere else
    with zipfile.ZipFile(tmp_path / "docs.zip", "w") as z:
        z.writestr("a.txt", "x")
    with pytest.raises(incoming.NoMusic):
        incoming.unpack(tmp_path / "docs.zip", root)
    assert incoming.safe("con") == "con_" and incoming.safe("a/b: c.") == "a b c"


def test_new_music_in_downloads(world, tmp_path, album):
    c, app, _ = world
    box, told = tmp_path / "Downloads", []
    box.mkdir()
    inc = app.state.incoming
    inc.folder, inc.on_new = lambda: box, lambda tracks, name: told.append((name, [t.title for t in tracks]))
    shutil.copyfile(album / "Mara - Night - 01 Song 1.flac", box / "old.flac")
    inc.look()
    time.sleep(0.05)
    assert c.put("/api/incoming", json={"on": True}).json() == {"on": True, "folder": str(box)}
    shutil.copyfile(album / "Mara - Night.zip", box / "Mara - Night.zip")
    (box / "other.zip").write_bytes(b"not a zip")
    inc.look()
    assert not told  # it may still be coming in
    inc.look()
    assert told == [("Mara - Night.zip", ["Song 1", "Song 2"])]
    assert (box / "Mara - Night.zip").exists()  # yours stays
    inc.look()
    inc.look()
    assert len(told) == 1 and c.get("/api/library").json()["total"] == 2
    c.post("/api/library/rescan")
    assert c.get("/api/library").json()["total"] == 2


def test_dropping_a_zip(world, album):
    c, app, _ = world
    r = c.post("/api/files/drop", files=[("files", ("x.zip", (album / "Mara - Night.zip").read_bytes())), ("files", ("y.zip", b"no"))]).json()
    assert [t["title"] for t in r["tracks"]] == ["Song 1", "Song 2"] and r["skipped"] == ["y.zip"]


# ---------- what Claude read ----------
@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_an_answer_with_words_around_it(tmp_path):
    web = Path(os.path.abspath("pulsar/web/js/answer.js")).as_uri()
    (tmp_path / "t.mjs").write_text("""
const { readAnswer, claudePrompt } = await import(process.argv[2]);
const a = readAnswer('Here you go {part 1}:\\n```json\\n{"platform":"amazon","liked":[{"title":"A } \\\\" {"}],"playlists":[{"name":"P","songs":[{"title":"1"}]}]}\\n```\\nPart 2: {"playlists":[{"name":"P","songs":[{"title":"2"}]}]} Done {}');
console.log(JSON.stringify([a, readAnswer("nothing {here"), readAnswer('{"liked":[]}'), claudePrompt("pandora").includes("www.pandora.com")]));
""")
    r = subprocess.run(["node", str(tmp_path / "t.mjs"), web], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got == [{"platform": "amazon", "liked": [{"title": 'A } " {'}], "playlists": [{"name": "P", "songs": [{"title": "1"}, {"title": "2"}]}]}, None, None, True]


def test_wanted_is_what_the_importer_takes():
    assert tidal.songs(page([track(1, "One", "Mara")]))[0][1] == Wanted("One", ["Mara"], "LP", 200, added_at=1577836800)
