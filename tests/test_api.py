import httpx
from fastapi.testclient import TestClient

from pulsar.app import create_app
from pulsar.config import Settings
from pulsar.routes.stream import CHUNK, _clamp_range
from pulsar.sources.youtube import to_track


# ---- library & local streaming ----------------------------------------------------
def test_library_scan_reads_tags(client):
    lib = client.get("/api/library").json()
    assert lib["total"] == 2
    by_title = {t["title"]: t for t in lib["tracks"]}
    assert by_title["Second Wind"]["artists"] == ["Artist B", "Feat C"]
    assert by_title["First Light"]["album"] == "Dawn"
    assert 1.5 < by_title["First Light"]["duration"] < 2.5


def test_library_search_and_rescan_is_incremental(client, music_dir):
    assert [t["title"] for t in client.get("/api/library?q=wind").json()["tracks"]] == ["Second Wind"]
    (music_dir / "Artist A" / "one.mp3").unlink()
    assert client.post("/api/library/rescan").json() == {"total": 1, "removed": 1, "unreadable": 0, "moved": 0}


def test_local_stream_supports_ranges(client):
    tid = client.get("/api/library?q=first").json()["tracks"][0]["id"]
    r = client.get(f"/api/stream/{tid}", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100
    assert r.headers["content-type"].startswith("audio/mpeg")


def test_unknown_local_track_is_404(client):
    assert client.get("/api/stream/local:deadbeefdeadbeef").status_code == 404
    assert client.get("/api/stream/http:evil").status_code == 400


# ---- YouTube proxy ---------------------------------------------------------------
def _mock_upstream(client, handler):
    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_youtube_proxy_bounds_open_ranges(client):
    seen = {}

    def handler(req):
        seen["range"] = req.headers.get("range")
        return httpx.Response(206, stream=httpx.ByteStream(b"abc"), headers={"Content-Range": "bytes 0-2/3"})

    _mock_upstream(client, handler)
    r = client.get("/api/stream/yt:abcdefghijk", headers={"Range": "bytes=0-"})
    assert r.status_code == 206 and r.content == b"abc"
    assert seen["range"] == f"bytes=0-{CHUNK - 1}"
    assert r.headers["content-range"] == "bytes 0-2/3"


def test_youtube_proxy_reresolves_expired_links(client, fake_yt):
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(403) if len(calls) == 1 else httpx.Response(200, stream=httpx.ByteStream(b"ok"))

    _mock_upstream(client, handler)
    r = client.get("/api/stream/yt:abcdefghijk")
    assert r.status_code == 200 and r.content == b"ok"
    assert fake_yt.forgotten == ["yt:abcdefghijk"] and len(calls) == 2


def test_youtube_proxy_gives_up_after_retry(client):
    _mock_upstream(client, lambda req: httpx.Response(403))
    assert client.get("/api/stream/yt:abcdefghijk").status_code == 502


def test_clamp_range():
    assert _clamp_range(None) is None
    assert _clamp_range("bytes=100-199") == "bytes=100-199"
    assert _clamp_range("bytes=0-") == f"bytes=0-{CHUNK - 1}"
    assert _clamp_range("bytes=0-999999999") == f"bytes=0-{CHUNK - 1}"
    assert _clamp_range("bytes=-500") == "bytes=-500"
    assert _clamp_range("garbage") is None


# ---- search, likes, player over HTTP ---------------------------------------------
def test_search_and_errors(client):
    assert len(client.get("/api/search?q=lofi").json()["tracks"]) == 3
    assert client.get("/api/search?q=boom").status_code == 502


def test_likes_roundtrip(client):
    t = client.get("/api/search?q=lofi").json()["tracks"][0]
    t.pop("liked")
    client.put("/api/likes", json=t)
    assert client.get("/api/search?q=lofi").json()["tracks"][0]["liked"] is True
    assert [x["id"] for x in client.get("/api/likes").json()["tracks"]] == [t["id"]]
    client.delete(f"/api/likes/{t['id']}")
    assert client.get("/api/likes").json()["tracks"] == []


def test_player_flow_over_http(client, fake_yt):
    tracks = [{k: v for k, v in t.items() if k != "liked"} for t in client.get("/api/search?q=x").json()["tracks"]]
    assert client.post("/api/player/play", json={"tracks": tracks, "start": 1}).json()["ok"]
    s = client.get("/api/player").json()
    assert s["index"] == 1 and s["current"]["title"] == "x 1"
    assert fake_yt.prefetched == [tracks[2]["id"]]  # next song warmed up
    client.post("/api/player/next")
    client.post("/api/player/seek", json={"value": 42})
    client.post("/api/player/volume", json={"value": 3})
    client.post("/api/player/repeat", json={"mode": "all"})
    s = client.get("/api/player").json()
    assert s["index"] == 2 and s["volume"] == 1.0 and s["repeat"] == "all"
    assert client.post("/api/player/jump", json={"index": 9}).status_code == 400
    assert client.post("/api/player/dance").status_code == 404
    assert [t["title"] for t in client.get("/api/recent").json()["tracks"]] == ["x 2", "x 1"]


def test_play_query_for_stella(client):
    r = client.post("/api/play-query", json={"query": "chill beats", "radio": True}).json()
    assert r["track"]["title"] == "chill beats 0" and r["queued"] == 4
    assert r["has_output"] is False and "no Pulsar tab" in r["say"]
    assert client.get("/api/now-playing").json()["track"]["title"] == "chill beats 0"
    assert client.post("/api/play-query", json={"query": "nothing"}).status_code == 404


# ---- auth ------------------------------------------------------------------------------
def test_token_required_when_set(tmp_path, fake_yt):
    s = Settings(music_dirs=[], data_dir=tmp_path / "d", token="s3cret")
    with TestClient(create_app(s, youtube=fake_yt, scan_on_start=False)) as c:
        assert c.get("/api/player").status_code == 401
        assert c.get("/api/player", headers={"X-Pulsar-Token": "nope"}).status_code == 401
        assert c.get("/api/player", headers={"X-Pulsar-Token": "s3cret"}).status_code == 200
        assert c.get("/api/player?token=s3cret").status_code == 200
        assert c.get("/").status_code == 200  # the page itself loads, then asks for the token


# ---- YouTube result parsing -------------------------------------------------------
def test_to_track_from_search_and_watch_shapes():
    search_item = {
        "videoId": "dQw4w9WgXcQ", "title": "Song", "artists": [{"name": "A"}, {"name": "B"}],
        "album": {"name": "LP"}, "duration_seconds": 213,
        "thumbnails": [{"url": "https://lh3.googleusercontent.com/x=w60-h60-l90", "width": 60},
                       {"url": "https://lh3.googleusercontent.com/x=w120-h120-l90", "width": 120}],
    }
    t = to_track(search_item)
    assert t.id == "yt:dQw4w9WgXcQ" and t.artists == ["A", "B"] and t.album == "LP"
    assert t.duration == 213 and t.cover.endswith("=w544-h544-l90")

    watch_item = {"videoId": "dQw4w9WgXcQ", "title": "Song", "length": "3:33", "thumbnail": [], "artists": []}
    t = to_track(watch_item)
    assert t.duration == 213 and t.cover == "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
    assert to_track({"title": "no id"}) is None


def test_any_device_can_pick_the_speaker(client):
    p = client.app.state.player
    p.connect("laptop", "Laptop")
    p.connect("phone", "Phone")
    assert client.post("/api/player/output", headers={"X-Pulsar-Client": "phone"}).status_code == 200
    assert p.output == "phone"
    client.post("/api/player/output", json={"client": "laptop"}, headers={"X-Pulsar-Client": "phone"})
    assert p.output == "laptop"
    assert client.post("/api/player/output", json={"client": "toaster"}).status_code == 400
    assert client.post("/api/player/output").status_code == 400


def test_refused_stream_falls_back_to_yt_dlp_download(client, fake_downloader):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(403)

    _mock_upstream(client, handler)
    r = client.get("/api/stream/yt:abcdefghijk", headers={"Range": "bytes=0-"})
    assert r.status_code == 206 and r.headers["content-type"] == "audio/mpeg"   # played from the cache
    assert client.app.state.youtube.download_mode is True
    assert fake_downloader == ["yt:abcdefghijk"] and len(calls) == 2
    # the next song skips the doomed direct attempt entirely
    client.get("/api/stream/yt:bbbbbbbbbbb")
    assert len(calls) == 2 and fake_downloader[-1] == "yt:bbbbbbbbbbb"


def test_download_mode_streams_while_downloading(client, monkeypatch):
    """In download mode the song starts as soon as bytes arrive, not when the download ends."""
    import asyncio as aio
    import time as t
    from pulsar.models import Track
    from pulsar.routes.stream import _follow
    dl = client.app.state.downloads
    data = bytes(range(256)) * 4096  # 1 MB, arriving over about 1.2 s

    def slow(track):
        dest = dl.folder / f"{track.id.replace(':', '_')}.m4a"
        dl._progress(track.id, {"status": "downloading", "filename": str(dest)})
        with open(dest, "wb") as f:
            for i in range(0, len(data), 128 * 1024):
                f.write(data[i:i + 128 * 1024]); f.flush()
                t.sleep(0.15)
        return str(dest), dest.stat().st_size

    monkeypatch.setattr(dl, "_download_blocking", slow)

    async def run():
        track = Track(id="yt:ccccccccccc", source="youtube", title="x")
        started = t.monotonic()
        path, task = await dl.growing(track)
        ready_at = t.monotonic() - started
        assert path and not task.done() and ready_at < 0.6
        body = b"".join([chunk async for chunk in _follow(path, task)])
        assert body == data
        await dl.ensure(track)

    aio.run(run())
    # once complete it's a normal (seekable) file
    client.app.state.youtube.download_mode = True
    r = client.get("/api/stream/yt:ccccccccccc", headers={"Range": "bytes=100-199"})
    assert r.status_code == 206 and r.content == data[100:200]


def test_queue_only_sent_when_it_changes():
    import asyncio as aio
    from pulsar.player import Player
    from pulsar.models import Track

    async def run():
        p = Player()
        c = p.connect("a", "PC")
        p.set_output("a") if hasattr(p, "set_output") else None
        tracks = [Track(id=f"yt:{i:011d}", source="youtube", title=str(i)) for i in range(3)]
        p.play(tracks, 0)
        msgs = []
        while not c.queue.empty():
            msgs.append(c.queue.get_nowait())
        assert "queue" in msgs[-1]["state"]
        p.pause()
        m = c.queue.get_nowait()
        assert "queue" not in m["state"] and m["state"]["queue_rev"] == msgs[-1]["state"]["queue_rev"]
        assert "queue" in p.snapshot()

    aio.run(run())


# ---- cover pass-through (for reading a cover's colors) ---------------------------
def test_art_passes_known_cover_hosts_through(client):
    _mock_upstream(client, lambda req: httpx.Response(200, content=b"PNGDATA", headers={"content-type": "image/png"}))
    r = client.get("/api/art", params={"u": "https://i.ytimg.com/vi/abc/hqdefault.jpg"})
    assert r.status_code == 200 and r.content == b"PNGDATA"
    assert r.headers["content-type"] == "image/png"


def test_art_refuses_other_hosts_and_non_images(client):
    _mock_upstream(client, lambda req: httpx.Response(200, text="<html>", headers={"content-type": "text/html"}))
    assert client.get("/api/art", params={"u": "https://example.com/a.jpg"}).status_code == 400
    assert client.get("/api/art", params={"u": "http://i.ytimg.com/a.jpg"}).status_code == 400
    assert client.get("/api/art", params={"u": "https://evilytimg.com/a.jpg"}).status_code == 400
    assert client.get("/api/art", params={"u": "http://127.0.0.1:8765/api/settings"}).status_code == 400
    assert client.get("/api/art", params={"u": "https://i.ytimg.com/a.jpg"}).status_code == 502
