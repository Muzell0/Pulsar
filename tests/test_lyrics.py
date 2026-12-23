import asyncio
from types import SimpleNamespace

import httpx

from pulsar.lyrics import parse_lrc, to_lrc
from pulsar.whisper import group_words
from tests.conftest import yt_track
from tests.test_crossfade import needs_node, run_js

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


def test_when_each_word_is_sung():
    text = "[00:10.00] <00:10.00>Paper <00:10.60>lanterns <00:11.40>glow\n[00:14.00] Plain line"
    lines = parse_lrc(text)
    assert lines[0] == {"t": 10.0, "text": "Paper lanterns glow", "words": [[10.0, "Paper "], [10.6, "lanterns "], [11.4, "glow"]]}
    assert "words" not in lines[1]
    assert parse_lrc(to_lrc(lines)) == lines
    lines = group_words([(1.0, 1.4, "We"), (1.4, 1.8, "found"), (1.8, 2.2, "love.")])
    assert lines[0]["words"] == [[1.0, "We "], [1.4, "found "], [1.8, "love. "]]
    assert parse_lrc(to_lrc(lines))[0]["words"][1] == [1.4, "found "]


def test_move_and_write_lyrics(client):
    mock_lrclib(client, lambda req: httpx.Response(200, json={"syncedLyrics": LRC, "plainLyrics": "First line"}))
    t = song()
    client.post("/api/lyrics", json=t)
    assert client.post("/api/lyrics/nudge", json={"track_id": t["id"], "by": -0.5}).json() == {"ok": True}
    r = client.post("/api/lyrics", json=t).json()
    assert [x["t"] for x in r["lines"]] == [12.0, 14.5, 14.5, 61.6] and r["source"] == "lrclib"
    r = client.put("/api/lyrics", json={"track_id": t["id"], "lines": [{"t": 5, "text": "Two"}, {"t": 1, "text": "One"}]}).json()
    now = client.post("/api/lyrics", json=t).json()
    assert now["source"] == "yours" and [x["text"] for x in now["lines"]] == ["One", "Two"]
    client.post(f"/api/undo/{r['undo']}")
    assert client.post("/api/lyrics", json=t).json()["source"] == "lrclib"
    client.put("/api/lyrics", json={"track_id": t["id"], "plain": "Just\nwords"})
    assert client.post("/api/lyrics", json=t).json()["status"] == "plain"
    assert client.post("/api/lyrics/nudge", json={"track_id": t["id"], "by": 1}).status_code == 400
    assert client.put("/api/lyrics", json={"track_id": t["id"], "plain": "  "}).status_code == 400


def test_lyrics_in_your_language(client):
    asked = []

    def handler(req):
        from urllib.parse import parse_qs
        q = parse_qs(req.content.decode())["q"][0].split("\n")
        asked.append(q)
        assert req.url.host == "translate.googleapis.com" and req.url.params["tl"] == "en"
        words = {"Hola mundo": "Hello world", "Te quiero": "I love you", "Neon": "Neon", "Junta": "Joined"}
        joined = "\n".join(words[x] for x in q) if "Junta" not in q or len(q) == 1 else "All in one line"
        return httpx.Response(200, json=[[[joined, "", None]], None, "es"])

    mock_lrclib(client, handler)
    ask = lambda lines: client.post("/api/lyrics/translate", json={"lines": lines, "to": "en"}).json()
    r = ask(["Hola mundo", "", "Te quiero", "Hola mundo", "Neon"])
    assert r == {"from": "es", "lines": ["Hello world", "", "I love you", "Hello world", ""]}
    assert asked == [["Hola mundo", "Te quiero", "Neon"]], "the chorus is asked about once"
    ask(["Hola mundo", "", "Te quiero", "Hola mundo", "Neon"])
    assert len(asked) == 1, "and the song only once"
    assert ask(["Junta", "Te quiero", "Neon"])["lines"] == ["Joined", "I love you", ""]
    assert client.post("/api/lyrics/translate", json={"lines": ["a"], "to": "<x>"}).status_code == 422


@needs_node
def test_karaoke_words(tmp_path):
    run_js(tmp_path, """
      import assert from "node:assert/strict";
      const { wordTimes, weight } = await import("@WEB@/karaoke.js");
      assert.ok(weight("everything ") > weight("the "));
      assert.equal(weight("사랑해"), 3);
      const w = wordTimes({ t: 10, text: "Paper lanterns over the water" }, { t: 14 });
      assert.equal(w.map((x) => x[2]).join(""), "Paper lanterns over the water");
      assert.equal(w[0][0], 10);
      assert.ok(w.at(-1)[1] <= 14 && w.at(-1)[1] > 12);
      const long = wordTimes({ t: 10, text: "Go now" }, { t: 40 });
      assert.ok(long.at(-1)[1] < 13, "a long gap is the band, not the word");
      assert.deepEqual(wordTimes({ t: 1, text: "a b", words: [[1, "a "], [2, "b"]] }, { t: 5 }), [[1, 2, "a "], [2, 3.2, "b"]]);
      console.log("ok");
    """)
