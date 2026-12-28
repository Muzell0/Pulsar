"""What a line means, names for a playlist (your own Claude key), and words to learn from songs."""
import json
import types

import anthropic
import httpx2
import pytest

from pulsar import brain, vocab
from pulsar.brain import BrainError, Cover, Meaning, Names
from tests.conftest import yt_track
from tests.test_out import node

KEY = "sk-ant-" + "a" * 40


def model(i, name, line, ok=True):
    yes, no = types.SimpleNamespace(supported=True), types.SimpleNamespace(supported=False)
    return types.SimpleNamespace(id=i, display_name=name, line=line, lifecycle="active", capabilities=types.SimpleNamespace(structured_outputs=yes, effort=yes if ok else no))


class Claude:
    """Stands in for Anthropic's client."""
    def __init__(self):
        self.asked, self.answer, self.stop, self.fail = [], None, "end_turn", None
        self.models = types.SimpleNamespace(list=self._list)
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(parse=self._parse))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def _list(self, **k):
        if self.fail:
            raise self.fail
        for m in (model("small-2", "Small 2", "haiku"), model("big-2", "Big 2", "opus"), model("old-1", "Old", "opus", False)):
            yield m

    async def _parse(self, **k):
        self.asked.append(k)
        if self.fail:
            raise self.fail
        return types.SimpleNamespace(stop_reason=self.stop, parsed_output=self.answer)


def broke(cls, status, message="no"):
    return cls(message, response=httpx2.Response(status, request=httpx2.Request("POST", "https://x.test")), body=None)


@pytest.fixture
def claude(client, monkeypatch):
    c = Claude()
    client.app.state.brain._client = lambda key: c
    return c


def test_a_key_is_checked_and_never_comes_back(client, claude, tmp_path):
    assert client.post("/api/brain/line", json={"title": "A", "lines": ["hello"], "at": 0}).status_code == 409
    assert client.put("/api/brain", json={"key": "hello"}).status_code == 400
    claude.fail = broke(anthropic.AuthenticationError, 401)
    assert "doesn't know that key" in client.put("/api/brain", json={"key": KEY}).json()["detail"]
    assert client.get("/api/brain").json()["on"] is False
    claude.fail = None
    r = client.put("/api/brain", json={"key": KEY})
    assert r.json()["model"] == "big-2" and [m["id"] for m in r.json()["models"]] == ["small-2", "big-2"] and KEY not in r.text
    assert client.put("/api/brain", json={"model": "small-2"}).json()["model"] == "small-2" and client.put("/api/brain", json={"model": "x"}).status_code == 400
    from pulsar.safe import FILES
    assert client.app.state.brain.file.name not in FILES
    assert client.put("/api/brain", json={"key": ""}).json()["on"] is False and not client.app.state.brain.file.exists()


def test_what_a_line_means_is_asked_once(client, claude):
    client.put("/api/brain", json={"key": KEY})
    claude.answer = Meaning(meaning="They miss home.", story="", sure=False)
    body = {"title": "Song", "artist": "Mara Vale", "lines": [f"line {i}" for i in range(60)], "at": 30}
    assert client.post("/api/brain/line", json=body).json() == {"meaning": "They miss home.", "story": "", "sure": False}
    client.post("/api/brain/line", json=body)
    assert len(claude.asked) == 1 and client.get("/api/brain").json()["asked"] == 1
    said = claude.asked[0]["messages"][0]["content"]
    assert "Explain this line: line 30" in said and "line 16\n" in said and "line 15\n" not in said  # only the lines around it
    assert client.post("/api/brain/line", json={**body, "at": 99}).status_code == 400


@pytest.mark.parametrize("fail,stop,said", [
    (broke(anthropic.RateLimitError, 429), "end_turn", "busy"), (broke(anthropic.BadRequestError, 400, "Your credit balance is too low"), "end_turn", "no credit"),
    (None, "refusal", "rather not"), (None, "max_tokens", "garbled"), (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x.test")), "end_turn", "Couldn't reach"),
    (ValueError("not json"), "end_turn", "garbled")])
def test_when_claude_cant_answer(client, claude, fail, stop, said):
    client.put("/api/brain", json={"key": KEY})
    claude.fail, claude.stop, claude.answer = fail, stop, Meaning(meaning="x", story="", sure=True)
    r = client.post("/api/brain/line", json={"title": "Song", "lines": ["a line"], "at": 0})
    assert r.status_code == 502 and said in r.json()["detail"]


def test_a_model_without_a_fallback(client, claude):
    client.put("/api/brain", json={"key": KEY})
    real = claude._parse

    async def parse(**k):
        if "fallbacks" in k:
            raise broke(anthropic.BadRequestError, 400, "fallbacks: not supported for this model")
        return await real(**k)
    claude.beta.messages.parse, claude.answer = parse, Meaning(meaning="Fine", story="", sure=True)
    assert client.post("/api/brain/line", json={"title": "Song", "lines": ["a line"], "at": 0}).json()["meaning"] == "Fine"


def test_the_real_client_takes_what_we_send():
    """Pulsar's question through Anthropic's own library, up to the wire."""
    import asyncio
    sent = {}

    def wire(r):
        sent.update(json.loads(r.content), beta=r.headers["anthropic-beta"], key=r.headers["authorization"].removeprefix("Bearer "))
        text = '{"meaning": "Home.", "story": "", "sure": true}'
        return httpx2.Response(200, json={"id": "m", "type": "message", "role": "assistant", "model": "big-2", "content": [{"type": "text", "text": text}],
                                          "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})

    class Db:
        def conn(self):
            import sqlite3
            c = sqlite3.connect(":memory:")
            c.row_factory = sqlite3.Row
            c.executescript(brain.SCHEMA)
            return c
    import tempfile
    b = brain.Brain(tempfile.mkdtemp(), Db, lambda k: anthropic.AsyncAnthropic(api_key=k, http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(wire))))
    b.data = {"key": KEY, "model": "big-2"}
    assert asyncio.run(b.line("S", "A", ["Take me home"], 0)).meaning == "Home."
    assert sent["key"] == KEY and sent["fallbacks"] == "default" and sent["output_config"]["effort"] == "low" and sent["output_config"]["format"]["type"] == "json_schema"
    assert "fallback" in sent["beta"]


def test_names_for_a_playlist(client, claude):
    client.put("/api/brain", json={"key": KEY})
    st = client.app.state
    pid = st.db.create_playlist("New playlist", tracks=[yt_track(f"s{i}", f"Song {i}") for i in range(300)])
    good = Cover(top="#102030", bottom="#405060", symbol="🌙")
    claude.answer = Names(names=["Late", " Night Bus ", ""], description="For the way home.", covers=[good, Cover(top="blue", bottom="#fff", symbol="x")])
    r = client.post(f"/api/brain/playlist/{pid}").json()
    assert r["names"] == ["Late", "Night Bus"] and len(r["covers"]) == 1
    said = claude.asked[0]["messages"][0]["content"]
    assert "Song 0 " in said and "Song 297 " in said and said.count("\n") < 130  # some from all of it
    client.post(f"/api/brain/playlist/{pid}"), client.post(f"/api/brain/playlist/{pid}?again=true")
    assert len(claude.asked) == 2
    assert client.post(f"/api/brain/playlist/{st.db.create_playlist('Two', tracks=[yt_track('a', 'A')])}").status_code == 400


# ---- words ----
def test_a_word_comes_back_later_each_time(client):
    t = yt_track("s1", "Cancion").model_dump()
    body = {"word": "Corazón", "lang": "es", "meaning": "heart", "line": "Mi corazón", "line_meaning": "My heart", "track": t, "at": 12.5}
    wid = client.post("/api/words", json=body).json()["id"]
    assert client.post("/api/words", json={**body, "meaning": "the heart"}).json()["id"] == wid
    w = client.get("/api/words").json()["words"]
    assert len(w) == 1 and w[0]["word"] == "corazón" and w[0]["meaning"] == "the heart" and w[0]["track"]["title"] == "Cancion"
    db, now = client.app.state.db, 1000.0
    waits = []
    for knew in (True, True, True, False, True):
        waits.append(round((vocab.answer(db, wid, knew, now)["due"] - now) / vocab.DAY, 2))
    assert waits == [1, 3, 7, .01, 1]
    undo = client.delete(f"/api/words/{wid}").json()["undo"]
    assert client.get("/api/words").json()["words"] == [] and client.delete(f"/api/words/{wid}").status_code == 404
    client.post(f"/api/undo/{undo}")
    assert client.get("/api/words").json()["words"][0]["step"] == 1


def test_a_word_and_its_line(client, monkeypatch):
    from pulsar.routes import meaning

    async def fake(db, http, lines, to):
        return {"from": "es", "lines": [{"corazón": "heart", "Mi corazón": "My heart"}[lines[0]]]} if lines[0] != "hello" else {"from": to, "lines": []}
    monkeypatch.setattr(meaning, "translate", fake)
    assert client.post("/api/words/meaning", json={"word": "corazón", "line": "Mi corazón", "to": "en"}).json() == {"lang": "es", "same": False, "word": "heart", "line": "My heart"}
    assert client.post("/api/words/meaning", json={"word": "hello", "line": "hello", "to": "en"}).json()["same"] is True


def test_finding_the_word_you_tapped():
    got = node("""const {wordAt}=await import('./pulsar/web/js/meaning.js');
    console.log(JSON.stringify([wordAt("Mi corazón, ¡canta!",5),wordAt("Mi corazón, ¡canta!",0),wordAt("don't stop",3),wordAt("a — b",3),wordAt("愛してる世界",0).length>0]))""")
    assert got[0] == "corazón" and got[1] == "Mi" and got[2] == "don't" and got[4] is True
