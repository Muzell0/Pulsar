"""0.18.0: plays saved to Last.fm and ListenBrainz, setlists, samples and covers, places, guessing, and more to say."""
import asyncio
import json
import subprocess
import time
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest

from pulsar import credits, places, say, scrobble, setlists
from pulsar.models import Track

from .test_looks import WEB, needs_node

T = Track(id="yt:aaaaaaaaaaa", source="youtube", title="Night Drive", artists=["Mara Vale", "Ada"], album="Roads", duration=200)


class Kept:
    def __init__(self):
        self.d = {}

    def get(self, k, default=None):
        return json.loads(json.dumps(self.d.get(k, default)))

    def put(self, k, v):
        self.d[k] = v


def web(answer):
    seen = []

    def handle(req):
        seen.append(req)
        return answer(req)
    return (lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle))), seen


def scrobbler(answer, sites):
    http, seen = web(answer)
    k = Kept()
    k.put("scrobble", sites)
    p = SimpleNamespace(current=T, playing=True, private=False)
    return scrobble.Scrobbler(p, k, http), p, k, seen


BRAINZ = {"listenbrainz": {"token": "t" * 36, "user": "ada"}}


def test_a_play_counts_after_half_of_it_or_four_minutes():
    s, p, k, _ = scrobbler(None, BRAINZ)
    s.started(T)
    assert not s.tick(95)
    p.playing = False
    assert not s.tick(60)          # paused time isn't listening
    p.playing = True
    assert s.tick(5) and not s.tick(100)   # once
    assert [w["title"] for w in k.get("scrobble_waiting")] == ["Night Drive"]
    s.started(T.model_copy(update={"duration": 20}))
    assert not s.tick(20)          # too short to count anywhere
    s.started(T)
    p.private = True
    assert not s.tick(200)
    p.private = False
    p.current = T.model_copy(update={"id": "yt:other"})
    assert not s.tick(200)


def test_plays_wait_while_a_site_is_down():
    up = {"ok": False}
    s, p, k, seen = scrobbler(lambda r: httpx.Response(200 if up["ok"] else 503, json={"status": "ok"}), {**BRAINZ, "lastfm": {"key": "a" * 32, "secret": "b" * 32, "session": "sk", "user": "ada"}})

    async def go():
        s.started(T)
        s.tick(120)
        assert await s.send() == 0 and len(k.get("scrobble_waiting")) == 1
        assert [x["waiting"] for x in s.status()["sites"]] == [1, 1] and all(x["error"] for x in s.status()["sites"])
        up["ok"] = True
        assert await s.send() == 2 and k.get("scrobble_waiting") == [] and not any(x["error"] for x in s.status()["sites"])
    asyncio.run(go())
    last, brainz = seen[-2], seen[-1]
    sent = dict(httpx.QueryParams(last.content.decode()))
    assert sent["method"] == "track.scrobble" and sent["artist[0]"] == "Mara Vale" and sent["api_sig"] == scrobble.signature({a: b for a, b in sent.items() if a != "api_sig"}, "b" * 32)
    body = json.loads(brainz.content)
    assert body["listen_type"] == "single" and body["payload"][0]["track_metadata"]["artist_name"] == "Mara Vale, Ada"
    assert "b" * 32 not in last.content.decode()  # the secret itself never travels


def test_the_signature_is_the_one_lastfm_asks_for():
    import hashlib
    assert scrobble.signature({"method": "auth.getSession", "api_key": "K", "token": "T", "format": "json"}, "S") == hashlib.md5(b"api_keyKmethodauth.getSessiontokenTS").hexdigest()


def test_connecting_and_leaving(client):
    def answer(r):
        m = r.url.params.get("method")
        if m == "auth.getToken":
            return httpx.Response(200, json={"token": "tok"})
        if m == "auth.getSession":
            return httpx.Response(200, json={"session": {"key": "sk", "name": "ada"}})
        return httpx.Response(200, json={"valid": True, "user_name": "ada"})
    client.app.state.http = web(answer)[0]()
    assert client.post("/api/scrobble/lastfm", json={"key": "short", "secret": "x"}).status_code == 400
    assert client.post("/api/scrobble/lastfm/done").status_code == 400
    url = client.post("/api/scrobble/lastfm", json={"key": "a" * 32, "secret": "b" * 32}).json()["url"]
    assert url == f"https://www.last.fm/api/auth/?api_key={'a' * 32}&token=tok"
    r = client.post("/api/scrobble/lastfm/done")
    assert r.json()["sites"][0]["user"] == "ada" and "b" * 32 not in r.text and "sk" not in json.dumps([list(s.values()) for s in r.json()["sites"]])
    assert client.post("/api/scrobble/listenbrainz", json={"token": "t" * 36}).json()["sites"][1]["on"]
    assert not client.delete("/api/scrobble/lastfm").json()["sites"][0]["on"]


SHOW = {"id": "1", "eventDate": "05-07-2024", "artist": {"name": "Mara Vale"}, "venue": {"name": "The Hall", "city": {"name": "Chicago", "country": {"name": "United States"}}}, "tour": {"name": "Roads"},
        "sets": {"set": [{"song": [{"name": "Intro", "tape": True}, {"name": "Night Drive"}, {"name": "Jolene", "cover": {"name": "Dolly Parton"}}]}, {"encore": 1, "song": [{"name": "Home"}]}]}}


def test_setlists(client):
    got = setlists.read({"setlist": [SHOW, {**SHOW, "sets": {"set": []}}]})
    assert len(got) == 1 and got[0]["day"] == "2024-07-05" and [s["title"] for s in got[0]["songs"]] == ["Night Drive", "Jolene", "Home"]
    assert [(w.title, w.artists) for w in setlists.wanted(got[0])][1] == ("Jolene", ["Dolly Parton"])
    assert client.get("/api/setlists?artist=Mara Vale").json() == {"has_key": False, "shows": []}
    assert client.put("/api/setlists/key", json={"key": "no"}).status_code == 400
    client.put("/api/setlists/key", json={"key": "k" * 36})
    http, seen = web(lambda r: httpx.Response(200, json={"setlist": [SHOW, {**SHOW, "artist": {"name": "Mara Vale Tribute"}}]}))
    client.app.state.http = http()
    r = client.get("/api/setlists", params={"artist": "Mara Vale", "day": "2024-07-05"}).json()
    assert len(r["shows"]) == 1 and seen[0].headers["x-api-key"] == "k" * 36 and seen[0].url.params["date"] == "05-07-2024"
    client.app.state.http = web(lambda r: httpx.Response(404))[0]()
    assert client.get("/api/setlists?artist=Nobody").json()["shows"] == []


class Brainz:
    """MusicBrainz with one song that samples another, and one that was covered."""
    async def get(self, path, **q):
        if path == "recording" and q["query"].startswith("recording:"):
            return {"recordings": [{"id": "r1", "score": 100}]}
        if path == "recording/r1":
            return {"relations": [{"type": "samples material", "direction": "forward", "recording": {"id": "r2", "title": "Old Loop"}},
                                  {"type": "samples material", "direction": "backward", "recording": {"id": "r3", "title": "New Hit", "artist-credit": [{"name": "Kid"}]}},
                                  {"type": "performance", "attributes": ["cover"], "work": {"id": "w1", "title": "x"}}]}
        if path == "work/w1":
            return {"relations": [{"type": "performance", "attributes": a, "recording": {"id": i}} for i, a in (("r1", ["cover"]), ("o1", []), ("c1", ["cover"]), ("l1", ["live"]))]}
        who = {"r1": "Mara Vale", "o1": "First Singer", "c1": "Someone", "r2": "Loopers"}
        return {"recordings": [{"id": i, "title": "Song", "first-release-date": f"19{60 + n}-01-01", "artist-credit": [{"name": w}]} for n, (i, w) in enumerate(who.items()) if f"rid:{i}" in q["query"]]}


def test_samples_covers_and_the_original():
    r = asyncio.run(credits.kin(Brainz(), "Song", "Mara Vale"))
    assert r["samples"] == [{"title": "Old Loop", "artist": "Loopers", "year": "1963"}]
    assert r["sampled_by"][0]["artist"] == "Kid"
    assert r["original"] == {"title": "Song", "artist": "First Singer", "year": "1961"}
    assert [x["artist"] for x in r["covers"]] == ["Someone"]  # not your own version, and not the original


def test_places(client):
    st = client.app.state
    p = st.places
    assert client.post("/api/places/here", json={"lat": 41.8, "lon": -87.6}).status_code == 409  # off until you turn it on
    p.started()
    client.put("/api/places", json={"on": True})
    a = client.post("/api/places/here", json={"lat": 41.80012, "lon": -87.60012}).json()["place"]
    assert (a["lat"], a["lon"]) == (41.8, -87.6)  # not the exact spot
    assert client.post("/api/places/here", json={"lat": 41.801, "lon": -87.601}).json()["place"]["id"] == a["id"]
    st.db.add_history(T)
    p.started()
    b = client.post("/api/places/pick", json={"name": "The gym"}).json()["place"]
    assert b["id"] != a["id"] and client.post("/api/places/pick", json={"name": "the GYM"}).json()["place"]["id"] == b["id"]
    client.put(f"/api/places/{a['id']}", json={"name": "Home"})
    got = {x["name"]: x for x in client.get("/api/places").json()["places"]}
    assert got["Home"]["plays"] == 1 and got["Home"]["tracks"][0]["title"] == "Night Drive" and got["The gym"]["here"]
    client.delete(f"/api/places/{b['id']}")
    assert p.now() is None
    client.put("/api/places", json={"on": False})
    assert places.meters(41.8, -87.6, 41.8, -87.6) == 0 and 1000 < places.meters(41.8, -87.6, 41.81, -87.6) < 1200


NOW = datetime(2026, 12, 23, 15)


@pytest.mark.parametrize("said, start, end", [
    ("last friday", (2026, 12, 18), (2026, 12, 19)), ("friday night", (2026, 12, 18, 19), (2026, 12, 19, 5)), ("yesterday", (2026, 12, 22), (2026, 12, 23)),
    ("last night", (2026, 12, 22, 19), (2026, 12, 23, 5)), ("june", (2026, 6, 1), (2026, 7, 1)), ("june 2024", (2024, 6, 1), (2024, 7, 1)),
    ("christmas", (2025, 12, 25), (2025, 12, 26)), ("march 5th 2025", (2025, 3, 5), (2025, 3, 6)), ("2023", (2023, 1, 1), (2024, 1, 1)), ("last weekend", (2026, 12, 19), (2026, 12, 21))])
def test_when_you_mean(said, start, end):
    a, b, _ = say.span(said, NOW)
    assert (datetime.fromtimestamp(a), datetime.fromtimestamp(b)) == (datetime(*start), datetime(*end))


def test_what_isnt_a_time():
    assert say.span("banana", NOW) is None and say.span("february 31", NOW) is None


def test_more_to_say(client):
    st = client.app.state
    tell = lambda text: client.post("/api/say", json={"text": text}).json()  # noqa: E731
    client.post("/api/playlists", json={"name": "Gym"})
    assert not tell("add this to gym")["ok"]
    client.post("/api/player/play", json={"tracks": [T.model_dump()], "start": 0})
    assert tell("who sings this?")["text"] == "Mara Vale, Ada. The song is Night Drive"
    assert tell("what album is this")["text"] == "Night Drive is on Roads"
    assert tell("add this to my gym playlist") == {"ok": True, "text": "Added Night Drive to Gym"}
    assert "already" in tell("put this in gym")["text"] and "don't have" in tell("add this to zebra party")["text"]
    old = Track(id="yt:bbbbbbbbbbb", source="youtube", title="Old One", artists=["Ada"])
    yesterday = datetime.now().replace(hour=0, minute=0, second=0).timestamp() - 3600 * 10
    with st.db.conn() as c:
        c.execute("INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)", (old.id, old.model_dump_json(), yesterday))
    assert tell("play what I had on yesterday") == {"ok": True, "text": "Playing what you heard yesterday"}
    assert [t.id for t in st.player.queue] == [old.id]
    assert "last played" in tell("when did I last play this")["text"]
    assert "Nothing played" in tell("play what i listened to in june 1999")["text"]


@needs_node
def test_guessing():
    r = subprocess.run(["node", "--input-type=module", "-e", """
      globalThis.document = { querySelector: () => null, querySelectorAll: () => [], addEventListener() {}, documentElement: { dataset: {}, style: {} } };
      globalThis.window = globalThis; globalThis.addEventListener ??= () => {}; globalThis.localStorage = globalThis.sessionStorage = { getItem: () => null, setItem() {} }; globalThis.location = { hash: "", search: "", origin: "http://x", href: "http://x/" };
      const g = await import(process.argv[1]), p = await import(process.argv[2]);
      const songs = Array.from({ length: 20 }, (_, i) => ({ id: "s" + i, title: "Song " + (i % 18), artists: ["Artist " + (i % 4)] }));
      const q = g.questions(songs, 8);
      const sky = p.sky([{ id: "a", lat: 41, lon: -87, plays: 9 }, { id: "b", lat: 42, lon: -86, plays: 1 }, { id: "c", lat: null, plays: 4 }, { id: "d", lat: 41.01, lon: -87.01, plays: 2 }]);
      console.log(JSON.stringify({ q: q.map((x) => ({ right: x.choices.includes(x.song), n: new Set(x.choices.map((c) => c.title)).size })), pts: [0, 5, 60].map(g.points), sky }));
    """, (WEB / "js/guess.js").as_uri(), (WEB / "js/places.js").as_uri()], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    r = json.loads(r.stdout)
    assert len(r["q"]) == 8 and all(x["right"] and x["n"] == 4 for x in r["q"])
    assert r["pts"] == [1000, 700, 100]
    dots, (left, top, w, h) = r["sky"]["dots"], r["sky"]["box"]
    assert [s["id"] for s in dots] == ["a", "b"] and dots[0]["y"] > dots[1]["y"] and all(0 < s[k] < 100 for s in dots for k in "xy")
    # Chicago is where the map has the middle of North America, and a place next door shares its dot
    assert 250 < left + w * dots[0]["x"] / 100 < 300 and 80 < top + h * dots[0]["y"] / 100 < 140 and dots[0]["more"] == ["d"]
