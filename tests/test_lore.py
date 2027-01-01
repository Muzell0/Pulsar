"""Trophies, goals, the story of a song, the map, discographies, and what friends did with your songs."""
import time
from datetime import datetime

from pulsar import lore
from tests.conftest import yt_track
from tests.test_people import Net, song


def _play(db, track, at):
    with db.conn() as c:
        c.execute("INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)", (track.id, track.model_dump_json(), at))


def test_the_story_of_a_song(client):
    db = client.app.state.db
    a, b = yt_track("a", "Mine"), yt_track("b", "Other")
    old = time.time() - 200 * 86400
    for i in range(6):
        _play(db, a, old + i * 700)
        _play(db, b, old + i * 700 + 200)
    _play(db, a, time.time() - 500)
    client.put("/api/likes", json=a.model_dump())
    pid = db.create_playlist("Mix")
    db.add_to_playlist(pid, [a])
    client.app.state.songs.set(a, {"note": "from the lake"})
    s = client.post("/api/song/story", json=a.model_dump()).json()
    assert s["count"] == 7 and s["rank"] == 1 and s["liked"] and s["note"] == "from the lake"
    assert [x["name"] for x in s["lists"]] == ["Mix"] and s["apart"]["days"] > 190
    assert s["near"][0]["title"] == "Other" and s["best_day"]["plays"] >= 3
    assert client.post("/api/song/story", json=yt_track("zz", "Never").model_dump()).json()["count"] == 0


def test_trophies(client):
    st = client.app.state
    four = datetime(2026, 3, 1, 4, 10).timestamp()
    for i in range(120):
        _play(st.db, yt_track(f"t{i % 30}", f"{chr(97 + i % 26)} song {i % 30}", f"Artist {i % 60}"), four + i * 250)
    t = {x["id"]: x for x in client.get("/api/trophies").json()["trophies"]}
    assert t["plays100"]["at"] and t["artists50"]["at"] and t["night"]["at"] == four and t["alphabet"]["at"]
    assert t["plays1000"]["at"] is None and t["plays1000"]["now"] == 120
    assert client.get("/api/trophies/new").json()["trophies"] == []  # what you had already isn't news
    base = datetime(2026, 7, 4, 15).timestamp()
    _play(st.db, yt_track("x", "Christmas Time"), base)
    assert [x["id"] for x in client.get("/api/trophies/new").json()["trophies"]] == ["july"]
    assert client.get("/api/trophies/new").json()["trophies"] == []


def test_goals(client):
    st = client.app.state
    now = time.time()
    for i in range(3):
        _play(st.db, yt_track(f"n{i}", f"N{i}", f"New {i}"), now - 60 * i)
    r = client.put("/api/goals", json={"goals": {"artists": 5, "minutes": 100}}).json()
    assert {g["kind"]: (g["now"], g["target"]) for g in r["goals"]} == {"artists": (3, 5), "minutes": (10, 100)}
    assert client.put("/api/goals", json={"goals": {"nope": 5}}).status_code == 400


def test_a_full_album_counts(client, fake_yt):
    songs = [yt_track(f"q{i}", f"Track {i}") for i in range(6)]
    for t in songs:
        t.album, t.album_id = "LP", "MPREq"

    async def album(bid):
        return {"id": bid, "name": "LP", "tracks": [t.model_dump() for t in songs]}

    async def artist(cid):
        return {"id": cid, "name": "Artist", "cover": None, "songs": [], "singles": [], "related": [], "albums": [{"type": "album", "id": f"MPRE{x}", "title": x, "cover": None} for x in "qrs"]}
    fake_yt.album, fake_yt.artist = album, artist
    now = time.time()
    for i, t in enumerate(songs[:5]):
        _play(client.app.state.db, t, now - 60 * (i + 1))
    client.put("/api/goals", json={"goals": {"albums": 1}})
    assert client.get("/api/goals").json()["goals"][0]["now"] == 0
    assert client.get("/api/discography/UCx").json()["albums"][0]["heard"] == 5
    _play(client.app.state.db, songs[5], now)
    assert client.get("/api/goals").json()["goals"][0]["now"] == 1
    d = client.get("/api/discography/UCx").json()
    assert d["percent"] == 100 and d["done"] == 3
    fake_yt.album = None
    assert next(t for t in client.get("/api/trophies").json()["trophies"] if t["id"] == "discography")["at"]


def test_a_whole_discography_counts_without_opening_the_checklist(client, fake_yt):
    import asyncio
    st, asked = client.app.state, []
    songs = [yt_track(f"w{i}", f"Whole {i}") for i in range(12)]
    for t in songs:
        t.artist_id = "UCw"

    async def album(bid):
        if fake_yt.down:
            raise RuntimeError("offline")
        n = "abc".index(bid[-1])
        return {"id": bid, "name": bid, "tracks": songs[n * 4:n * 4 + 4]}

    async def artist(cid):
        asked.append(cid)
        return {"id": cid, "name": "Artist", "cover": None, "albums": [{"type": "album", "id": f"MPRE{x}", "title": x, "cover": None} for x in "abc"]}
    fake_yt.album, fake_yt.artist, fake_yt.down = album, artist, True
    now, look = time.time(), lambda: asyncio.run(st.completionist.look(0))
    got = lambda: next(t for t in client.get("/api/trophies").json()["trophies"] if t["id"] == "discography")["at"]  # noqa: E731
    for i, t in enumerate(songs[:11]):
        _play(st.db, t, now - 60 * (i + 1))
    look()
    assert asked == []  # not enough songs yet to be worth asking
    _play(st.db, songs[11], now)
    look(), look()
    assert asked == ["UCw"] and not got()  # offline: again tomorrow, not every hour
    fake_yt.down = False
    kept = st.past.get("discographies_looked", {})
    st.past.put("discographies_looked", {"UCw": {**kept["UCw"], "at": now - 2 * 86400}})
    look(), look()
    assert asked == ["UCw"] * 2 and got()


def test_the_map(client):
    st = client.app.state
    _play(st.db, yt_track("a", "A", "Björk"), time.time())
    st.facts.start = lambda what: None
    st.facts.on, st.facts.left = "artists", 1
    st.past.put("artist_countries", {next(iter(st.facts.artists())): "IS"})
    w = client.get("/api/world").json()
    assert w["countries"]["IS"]["top"][0]["name"] == "Björk" and w["known"] == 1 and w["looking"] == 1 and w["on"]


def test_the_map_says_when_nobody_answers(client, monkeypatch):
    from pulsar.musicbrainz import MusicBrainzError
    st = client.app.state
    _play(st.db, yt_track("a", "A", "Somebody"), time.time())

    async def get(*a, **k):
        raise MusicBrainzError("offline")
    st.facts.mb.get = get
    w = client.get("/api/world").json()
    assert w["failed"] and not w["on"] and w["countries"] == {}
    started = []
    monkeypatch.setattr(st.facts, "start", started.append)
    assert client.get("/api/world?look=false").json()["failed"] and not started  # looking how far it is doesn't ask again


def test_ticking_an_album_off(client):
    client.put("/api/discography/album/MPREz", json={"on": True})
    assert client.app.state.past.get("albums_ticked") == ["MPREz"]
    client.put("/api/discography/album/MPREz", json={"on": False})
    assert client.app.state.past.get("albums_ticked") == []


def test_they_played_it(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    a.write(bo, "listen", song("s", "Banger"))
    net.turn()
    b.playing(song("s", "Banger"))
    b.circles.tick()
    net.turn()
    assert "heard" not in a.messages(bo)[0]  # not after a second
    b.circles.on = (b.circles.on[0], time.time() - 30)
    b.circles.tick()
    net.turn()
    m = a.messages(bo)[0]
    assert m["heard"] and not m["liked"]
    b.circles.heard(song("s", "Banger"), liked=True)
    assert b.circles.heard(song("s", "Banger"), liked=True) == 0
    net.turn()
    assert a.messages(bo)[0]["liked"]
    assert [x["title"] for x in a.heard if x.get("played")] == ["Banger", "Banger"]


def test_top_five(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    a.circles.set_five([song(c, c.upper()) for c in "abcdefg"])
    net.turn()
    assert [t["title"] for t in b.status()["friends"][0]["five"]] == list("ABCDE") == [t["title"] for t in a.status()["five"]]


def test_it_stays_quiet_when_you_dont_share(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    a.write(bo, "", song("s", "Banger"))
    net.turn()
    b.setup(share=False)
    assert b.circles.heard(song("s", "Banger")) == 0


def test_every_goal_has_a_start(client):
    monday = datetime(2026, 12, 28).timestamp()
    assert lore.starts("week", monday + 5000) == monday
    assert lore.starts("month", monday) == datetime(2026, 12, 1).timestamp()
