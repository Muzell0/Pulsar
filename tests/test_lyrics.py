import asyncio
from types import SimpleNamespace

import httpx

from pulsar.lyrics import parse_lrc, to_lrc
from pulsar.whisper import group_words
from tests.conftest import yt_track

LRC = "[00:12.50] First line\n[00:15.00] Second line\n[00:15.00][01:02.10] Chorus"


def song(title="Blinding Lights", artist="The Weeknd", duration=200):
    t = yt_track("ly" + "".join(c for c in title if c.isalnum())[:9], title, artist, duration=duration)
    return t.model_copy(update={"album": "After Hours"}).model_dump()


def mock_lrclib(client, handler):
    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_lrc_roundtrip():
    lines = parse_lrc(LRC)
    assert [l["t"] for l in lines] == [12.5, 15.0, 15.0, 62.1]
    assert lines[-1]["text"] == "Chorus"
    assert parse_lrc(to_lrc(lines)) == lines


def test_lyrics_from_lrclib_get_then_cached(client):
    calls = []

    def handler(req):
        calls.append(req.url.path)
        assert req.url.params["track_name"] == "Blinding Lights" and req.url.params["duration"] == "200"
        assert "Pulsar" in req.headers["user-agent"]
        return httpx.Response(200, json={"syncedLyrics": LRC, "plainLyrics": "First line"})

    mock_lrclib(client, handler)
    r = client.post("/api/lyrics", json=song()).json()
    assert r["status"] == "synced" and r["source"] == "lrclib" and r["lines"][0]["text"] == "First line"
    client.post("/api/lyrics", json=song())
    assert calls == ["/api/get"]  # second time comes from the database


def test_search_fallback_picks_matching_length(client):
    def handler(req):
        if req.url.path.endswith("/get"):
            return httpx.Response(404, json={})
        return httpx.Response(200, json=[
            {"trackName": "God's Plan", "artistName": "Drake", "duration": 330, "syncedLyrics": "[00:01.00] wrong version"},
            {"trackName": "God's Plan", "artistName": "Drake", "duration": 199, "syncedLyrics": "[00:01.00] right one"},
        ])

    mock_lrclib(client, handler)
    t = yt_track("gp", "Drake - God's Plan (Official Music Video)", "DrakeVEVO", duration=200).model_dump()
    r = client.post("/api/lyrics", json=t).json()
    assert r["lines"][0]["text"] == "right one"


def test_missing_instrumental_and_offline(client):
    mock_lrclib(client, lambda req: httpx.Response(200, json={"instrumental": True}) if req.url.path.endswith("/get") else httpx.Response(200, json=[]))
    assert client.post("/api/lyrics", json=song("Interlude")).json()["status"] == "instrumental"

    mock_lrclib(client, lambda req: httpx.Response(404, json={}) if req.url.path.endswith("/get") else httpx.Response(200, json=[]))
    r = client.post("/api/lyrics", json=song("Nobody Has This")).json()
    assert r["status"] == "missing" and r["can_generate"] in (True, False)

    def down(req):
        raise httpx.ConnectError("offline")

    mock_lrclib(client, down)
    assert client.post("/api/lyrics", json=song("Offline Song")).status_code == 502
    # an outage isn't remembered as "no lyrics"
    mock_lrclib(client, lambda req: httpx.Response(200, json={"syncedLyrics": LRC}))
    assert client.post("/api/lyrics", json=song("Offline Song")).json()["status"] == "synced"


def test_group_words_into_lines():
    words = [(0.0, 0.3, "Hello"), (0.3, 0.6, "from"), (0.6, 0.9, "the"), (0.9, 1.2, "other"), (1.2, 1.5, "side."),
             (4.0, 4.3, "I"), (4.3, 4.6, "must"), (4.6, 4.9, "have"), (6.5, 6.8, "called"), (9.0, 9.2, "♪")]
    lines = group_words(words)
    assert [l["text"] for l in lines] == ["Hello from the other side.", "I must have", "called"]
    assert lines[1]["t"] == 4.0


class FakeModel:
    def transcribe(self, path, **kw):
        W = lambda s, e, w: SimpleNamespace(start=s, end=e, word=w)
        segs = [SimpleNamespace(end=5, words=[W(1, 1.4, "We"), W(1.4, 1.8, "found"), W(1.8, 2.2, "love.")]),
                SimpleNamespace(end=9, words=[W(6, 6.5, "In"), W(6.5, 7, "a"), W(7, 7.5, "hopeless"), W(7.5, 8, "place.")])]
        return iter(segs), SimpleNamespace(duration=10)


def test_whisper_makes_lyrics(client, fake_downloader, monkeypatch):
    w = client.app.state.whisper
    monkeypatch.setattr(w, "_installed", True)
    monkeypatch.setattr(w, "_load", lambda job: FakeModel())
    mock_lrclib(client, lambda req: httpx.Response(404, json={}) if req.url.path.endswith("/get") else httpx.Response(200, json=[]))
    t = song("Unreleased Demo")
    assert client.post("/api/lyrics", json=t).json()["can_generate"] is True
    assert client.post("/api/lyrics/generate", json=t).json()["job"]["status"] in ("queued", "running", "done")
    for _ in range(100):
        r = client.post("/api/lyrics", json=t).json()
        if r["status"] == "synced" or (r["job"] or {}).get("status") == "failed":
            break
        asyncio.run(asyncio.sleep(0.02))
    assert r["source"] == "whisper" and [l["text"] for l in r["lines"]] == ["We found love.", "In a hopeless place."]
    # wrong lyrics can be thrown away
    client.delete(f"/api/lyrics/{t['id']}")
    assert client.app.state.db.get_lyrics(t["id"]) is None


def test_whisper_off(client):
    client.app.state.settings.whisper_model = "off"
    assert client.post("/api/lyrics/generate", json=song()).status_code == 400
