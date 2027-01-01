"""Podcasts (feeds, playing, new episodes) and audiobooks (chapters, bookmarks, where you were)."""
import asyncio
import shutil
import subprocess
import time
from email.utils import formatdate

import httpx
import pytest
from fastapi.testclient import TestClient

from pulsar import books, podcasts, webfetch
from pulsar.app import create_app
from pulsar.config import Settings
from pulsar.models import Track
from pulsar.player import Player

from .conftest import FakeSoundCloud, FakeYouTube

FEED = "https://shows.test/feed.xml"
AUDIO = b"ID3" + bytes(range(256)) * 40


def feed(n=3, extra="", base=None):
    now = base or time.time()
    items = "".join(f"""<item><title>Episode {i} &amp; more</title><guid>g{i}</guid><pubDate>{formatdate(now - (n - i) * 86400)}</pubDate>
      <enclosure url="https://cdn.shows.test/{i}.mp3" type="audio/mpeg" length="1"/><itunes:duration>{['45:00', '1:02:03', '600'][i % 3]}</itunes:duration>
      <description><![CDATA[<p>Hello <b>there</b></p><script>alert(1)</script>0:00 Intro<br>5:00 - The middle<br>(9:30) The end]]></description></item>""" for i in range(n))
    return f"""<?xml version="1.0"?><rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel><title>Night Talk</title><itunes:author>Mara</itunes:author>
      <description>About &lt;i&gt;things&lt;/i&gt;</description><itunes:image href="https://shows.test/c.jpg"/><itunes:explicit>no</itunes:explicit>{items}{extra}</channel></rss>""".encode()


class Net:
    def __init__(self):
        self.feed, self.asked, self.etag = feed(), [], None

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.asked.append(req)
        url = str(req.url)
        if url == FEED:
            if self.etag and req.headers.get("if-none-match") == self.etag:
                return httpx.Response(304)
            return httpx.Response(200, content=self.feed, headers={"etag": self.etag} if self.etag else {})
        if url.startswith("https://cdn.shows.test/"):
            return httpx.Response(302, headers={"location": "https://files.test/a.mp3"})
        if url == "https://files.test/a.mp3":
            if rg := req.headers.get("range"):
                a, _, b = rg[6:].partition("-")
                a, b = int(a), min(int(b or len(AUDIO) - 1), len(AUDIO) - 1)
                return httpx.Response(206, stream=httpx.ByteStream(AUDIO[a:b + 1]), headers={"content-type": "audio/mpeg", "content-range": f"bytes {a}-{b}/{len(AUDIO)}"})
            return httpx.Response(200, stream=httpx.ByteStream(AUDIO), headers={"content-type": "audio/mpeg"})
        if req.url.host == "itunes.apple.com":
            return httpx.Response(200, json={"results": [{"feedUrl": FEED, "collectionName": "Night Talk", "artistName": "Mara", "artworkUrl600": "https://shows.test/c.jpg"}, {"collectionName": "No feed"}]})
        return httpx.Response(404)


@pytest.fixture
def world(tmp_path, monkeypatch):
    net = Net()
    monkeypatch.setattr(webfetch, "is_public", lambda host, port: host.endswith(".test"))
    music = tmp_path / "music"
    music.mkdir()
    app = create_app(Settings(music_dirs=[music], data_dir=tmp_path / "data", path=tmp_path / "p.toml"), youtube=FakeYouTube(), soundcloud=FakeSoundCloud(), scan_on_start=False)
    with TestClient(app) as c:
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(net))
        yield c, app, net, music


def test_reading_a_feed():
    show, eps = podcasts.read_feed(feed(), FEED)
    assert (show["title"], show["author"], show["about"], show["cover"]) == ("Night Talk", "Mara", "About things", "https://shows.test/c.jpg")
    assert [e["title"] for e in eps] == ["Episode 2 & more", "Episode 1 & more", "Episode 0 & more"]
    assert [e["duration"] for e in eps] == [600, 3723, 2700] and eps[0]["explicit"] is False
    assert "alert" not in eps[0]["about"] and "<" not in eps[0]["about"]
    assert [c["title"] for c in podcasts.chapters(eps[0]["about"], 600)] == ["Intro", "The middle", "The end"]
    assert podcasts.chapters("0:00 a\n5:00 b\n3:00 c", 900) == [] and podcasts.chapters("see 5:00 ok", 900) == []


@pytest.mark.parametrize("raw", [b"<html><p>nope", b'<!DOCTYPE x [<!ENTITY a "b">]><rss><channel/></rss>', b"<rss/>"])
def test_not_a_feed(raw):
    with pytest.raises(podcasts.PodcastError):
        podcasts.read_feed(raw, FEED)


def test_only_the_public_internet(monkeypatch):
    for host in ("127.0.0.1", "192.168.1.1", "169.254.169.254", "::1", "100.64.0.1", "localhost"):
        assert not webfetch.is_public(host, 80), host
    assert webfetch.is_public("1.1.1.1", 443)
    for url in ("file:///etc/passwd", "ftp://x.test/a", "http://user:pw@x.test/", "http://127.0.0.1:8765/api", "https:///x"):
        with pytest.raises(webfetch.NotPublic):
            asyncio.run(webfetch.check(url))

    async def bounced():
        http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": "http://192.168.1.1/admin"})))
        await webfetch.get(http, "https://1.1.1.1/a")
    with pytest.raises(webfetch.NotPublic):
        asyncio.run(bounced())


def test_find_follow_and_play(world):
    c, app, net, _ = world
    s = c.get("/api/podcasts/search?q=night").json()["shows"]
    assert len(s) == 1 and not s[0]["followed"]
    pid = c.post("/api/podcasts", json={"url": s[0]["url"]}).json()["id"]
    assert c.get("/api/podcasts").json()["shows"] == []  # only looked at
    c.put(f"/api/podcasts/{pid}", json={"follow": True})
    d = c.get("/api/podcasts").json()
    assert [x["title"] for x in d["shows"]] == ["Night Talk"] and len(d["new"]) == 3
    assert c.get("/api/library/summary").json()["podcasts"] == 1
    t = d["new"][1]["track"]
    assert t["spoken"] and t["source"] == "podcast" and t["artists"] == ["Night Talk"]
    r = c.get(f"/api/stream/{t['id']}", headers={"Range": "bytes=10-19"})
    assert r.status_code == 206 and r.content == AUDIO[10:20] and r.headers["content-range"].endswith(str(len(AUDIO)))
    assert c.get("/api/stream/pod:nothere").status_code == c.get("/api/format/pod:nothere").status_code == 404
    hears = c.get(f"/api/format/{t['id']}").json()
    assert "Night Talk" in hears["where"] and hears["words"] == "MP3"
    about = c.get(f"/api/spoken/{t['id']}").json()
    assert about["page"] == f"#/podcast/{pid}" and len(about["chapters"]) == 3
    assert c.post("/api/lyrics", json=t).json()["source"] in ("none", None)


def test_where_you_stopped_and_played(world):
    c, app, _, _ = world
    pid = c.post("/api/podcasts", json={"url": FEED}).json()["id"]
    c.put(f"/api/podcasts/{pid}", json={"follow": True})
    e = c.get(f"/api/podcasts/{pid}").json()["episodes"][1]
    t = Track(**{k: v for k, v in e["track"].items() if k in Track.model_fields})
    p = app.state.player
    before = app.state.db.history_count() if hasattr(app.state.db, "history_count") else None
    p.connect("pc", "PC") if hasattr(p, "connect") else None
    p.output = "pc"
    p.play([t], 0, "pc")
    p.seek(300)
    p._save_resume()
    d = c.get("/api/podcasts").json()
    assert [x["id"] for x in d["going"]] == [t.id] and d["going"][0]["position"] == 300 and t.id not in [x["id"] for x in d["new"]]
    p._save_resume(finished=True)
    d = c.get("/api/podcasts").json()
    assert not d["going"] and t.id not in [x["id"] for x in d["new"]]
    c.put(f"/api/episodes/{t.id}", json={"heard": False})
    assert len(c.get("/api/podcasts").json()["new"]) == 3
    with app.state.db.conn() as x:
        assert x.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 0  # not music
    assert before in (None, 0)


def test_new_episodes(world):
    c, app, net, _ = world
    pid = c.post("/api/podcasts", json={"url": FEED}).json()["id"]
    c.put(f"/api/podcasts/{pid}", json={"follow": True})
    pods, told = app.state.podcasts, []
    pods.on_new = told.append
    asyncio.run(pods.check())
    assert not told  # looked at a moment ago
    net.feed = feed(4)
    with app.state.db.conn() as x:
        x.execute("UPDATE podcasts SET checked_at = 0")
    c.portal.call(pods.check)
    assert [e["title"] for e in told[0]] == ["Episode 3 & more"] and told[0][0]["show"] == "Night Talk"
    net.feed = b"broken"
    assert c.post(f"/api/podcasts/{pid}/refresh").status_code == 502
    s = c.get(f"/api/podcasts/{pid}").json()
    assert s["error"] and len(s["episodes"]) == 4 and s["followed"]  # nothing lost


def test_bringing_shows(world):
    c, _, _, _ = world
    text = f'<opml><body><outline text="x"><outline type="rss" xmlUrl="{FEED}"/><outline xmlUrl="https://gone.test/f"/></outline></body></opml>'
    assert c.post("/api/podcasts/file", json={"text": text}).json() == {"added": 1, "missed": ["https://gone.test/f"]}
    assert c.post("/api/podcasts/file", json={"text": "hello"}).status_code == 502


def test_downloading_an_episode(world):
    c, app, _, _ = world
    pid = c.post("/api/podcasts", json={"url": FEED}).json()["id"]
    t = c.get(f"/api/podcasts/{pid}").json()["episodes"][0]["track"]
    t = Track(**{k: v for k, v in t.items() if k in Track.model_fields})
    path = c.portal.call(app.state.downloads.ensure, t)
    assert open(path, "rb").read() == AUDIO and not list(app.state.downloads.folder.glob("*.part"))
    assert c.get(f"/api/stream/{t.id}").content == AUDIO


# ---------- audiobooks ----------
META = """;FFMETADATA1
title=The Long Night
artist=Ann Author
album=The Long Night
[CHAPTER]
TIMEBASE=1/1000
START=0
END=4000
title=One\\; the start
[CHAPTER]
TIMEBASE=1/1000
START=4000
END=9000
title=Two
"""


def test_reading_chapters():
    assert books.read_chapters(META) == [{"start": 0, "end": 4, "title": "One; the start"}, {"start": 4, "end": 9, "title": "Two"}]
    assert books.read_chapters(";FFMETADATA1\ntitle=x") == []


def add(app, *rows):
    app.state.db.upsert_local([{"id": f"local:{i}", "path": p, "mtime": 1, "title": t, "artists": ["Ann Author"], "album": al, "duration": d, "has_cover": 0} for i, p, t, al, d in rows])


def test_which_files_are_books(world):
    c, app, _, _ = world
    add(app, ("a", "C:\\Music\\song.mp3", "Song", "LP", 200), ("b", "C:\\Music\\Audiobooks\\Dune\\10.mp3", "Ten", "Dune", 1800), ("c", "C:\\Music\\Audiobooks\\Dune\\2.mp3", "Two", "Dune", 1800),
        ("d", "/m/long.M4B", "Long one", "", 9000), ("e", "/m/tales/1.mp3", "Tale", "Tales", 900), ("f", "/m/tales2/1.mp3", "Not", "Other", 900))
    assert [t["title"] for t in c.get("/api/library").json()["tracks"]] == ["Song", "Not", "Tale"] and c.get("/api/library").json()["total"] == 3
    assert c.put("/api/books", json={"track": "local:e", "yes": True}).json()["ok"]
    got = {b["title"]: b for b in c.get("/api/books").json()["books"]}
    assert set(got) == {"Dune", "Long one", "Tales"} and got["Dune"]["duration"] == 3600
    b = c.get(f"/api/books/{got['Dune']['id']}").json()
    assert [t["title"] for t in b["tracks"]] == ["Two", "Ten"] and b["tracks"][0]["spoken"]  # 2 before 10
    c.put("/api/books", json={"track": "local:b", "yes": False})
    assert "Dune" not in [x["title"] for x in c.get("/api/books").json()["books"]]
    assert c.put("/api/books", json={"track": "local:zz"}).status_code == 404
    assert app.state.db.local_track("local:d").spoken and not app.state.db.local_track("local:a").spoken


def test_a_book_remembers(world):
    c, app, _, _ = world
    add(app, ("a", "/m/audiobooks/x/1.mp3", "One", "X", 1000), ("b", "/m/audiobooks/x/2.mp3", "Two", "X", 1000))
    bid = c.get("/api/books").json()["books"][0]["id"]
    a, b = (app.state.db.local_track(f"local:{i}") for i in "ab")
    on = app.state.player.on_spoken
    on(a, 400, False)
    assert c.get(f"/api/books/{bid}").json()["on"] == {"i": 0, "position": 400}
    on(a, 1000, True)
    d = c.get(f"/api/books/{bid}").json()
    assert d["on"] == {"i": 1, "position": 0} and d["heard"] == 1000
    on(b, 1000, True)
    assert c.get(f"/api/books/{bid}").json()["done"]
    c.delete(f"/api/books/{bid}/spot")
    assert c.get(f"/api/books/{bid}").json()["heard"] == 0
    m = c.post("/api/bookmarks", json={"track": "local:b", "position": 77.7}).json()
    assert [(x["i"], x["position"]) for x in c.get(f"/api/books/{bid}").json()["marks"]] == [(1, 77.7)]
    c.delete(f"/api/bookmarks/{m['id']}")
    assert not c.get("/api/spoken/local:b").json()["marks"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_a_real_m4b(world, tmp_path):
    c, app, _, music = world
    (tmp_path / "m.txt").write_text(META)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=9", "-i", str(tmp_path / "m.txt"), "-map_metadata", "1", "-c:a", "aac", "-f", "mp4", str(music / "night.m4b")], check=True)
    c.post("/api/library/rescan")
    b = c.get("/api/books").json()["books"][0]
    assert b["title"] == "The Long Night" and b["authors"] == ["Ann Author"]
    d = c.get(f"/api/books/{b['id']}").json()
    assert [p["title"] for p in d["parts"]] == ["One; the start", "Two"]
    assert c.get(f"/api/stream/{d['tracks'][0]['id']}").headers["content-type"] == "audio/mp4"


def spoken(i, source="local"):
    return Track(id=f"{'local' if source == 'local' else 'pod'}:{i}", source=source, title=str(i), artists=["A"], duration=900, spoken=True)


def test_the_player_with_spoken():
    p = Player()
    p.output, p.shuffle, p.autoplay = "pc", True, True
    asked = []
    p.on_autoplay = asked.append
    p.play([spoken(i) for i in range(8)], 2, "pc", at=120)
    assert [t.title for t in p.queue] == list("01234567") and p.index == 2 and 119 < p.live_position() < 122
    p.play([spoken(1)], 0, "pc")
    assert not asked  # nothing gets added after it
    p.playing, p.position, p.position_at, p.sleep_at = True, 200, time.time(), time.time() - 1
    p.check_sleep()
    assert not p.playing and 168 < p.position < 172  # back 30 seconds
