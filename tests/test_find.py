"""The surprise button, albums to finish, why a song was suggested, and record labels."""
import time

from pulsar.labels import releases_from
from pulsar.musicbrainz import plain, quoted
from tests.conftest import yt_track

DAY = 86400


def song(i, title, artist="Mara Vale", album="MPREb_lp"):
    t = yt_track(i, title)
    return t.model_copy(update={"artists": [artist], "album_id": album})


def like(client, *tracks, days_ago=400):
    db = client.app.state.db
    for t in tracks:
        db.like(t)
    with db.conn() as c:
        c.execute("UPDATE likes SET liked_at = ?", (time.time() - days_ago * DAY,))


def play(client, t, days_ago):
    db = client.app.state.db
    db.add_history(t)
    with db.conn() as c:
        c.execute("UPDATE history SET played_at = ? WHERE rowid = (SELECT MAX(rowid) FROM history)", (time.time() - days_ago * DAY,))


def test_surprise_is_something_not_heard_in_a_year(client):
    assert client.get("/api/surprise").json()["tracks"] == []
    a, b, c = song("a", "Old One"), song("b", "Played Lately"), song("c", "Never Played")
    like(client, a, b, c)
    play(client, a, 500)
    play(client, b, 20)
    for _ in range(10):
        r = client.get("/api/surprise").json()
        assert {t["id"] for t in r["tracks"]} == {a.id, c.id}
        assert bool(r["last"]) == (r["tracks"][0]["id"] == a.id)
    like(client, song("d", "Just Added"), days_ago=2)  # and now everything is new
    with client.app.state.db.conn() as c2:
        c2.execute("DELETE FROM history")
    assert client.get("/api/surprise").json()["tracks"] == []


def test_albums_to_finish(client, fake_yt, monkeypatch):
    lp = [song(f"s{i}", f"Song {i}") for i in range(6)]
    asked = []

    async def album(bid):
        asked.append(bid)
        return {"name": "LP", "artists": ["Mara Vale"], "cover": None, "tracks": [t.model_dump() for t in lp]}
    monkeypatch.setattr(fake_yt, "album", album)
    like(client, *lp[:2])
    assert client.get("/api/unfinished").json()["albums"] == []
    like(client, lp[2])
    play(client, lp[0], 5)
    a = client.get("/api/unfinished").json()["albums"][0]
    assert a["id"] == "MPREb_lp" and a["subtitle"] == "Mara Vale. 1 of 6 heard"
    for i, t in enumerate(lp[1:]):
        play(client, t, 1 + i / 100)
    assert client.get("/api/unfinished").json()["albums"] == [] and asked == ["MPREb_lp"]


def test_why_this_song(client, fake_yt, monkeypatch):
    mine, other = song("mine", "Mine"), song("other", "Other", artist="Someone")
    like(client, mine)
    play(client, mine, 3)
    found = song("found", "Found")

    async def radio(tid, limit=25):
        return [found]
    monkeypatch.setattr(fake_yt, "radio", radio)
    client.get(f"/api/radio/{mine.id}", params={"title": "Mine", "artist": "Mara Vale"})
    r = client.post("/api/why", json=found.model_dump()).json()
    assert r["seed"] == {"title": "Mine", "artists": ["Mara Vale"]}
    assert [t["id"] for t in r["songs"]] == [mine.id] and r["artist_plays"] == 1 and not r["have"]
    r = client.post("/api/why", json=other.model_dump()).json()
    assert r["seed"] is None and r["songs_count"] == 0


def test_titles_for_musicbrainz():
    assert plain("Night Drive (feat. Kiko) [Remastered 2011]") == "Night Drive"
    assert plain("Night Drive - 2011 Remaster") == "Night Drive"
    assert plain("(What's the Story) Morning Glory?") == "(What's the Story) Morning Glory?"
    assert quoted('a "b"') == '"a \\"b\\""'


REL = {"releases": [
    {"title": "LP", "date": "2026-05-02", "release-group": {"id": "g1", "primary-type": "Album"}, "artist-credit": [{"name": "Mara", "joinphrase": " & "}, {"name": "Kiko"}],
     "label-info": [{"label": {"id": "0" * 36, "name": "Night Records"}}], "score": 100},
    {"title": "LP", "date": "2026-05-01", "release-group": {"id": "g1", "primary-type": "Album"}, "artist-credit": [{"name": "Mara"}]},
    {"title": "No day", "release-group": {"id": "g2"}, "artist-credit": [{"name": "Mara"}]}]}


def test_label_releases_once_each():
    rows = releases_from(REL, {"name": "Night Records"})
    assert [(r["id"], r["date"], r["label"]) for r in rows] == [("g1", "2026-05-01", "Night Records")]


def test_following_a_label(client, monkeypatch):
    asked = []

    async def get(path, **p):
        asked.append(p["query"])
        d = {**REL, "releases": [{**r, "date": time.strftime("%Y-%m-%d")} for r in REL["releases"]]}
        return {"labels": [{"id": "0" * 36, "name": "Night Records", "area": {"name": "France"}}]} if path == "label" else d
    monkeypatch.setattr(client.app.state.musicbrainz, "get", get)
    assert client.get("/api/labels/search", params={"q": "night"}).json()["labels"][0]["about"] == "France"
    of = client.post("/api/labels/of", json={"title": "LP (Deluxe)", "artist": "Mara"}).json()["labels"]
    assert [x["name"] for x in of] == ["Night Records"] and 'release:"LP"' in asked[-1]
    assert client.put("/api/labels", json=of[0]).json()["count"] == 2
    n = len(asked)
    d = client.get("/api/labels").json()
    assert d["labels"][0]["name"] == "Night Records" and d["releases"] and len(asked) == n  # looked at just now
    assert client.get("/api/releases").json()["unseen"] == 0  # what it had out already isn't news
    client.delete(f"/api/labels/{'0' * 36}")
    assert client.get("/api/labels").json() == {"labels": [], "releases": []}


def test_surprise_knows_your_own_files(client):
    db = client.app.state.db
    db.upsert_local([{"id": "local:1", "path": "/m/1.mp3", "mtime": time.time() - 90 * DAY, "title": "On disk", "artists": ["Me"], "album": None, "duration": 200, "has_cover": 0},
                     {"id": "local:2", "path": "/m/2.mp3", "mtime": time.time(), "title": "Just ripped", "artists": ["Me"], "album": None, "duration": 200, "has_cover": 0}])
    assert [t["title"] for t in client.get("/api/surprise").json()["tracks"]] == ["On disk"]


def test_finished_albums_make_room(client, fake_yt, monkeypatch):
    """Fourteen albums you finished don't hide the one you didn't."""
    asked = []

    async def album(bid):
        asked.append(bid)
        return {"name": bid, "artists": ["Mara Vale"], "cover": None, "tracks": [song(f"{bid[5:]}_{i}", f"{bid} {i}").model_dump() for i in range(5)]}
    monkeypatch.setattr(fake_yt, "album", album)
    rows, now = [], time.time() - 5 * DAY
    for n in range(16):
        for i in range(5 if n < 15 else 3):
            t = song(f"a{n}_{i}", f"MPREa{n} {i}").model_copy(update={"album_id": f"MPREa{n}"})
            client.app.state.db.like(t)
            rows.append(t)
    for i, t in enumerate(rows):
        client.app.state.db.add_history(t, at=now + 300 * i)
    for _ in range(2):
        assert [a["id"] for a in client.get("/api/unfinished").json()["albums"]] == ["MPREa15"]
    assert len(asked) == 16
