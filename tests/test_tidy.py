"""Duplicates, songs that went away, better copies, stand-ins, comparing, smart playlists, dropped files."""
import time
from datetime import datetime, timedelta

import httpx
import pytest

from pulsar import past, smart, tidy
from pulsar.models import Track
from pulsar.past import Play
from pulsar.sources.youtube import SourceError
from tests.conftest import yt_track

NOW = time.time()


def sc(n, title, artist="Artist", duration=200):
    return Track(id=f"sc:{n}", source="soundcloud", title=title, artists=[artist], duration=duration)


def new(client, tracks, name="Mix"):
    return client.post("/api/playlists", json={"name": name, "tracks": [t.model_dump() for t in tracks]}).json()["id"]


def names(client, pid):
    return [t["id"] for t in client.get(f"/api/playlists/{pid}").json()["tracks"]]


def test_duplicates_merge_and_undo(client):
    db = client.app.state.db
    a, b, other = yt_track("one", "Night Drive"), sc(1, "Night Drive"), yt_track("other", "Low Tide")
    p1, p2 = new(client, [a, other, b, a]), new(client, [b], "Gym")
    db.like(b, 1000.0)
    d = client.get("/api/tidy/duplicates").json()
    assert d["count"] == 1
    g = d["groups"][0]
    assert {c["track"]["id"] for c in g["copies"]} == {a.id, b.id} and [t["name"] for t in g["twice"]] == ["Mix"]
    assert g["copies"][0]["track"]["id"] == a.id  # YouTube before SoundCloud
    r = client.post("/api/tidy/merge", json={"key": g["key"], "keep": a.id}).json()
    assert names(client, p1) == [a.id, other.id] and names(client, p2) == [a.id]
    assert db.liked_dates() == {a.id: 1000.0}  # the like moved over with its date
    assert client.get("/api/tidy/duplicates").json()["count"] == 0
    client.post(f"/api/undo/{r['undo']}")
    assert names(client, p1) == [a.id, other.id, b.id, a.id] and names(client, p2) == [b.id] and db.liked_dates() == {b.id: 1000.0}


def test_duplicates_left_alone_and_twice_in_one_list(client):
    t = yt_track("one", "Night Drive")
    pid = new(client, [t, yt_track("two", "Low Tide"), t])
    g = client.get("/api/tidy/duplicates").json()["groups"][0]
    assert len(g["copies"]) == 1
    u = client.post("/api/tidy/leave", json={"key": g["key"]}).json()["undo"]
    assert client.get("/api/tidy/duplicates").json()["count"] == 0
    client.post(f"/api/undo/{u}")
    assert client.post("/api/tidy/merge", json={"all": True}).json()["groups"] == 1
    assert len(names(client, pid)) == 2
    assert client.post("/api/tidy/merge", json={"key": "x"}).status_code == 404


def test_a_live_version_isnt_a_duplicate(client):
    new(client, [yt_track("one", "Night Drive"), yt_track("two", "Night Drive (Live)")])
    assert client.get("/api/tidy/duplicates").json()["count"] == 0


@pytest.mark.parametrize("words,gone", [
    ("Couldn't get audio for that song: [youtube] x: Video unavailable. This video is no longer available.", True),
    ("Couldn't get audio for that song: [youtube] x: Private video. Sign in if you've been granted access.", False),
    ("Couldn't get audio for that song: [youtube] x: This video has been removed by the uploader.", True),
    ("Couldn't get audio for that song: YouTube wants to check you're not a bot. Turn on", False),
    ("Couldn't get audio for that song: can't reach YouTube. Check your internet connection.", False),
    ("YouTube answered 500", False)])
def test_what_counts_as_gone(words, gone):
    assert tidy.is_gone(words) is gone


def test_a_check_finds_the_dead_ones(client, fake_yt, monkeypatch):
    ok, dead, shy = yt_track("ok", "Fine"), yt_track("dead", "Gone Song"), yt_track("shy", "No Embeds")
    new(client, [ok, dead, shy])
    app = client.app.state

    class Http:
        async def get(self, url, params=None, timeout=None):
            return httpx.Response(200 if ok.id[3:] in params["url"] else 401)
    app.tidy.http = lambda: Http()
    real = fake_yt.resolve

    async def resolve(tid, force=False):
        if tid == dead.id:
            raise SourceError("Couldn't get audio for that song: Video unavailable.")
        return await real(tid, force)
    fake_yt.resolve = resolve
    client.post("/api/tidy/dead/check")
    for _ in range(100):
        d = client.get("/api/tidy/dead").json()
        if d["job"]["status"] != "running":
            break
        time.sleep(0.02)
    assert d["job"]["done"] == 3 and [t["id"] for t in d["songs"]] == [dead.id] and d["checked"]
    r = client.post("/api/tidy/instead", json={"track": dead.model_dump()}).json()["track"]
    assert r["title"] == "Gone Song" and r["id"] != dead.id
    u = client.post("/api/tidy/swap", json={"old": dead.id, "track": r}).json()
    assert client.get("/api/tidy/dead").json()["songs"] == []
    client.post(f"/api/undo/{u['undo']}")
    assert len(client.get("/api/tidy/dead").json()["songs"]) == 1
    client.post("/api/tidy/dead/keep", json={"old": dead.id, "track": dead.model_dump()})
    assert client.get("/api/tidy/dead").json()["songs"] == []


def test_when_youtube_goes_quiet_the_check_stops(client):
    new(client, [yt_track("ok", "Fine")])

    class Http:
        async def get(self, *a, **k):
            return httpx.Response(429)
    client.app.state.tidy.http = lambda: Http()
    client.post("/api/tidy/dead/check")
    time.sleep(0.1)
    d = client.get("/api/tidy/dead").json()
    assert d["job"]["status"] == "stopped" and not d["songs"] and not d["checked"]


def test_swap_keeps_marks_and_spotify_matches(client):
    db = client.app.state.db
    old, t = yt_track("old", "Night Drive"), yt_track("new", "Night Drive")
    pid = new(client, [old])
    db.save_spotify_match("sp1", old)
    with db.conn() as c:
        c.execute("INSERT INTO song_tags (tag, track_id, track, added_at) VALUES ('gym', ?, ?, 5)", (old.id, old.model_dump_json()))
        c.execute("INSERT INTO song_extras (track_id, track, start_at, stars, note, updated_at) VALUES (?, ?, 12, 4, 'hi', 1)", (old.id, old.model_dump_json()))
    r = client.post("/api/tidy/swap", json={"old": old.id, "track": t.model_dump()}).json()
    assert names(client, pid) == [t.id] and db.spotify_match("sp1")[1].id == t.id
    assert client.app.state.songs.all() == {t.id: {"stars": 4, "tags": ["gym"]}}
    with db.conn() as c:
        assert c.execute("SELECT start_at FROM song_extras WHERE track_id = ?", (t.id,)).fetchone()[0] is None  # another copy may start elsewhere
    client.post(f"/api/undo/{r['undo']}")
    assert names(client, pid) == [old.id] and db.spotify_match("sp1")[1].id == old.id
    assert client.app.state.songs.all() == {old.id: {"stars": 4, "tags": ["gym"]}}
    assert client.post("/api/tidy/swap", json={"old": "yt:nothere", "track": t.model_dump()}).status_code == 404


def test_copies_are_the_same_song(client, fake_yt):
    t = yt_track("one", "Night Drive", "Mara Vale", 200)

    async def search(q, kind="songs", limit=20):
        if kind == "videos":
            return [yt_track("vid", "Mara Vale - Night Drive (Official Video)", "MaraValeVEVO", 203), yt_track("far", "Mara Vale - Night Drive 10 hours", "Loops", 36000)]
        return [t, yt_track("two", "Night Drive", "Mara Vale", 201), yt_track("live", "Night Drive (Live)", "Mara Vale", 240), yt_track("no", "Something", "Else")]
    fake_yt.search = search
    d = client.post("/api/tidy/copies", json={"track": t.model_dump()}).json()
    got = [c["track"]["id"].rstrip("x") for c in d["copies"]]
    assert got[:2] == ["yt:two", "yt:vid"] and "yt:live" not in got and "yt:far" not in got and d["have"] is False


def test_another_copy_plays_when_youtube_wont(client, fake_yt):
    """The stream answers with your own file of the same song, and says so."""
    app = client.app.state
    t = yt_track("dead", "First Light", "Artist A", 2)
    new(client, [t])
    client.post("/api/player/play", json={"tracks": [t.model_dump()], "start": 0})

    async def resolve(tid, force=False):
        raise SourceError("Couldn't get audio for that song: Video unavailable.")
    fake_yt.resolve = resolve
    told = []
    app.tidy.changed = told.append
    r = client.get(f"/api/stream/{t.id}")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg"
    assert told == [{"type": "stand-in", "title": "First Light", "where": "your own files"}]
    assert [x["id"] for x in client.get("/api/tidy/dead").json()["songs"]] == [t.id]
    assert client.get(f"/api/stream/{t.id}").status_code == 200 and len(told) == 1
    client.put("/api/tidy/stand-in", json={"on": False})
    assert client.get(f"/api/stream/{t.id}").status_code == 502


def test_compare(client):
    a, b, c = yt_track("a", "One"), yt_track("b", "Two"), yt_track("c", "Three")
    p1, p2 = new(client, [a, b]), new(client, [sc(9, "Two"), c], "Gym")
    d = client.get(f"/api/compare?a={p1}&b={p2}").json()
    assert [t["title"] for t in d["both"]] == ["Two"] and [t["title"] for t in d["only_a"]] == ["One"] and [t["title"] for t in d["only_b"]] == ["Three"]
    assert client.get(f"/api/compare?a=liked&b={p2}").json()["a"]["name"] == "Liked Songs"
    assert client.get(f"/api/compare?a=nope&b={p2}").status_code == 404


def test_smart_rules():
    t = lambda title, **k: {"track": {"id": title, "title": title, "artists": ["Mara Vale"], "source": "youtube", "duration": 200}, "liked": None, "got": None, "lists": set(), "plays": 0, "first": None, "last": None, "stars": None, "tags": set(), "saved": False, **k}  # noqa: E731
    y19 = datetime(2019, 5, 1).timestamp()
    rows = [t("old love", liked=y19, got=y19, plays=20, first=y19, last=NOW - 90 * 86400), t("new", plays=3, first=NOW - 86400, last=NOW - 86400), t("never", tags={"gym"}, stars=4.5)]
    run = lambda *r, **k: [x["track"]["title"] for x in smart.fill(rows, smart.check({"rules": [list(x) for x in r], "sort": "title", **k}), NOW)]  # noqa: E731
    assert run(("liked_year", "is", 2019)) == ["old love"]
    assert run(("plays", "over", 10), ("played", "out", 30)) == ["old love"]
    assert run(("played", "out", 30)) == ["never", "old love"]  # never played counts as not played lately
    assert run(("first", "in", 7)) == ["new"] and run(("first", "out", 7)) == ["old love"]
    assert run(("tag", "is", "Gym")) == ["never"] and run(("stars", "over", 4.5)) == ["never"]
    assert run(("liked", "is", None), ("plays", "under", 1), all=False) == ["never", "old love"]
    assert run(("artist", "is", "mara vale"), limit=2) == ["never", "new"] and run(("artist", "has", "vale"), ("title", "not", "love")) == ["never", "new"]
    assert run(("minutes", "under", 4)) == ["never", "new", "old love"] and run(("source", "not", "youtube")) == []
    for bad in ([], [["plays", "over", "x"]], [["nope", "is", 1]], [["artist", "is", " "]], ["x"]):
        with pytest.raises(smart.BadRules):
            smart.check({"rules": bad})


def test_smart_playlist_life(client):
    db = client.app.state.db
    db.delete_local_paths(list(db.local_mtimes()))
    db.like(yt_track("a", "One"))
    new(client, [yt_track("b", "Two")])
    rules = {"rules": [["liked", "is", None]]}
    assert client.post("/api/smart/look", json={"rules": rules}).json()["count"] == 1
    sid = client.post("/api/smart", json={"name": "Likes", "rules": rules}).json()["id"]
    assert [t["title"] for t in client.get(f"/api/smart/{sid}").json()["tracks"]] == ["One"]
    client.put(f"/api/smart/{sid}", json={"name": "Not likes", "rules": {"rules": [["liked", "not", None]]}})
    assert [t["title"] for t in client.get(f"/api/smart/{sid}").json()["tracks"]] == ["Two"]
    assert client.get("/api/library/summary").json()["smart"][0]["name"] == "Not likes"
    assert client.put("/api/library/pin", json={"item": f"smart:{sid}", "pinned": True}).status_code == 200
    u = client.delete(f"/api/smart/{sid}").json()["undo"]
    assert client.get(f"/api/smart/{sid}").status_code == 404
    client.post(f"/api/undo/{u}")
    assert client.get(f"/api/smart/{sid}").status_code == 200
    assert client.post("/api/smart", json={"name": "x", "rules": {"rules": []}}).json()["detail"] == "Add at least one rule"


def test_files_dropped_on_the_window(client, music_dir):
    """One it has already is used from where it is; a new one is kept, and survives a rescan."""
    folder = client.app.state.settings.data_dir / "dropped"
    f = (music_dir / "Artist A" / "one.mp3").read_bytes()
    r = client.post("/api/files/drop", files=[("files", ("one.mp3", f)), ("files", ("song.txt", b"x")), ("files", ("broken.mp3", b"not music"))]).json()
    assert [t["title"] for t in r["tracks"]] == ["First Light"] and r["skipped"] == ["song.txt", "broken.mp3"] and not list(folder.iterdir())
    r = client.post("/api/files/drop", files=[("files", ("../../other: name.mp3", f + b"\0"))]).json()
    t = r["tracks"][0]
    assert [p.name for p in folder.iterdir()] == ["other name.mp3"]
    client.post("/api/library/rescan")
    assert client.get(f"/api/stream/{t['id']}").status_code == 200


def test_artist_map_lights_up_yours(client, fake_yt):
    client.app.state.db.like(yt_track("a", "One", "Kiko Sun"))

    async def artist(cid):
        return {"id": cid, "name": "Mara Vale", "cover": None, "songs": [], "albums": [], "singles": [], "description": "",
                "related": [{"id": "UC2", "title": "Kiko Sun", "cover": None}, {"id": "UC3", "title": "Novak", "cover": None}]}
    fake_yt.artist = artist
    d = client.get("/api/artist-map/UC1").json()
    assert d["name"] == "Mara Vale" and [(n["name"], n["songs"]) for n in d["near"]] == [("Kiko Sun", 1), ("Novak", 0)]


# ---- looking back ----
def play(at, artist, title="T"):
    return Play(int(at), f"{title}|{artist}".lower(), title, artist, 180, "pulsar", None, None)


def test_eras():
    t = datetime(2023, 1, 5).timestamp()
    day = 86400
    plays = [play(t + i * day, "Drake" if i % 5 else "Other", f"d{i % 7}") for i in range(60)] + [play(t + (75 + i) * day, "Mara Vale", f"m{i % 9}") for i in range(60)]
    new, old = past.eras(plays)
    assert old["artists"][0][0] == "Drake" and old["one"] and new["artists"][0][0] == "Mara Vale" and old["end"] < new["start"]
    assert past.eras(plays[:20]) == []


def test_wrapped(client):
    y = datetime(2023, 3, 1, 23)
    plays = [play(datetime(2022, 5, 1).timestamp(), "Kiko", "old")] + [play((y + timedelta(days=i)).timestamp(), "Kiko" if i % 3 else "Mara", "old" if i % 3 else f"n{i}") for i in range(60)]
    w = past.wrapped(plays, 2023)
    assert w["plays"] == 60 and w["minutes"] == 180 and w["top_artists"][0][0] == "Kiko" and w["streak"] == 60
    assert w["kind"] == "The night owl" and w["hours"][23] == 60 and w["new_songs"] == 20 and past.wrapped(plays, 2022) is None
    assert client.get("/api/past/wrapped/2023").status_code == 404


def test_when_and_eras_routes(client):
    db = client.app.state.db
    for i in range(3):
        db.add_history(yt_track("a", "One", "Mara"), at=time.time() - 300 * i)
    d = client.get("/api/past/when").json()
    assert d["plays"] == 3 and sum(d["grid"]) == 3
    cell = d["grid"].index(max(d["grid"]))
    assert client.get(f"/api/past/when/{cell}?days=30").json()["tracks"][0]["title"] == "One"
    assert client.get("/api/past/eras").json() == {"eras": []} and not any(d["moods"])


def test_each_hour_has_a_mood(client):
    """Against what you usually play: loud and happy on Monday morning, calm and sad at night."""
    st, monday = client.app.state, datetime(2026, 11, 2)
    loud, calm = yt_track("l", "Loud", "Mara"), yt_track("c", "Calm", "Mara")
    st.ear.places = lambda: [{"track": loud, "x": .8, "y": .9}, {"track": calm, "x": .6, "y": .2}]
    for t, hour in ((loud, 8), (calm, 23)):
        for i in range(4):
            st.db.add_history(t, at=monday.replace(hour=hour).timestamp() + i * 300)
    d = client.get("/api/past/when").json()
    assert d["moods"][8] == "happy" and d["moods"][23] == "quiet" and d["moods"][9] is None
    assert d["parts"]["week-morning"]["mood"] == "happy" and d["parts"]["weekend-morning"]["mood"] is None


def test_wrapped_route(client):
    db = client.app.state.db
    with db.conn() as c:
        for i in range(25):
            t = yt_track(f"s{i % 5}", f"Song {i % 5}", "Mara")
            c.execute("INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)", (t.id, t.model_dump_json(), datetime(2023, 3, 1 + i, 23).timestamp()))
    w = client.get("/api/past/wrapped/2023").json()
    assert w["plays"] == 25 and w["top_songs"][0]["plays"] == 5 and w["find"]["title"].startswith("Song")


def test_another_copy_plays_when_the_sound_never_arrives(client, fake_yt):
    """YouTube gives an address, but nothing comes from there."""
    import httpx
    app, asked = client.app.state, []
    t = yt_track("slow", "First Light", "Artist A", 2)
    new(client, [t])
    client.post("/api/player/play", json={"tracks": [t.model_dump()], "start": 0})

    def nothing(req):
        asked.append(req.url)
        raise httpx.ConnectTimeout("no answer") if len(asked) == 1 else httpx.ConnectError("refused")
    app.http = httpx.AsyncClient(transport=httpx.MockTransport(nothing))
    client.put("/api/tidy/stand-in", json={"on": False})
    r = client.get(f"/api/stream/{t.id}")
    assert r.status_code == 502 and "didn't arrive" in r.json()["detail"] and len(asked) == 1
    client.put("/api/tidy/stand-in", json={"on": True})
    assert client.get(f"/api/stream/{t.id}", headers={"Range": "bytes=4194304-"}).status_code == 502  # halfway: not from another file
    r = client.get(f"/api/stream/{t.id}")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg"
    app.tidy.files = lambda t: []
    app.tidy.standing[t.id] = yt_track("gone", "First Light", "Artist A", 2)
    assert client.get(f"/api/stream/{t.id}").status_code == 502 and t.id not in app.tidy.standing  # a copy that stops working isn't kept


def test_better_sound_is_a_number():
    from pulsar.songs import quality
    flac, opus, aac, mp3 = ({"codec": c, "kbps": k} for c, k in (("flac", 900), ("opus", 160), ("mp4a.40.2", 128), ("mp3", 128)))
    assert quality(flac) > quality(opus) > quality(aac) > quality(mp3) and quality({"codec": "mp3"}) is None and quality({}) is None


def test_merging_copies_keeps_what_you_wrote(client):
    st, db = client.app.state, client.app.state.db
    a, b = yt_track("a", "One"), yt_track("b", "One")
    new(client, [a, b])
    st.songs.set(a, {"note": "from the film"})
    st.songs.set(b, {"note": "live in Lyon", "stars": 4.0, "start": 3.0})
    st.songs.tag([b], add=["gym"])
    r = client.post("/api/tidy/merge", json={"key": tidy.song_key(a), "keep": a.id}).json()
    got = st.songs.get(a.id)
    assert got["note"] == "from the film\n\nlive in Lyon" and got["stars"] == 4.0 and got["tags"] == ["gym"] and not got["start"]
    assert not (st.songs.get(b.id) or {}).get("note") and len(st.songs.notes()) == 1
    client.post(f"/api/undo/{r['undo']}")
    was, other = st.songs.get(a.id), st.songs.get(b.id)
    assert was["note"] == "from the film" and not was["stars"] and not was["tags"]
    assert (other["note"], other["stars"], other["start"], other["tags"]) == ("live in Lyon", 4.0, 3.0, ["gym"])
    assert db.playlist(client.get("/api/playlists").json()["playlists"][0]["id"])["count"] == 2
