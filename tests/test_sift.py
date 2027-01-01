"""Shuffle that feels shuffled, skips, resting songs, capsules, splitting, merging, pasted lists, the kitchen timer."""
import json
import random
import time

import pytest

from pulsar import sift
from pulsar.shuffle import spread
from tests.conftest import yt_track
from tests.test_out import WEB as PAGES, node


def _on(client, fn, *a, **k):
    """The player lives on the server's own loop."""
    async def run():
        return fn(*a, **k)
    return client.portal.call(run)


def _wait(client, job):
    for _ in range(100):
        j = next(j for j in client.get("/api/import/jobs").json()["jobs"] if j["id"] == job["id"])
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.05)


def _play(db, track, at):
    with db.conn() as c:
        c.execute("INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)", (track.id, track.model_dump_json(), at))


def test_shuffle_keeps_an_artist_apart():
    songs = [yt_track(f"{a}{i}", f"{a} {i}", a) for a, n in (("A", 10), ("B", 6), ("C", 5), ("D", 4)) for i in range(n)]
    for seed in range(40):
        random.seed(seed)
        order = spread(songs, after=songs[0])
        assert sorted(order) == list(range(len(songs)))
        names = ["A", *(songs[i].artists[0] for i in order)]
        assert sum(a == b for a, b in zip(names, names[1:])) <= 1
    assert spread([]) == []
    assert sorted(spread([yt_track(str(i)) for i in range(9)])) == list(range(9))  # one artist only


def test_a_song_once_more(client):
    p = client.app.state.player
    a, b = yt_track("a", "One"), yt_track("b", "Two")
    _on(client, p.play, [a, b], start=0, shuffle=False)
    assert client.post("/api/player/once", json={}).json() == {"once": True}
    assert p.auto_next() is None and p.snapshot()["once"]
    _on(client, p.ended, p.output)
    assert p.current.id == a.id and not p.once
    _on(client, p.ended, p.output)
    assert p.current.id == b.id


def test_a_resting_song_sits_out(client):
    st = client.app.state
    a, b, c = (yt_track(x, x) for x in "abc")
    _on(client, st.player.play, [a, b, c], start=0, shuffle=False)
    client.post("/api/rest", json={"track": b.model_dump()})
    assert [t.id for t in st.player.queue] == [a.id, c.id]
    _on(client, st.player.play, [a, b, c], start=0, shuffle=False)
    assert b.id not in [t.id for t in st.player.queue]
    _on(client, st.player.play, [a, b, c], start=1, shuffle=False)  # you picked it yourself
    assert st.player.current.id == b.id
    assert [t["id"] for t in client.get("/api/picks/resting").json()["tracks"]] == [b.id]
    assert st.db.radio_filter([a, b]) == [a]
    client.delete(f"/api/rest/{b.id}")
    _on(client, st.player.play, [a, b, c], start=0, shuffle=False)
    assert len(st.player.queue) == 3


def test_what_you_skip(client):
    db = client.app.state.db
    skipped, loved = yt_track("skip", "Skipped"), yt_track("love", "Loved")
    old = time.time() - 100 * 86400
    for i in range(4):
        _play(db, skipped, old + i * 1000)
        _play(db, loved, old + i * 1000 + 15)
    once = yt_track("once", "Barely heard")
    _play(db, once, old + 9000)
    _play(db, loved, old + 9004)
    pid = db.create_playlist("Mix")
    db.add_to_playlist(pid, [skipped, loved])
    got = client.get("/api/picks/skipped").json()["tracks"]
    assert [t["title"] for t in got] == ["Skipped"] and got[0]["where"] == "Skipped 4 of 4 times"
    assert [t["title"] for t in client.get("/api/picks/second").json()["tracks"]] == ["Barely heard"]
    r = client.post("/api/picks/skipped/clear", json={"ids": [skipped.id]}).json()
    assert r["removed"] == 1 and len(db.playlist(pid)["tracks"]) == 1
    client.post(f"/api/undo/{r['undo']}")
    assert [t.title for t in db.playlist(pid)["tracks"]] == ["Skipped", "Loved"]


def test_merge_split_and_songs_in_no_playlist(client):
    st = client.app.state
    a = [yt_track(f"a{i}", f"A{i}", "Alpha") for i in range(5)]
    b = [yt_track(f"b{i}", f"B{i}", "Beta") for i in range(2)]
    one, two = st.db.create_playlist("One"), st.db.create_playlist("Two")
    st.db.add_to_playlist(one, a)
    st.db.add_to_playlist(two, [*b, a[0]])
    r = client.post("/api/playlists/merge", json={"ids": [one, two], "name": "Both"}).json()
    assert (r["count"], r["doubles"]) == (7, 1)
    look = client.post(f"/api/playlists/{r['id']}/split", json={"by": "artist"}).json()["groups"]
    assert [(g["name"], g["count"]) for g in look] == [("Alpha", 5), ("Everything else", 2)]
    made = client.post(f"/api/playlists/{r['id']}/split", json={"by": "artist", "make": ["Alpha"]}).json()
    assert made["made"] == 1
    assert client.post("/api/playlists/merge", json={"ids": [one, "nope"], "name": "x"}).status_code == 404
    lone = yt_track("lone", "Lonely")
    client.put("/api/likes", json=lone.model_dump())
    assert [t["title"] for t in client.get("/api/picks/unsorted").json()["tracks"]] == ["Lonely"]


def test_a_time_capsule(client):
    st = client.app.state
    pid = st.db.create_playlist("Summer")
    st.db.add_to_playlist(pid, [yt_track("a")])
    assert client.post(f"/api/capsules/{pid}", json={"opens": 5}).status_code == 400
    r = client.post(f"/api/capsules/{pid}", json={"opens": time.time() + 9e6}).json()
    assert not st.db.playlist(pid) and client.get("/api/capsules").json()["capsules"][0]["name"] == "Summer"
    client.post(f"/api/undo/{r['undo']}")
    back = next(p for p in st.db.playlists() if p["name"] == "Summer")
    client.post(f"/api/capsules/{back['id']}", json={"opens": time.time() + 9e6})
    opened = st.capsules.open_due(now=time.time() + 1e7)
    assert opened[0]["name"] == "Summer" and "time capsule" in st.db.playlist(opened[0]["id"])["description"]
    assert st.capsules.open_due(now=time.time() + 1e7) == []


def test_a_capsule_keeps_everything_and_never_gets_lost(client, monkeypatch):
    from pulsar import keep
    st, db = client.app.state, client.app.state.db
    pid, fid = db.create_playlist("Winter", "cold", tracks=[yt_track("a"), yt_track("b")]), db.create_folder("Box")
    db.move_playlist(pid, fid)
    keep.set_cover(db, pid, "/api/playlist-cover/" + "a" * 16 + ".png")
    st.capsules.seal(pid, time.time() + 9e6)
    assert keep.trash(db) == []
    later = time.time() + 1e7
    real = keep.put_whole

    def stop(*a):
        real(*a)
        raise OSError("the power went out")
    monkeypatch.setattr(keep, "put_whole", stop)
    with pytest.raises(OSError):
        st.capsules.open_due(now=later)
    assert st.capsules.public()[0]["count"] == 2 and not db.playlist(pid)  # still there, and not twice
    monkeypatch.setattr(keep, "put_whole", real)
    st.capsules.open_due(now=later)
    p = db.playlist(pid)
    assert p["cover"] and p["folder_id"] == fid and p["count"] == 2 and not st.capsules.public()
    # one sealed by an older Pulsar
    st.past.put("capsules", {"old1": {"name": "Older", "description": "", "tracks": [yt_track("c").model_dump()], "dates": [5.0], "sealed": 1e9, "opens": 1.1e9}})
    assert st.capsules.open_due()[0]["name"] == "Older" and db.playlist("old1")["added"][0][0] == 5.0


def test_reading_a_pasted_list():
    text = """# my list
    1. Daft Punk - One More Time (Official Video) 5:20
    2) Queen – Bohemian Rhapsody
    "Halo" by Beyoncé
    - [x] Dreams by Fleetwood Mac
    Mr. Brightside
    https://example.com
    """
    assert sift.read_list(text) == [("Daft Punk", "One More Time"), ("Queen", "Bohemian Rhapsody"), ("\0Beyoncé", "Halo"), ("\0Fleetwood Mac", "Dreams"), ("Mr. Brightside", "")]


def test_pasting_makes_a_playlist(client):
    job = client.post("/api/list/paste", json={"name": "Pasted", "text": "Artist - One\nArtist - Two"}).json()["job"]
    assert _wait(client, job)["matched"] == 2
    p = next(p for p in client.get("/api/playlists").json()["playlists"] if p["name"] == "Pasted")
    assert [t.title for t in client.app.state.db.playlist(p["id"])["tracks"]] == ["One", "Two"]
    assert client.post("/api/list/paste", json={"text": "# ---"}).status_code == 400


def test_the_spreadsheet_has_no_formulas(client):
    client.put("/api/likes", json=yt_track("x", "=HYPERLINK(1)", "Me").model_dump())
    r = client.get("/api/library/spreadsheet")
    assert "'=HYPERLINK(1)" in r.text and "attachment" in r.headers["content-disposition"]


def test_files_you_never_played_are_in_it_too(client):
    assert "First Light" in client.get("/api/library/spreadsheet").text
    r = client.post("/api/smart/look", json={"name": "x", "rules": {"rules": [["source", "is", "local"], ["plays", "under", 1]]}}).json()
    assert {t["title"] for t in r["tracks"]} == {"First Light", "Second Wind"}
    t = next(t for t in client.app.state.db.local_tracks() if t.title == "First Light")
    client.app.state.db.save_lyrics(t.id, source="lrclib", synced=None, plain="nobody knows the morning like I do")
    assert [x["title"] for x in client.app.state.words.search("the morning like I do")] == ["First Light"]


@pytest.mark.parametrize("minutes", [12, 45, 90])
def test_songs_that_end_when_the_time_is_up(minutes):
    random.seed(4)
    songs = [yt_track(f"s{i}", f"S{i}", duration=random.randint(120, 330)) for i in range(150)]
    got = sift.fit(songs, minutes * 60)
    total = sum(t.duration for t in got)
    assert minutes * 60 - 3 <= total <= minutes * 60 and len({t.id for t in got}) == len(got)


def test_the_kitchen_timer_ends_the_music(client):
    st = client.app.state
    assert client.post("/api/player/timer", json={"minutes": 20}).status_code == 400
    for i in range(60):
        client.put("/api/likes", json=yt_track(f"k{i}", f"K{i}", f"Artist {i}", duration=150 + i * 3).model_dump())
    r = client.post("/api/player/timer", json={"minutes": 20}).json()
    assert abs(r["ends"] - time.time() - 1200) < 10
    done = []
    st.player.on_finish = done.append
    st.player.autoplay = True
    for _ in range(r["songs"]):
        _on(client, st.player.ended, st.player.output)
    assert done == ["timer"] and st.player.finish is None and not st.player.playing


def test_albums_in_a_row(client, fake_yt):
    client.put("/api/likes", json={**yt_track("q", "Q").model_dump(), "album": "LP", "album_id": "MPREx"})
    assert client.post("/api/player/albums", json={}).json()["name"] == "LP"
    assert client.app.state.player.shuffle is False


def test_album_of_the_day_says_why(client, fake_yt):
    async def album(bid):
        return {"id": bid, "name": "LP", "kind": "Album", "year": "2024", "artists": ["A"], "artist_id": None, "cover": None,
                "tracks": [yt_track(f"b{i}", f"Track {i}").model_dump() for i in range(9)]}
    fake_yt.album = album
    client.put("/api/likes", json={**yt_track("b1", "Track 1").model_dump(), "album": "LP", "album_id": "MPREx"})
    a = client.get("/api/today").json()["album"]
    assert a["name"] == "LP" and "Track 1" in a["why"]
    assert client.get("/api/today").json()["album"] == a


def test_an_albums_birthday(client):
    from datetime import date
    for i in "12":
        client.put("/api/likes", json={**yt_track(i, f"T{i}", "Artist").model_dump(), "album": "Old One", "album_id": "MPREo"})
    f = client.app.state.facts
    today = date.today()
    client.app.state.past.put("album_dates", {next(iter(f.albums())): f"2001-{today:%m-%d}"})
    assert f.birthdays()[0]["years"] == today.year - 2001
    assert f.years()["MPREo"] == 2001


def test_the_words_for_them(client):
    say = lambda t: client.post("/api/say", json={"text": t}).json()["text"]  # noqa: E731
    assert "Nothing is playing" in say("once more")
    assert "No albums" in say("shuffle albums")
    assert "Not enough songs" in say("kitchen timer 11")
    _on(client, client.app.state.player.play, [yt_track("a", "One")], start=0)
    assert say("play this again") == "One plays once more"


def test_play_from_the_library_says_which_list_it_is():
    got = node("""const sent = [];
      globalThis.fetch = async (url, o = {}) => { if (o.method === 'POST') sent.push([url, JSON.parse(o.body)]); return { ok: true, status: 200, json: async () => ({ tracks: [{ id: 'yt:a', title: 'A' }], ok: true }) }; };
      const { itemMenu } = await import('""" + (PAGES / "js" / "library.js").as_uri() + """');
      const it = { key: 'smart:q', kind: 'smart', id: 'q', href: '#/smart/q', name: 'Late' };
      await itemMenu(it).find((x) => x.text === 'Play').run();
      console.log(JSON.stringify(sent.find(([u]) => u.includes('/player/play'))[1]))""")
    assert got["source"] == {"href": "#/smart/q", "title": "Late", "kind": "Smart playlist"} and got["start"] is None


def test_a_list_with_names_in_it_plays_all_of_it():
    got = node("""document.querySelector = () => ({ classList: { add() {}, remove() {}, toggle() {} }, dataset: {}, setAttribute() {}, append() {} });
      globalThis.fetch = async (url, o) => { const b = JSON.parse(o.body); return b.title === 'Gone' ? { ok: false, status: 404, json: async () => ({ detail: 'no' }) } : { ok: true, status: 200, json: async () => ({ track: { id: 'yt:' + b.title, title: b.title } }) }; };
      const { withNames } = await import('""" + (PAGES / "js" / "store.js").as_uri() + """');
      const name = (title) => ({ id: 'old:' + title, title, artists: ['X'], lookup: true }), song = (title) => ({ id: 'yt:' + title, title });
      const out = async (...a) => { const r = await withNames(...a); return r && [r.tracks.map((t) => t.title), r.start, r.later.map((l) => [l.title, l.at])]; };
      console.log(JSON.stringify([await out([song('a'), name('b'), name('c'), song('d')], 2), await out([name('Gone'), name('b'), song('d')], null), await out([name('b'), song('d')], null, true), await out([name('Gone')], 0)]))""")
    assert got == [[["a", "c", "d"], 1, [["b", 1]]], [["b", "d"], 0, [["Gone", 0]]], [["d"], None, [["b", 0]]], None]


def _until(what):
    end = time.time() + 5
    while not what() and time.time() < end:
        time.sleep(0.01)
    assert what()


def test_names_are_looked_up_while_the_first_song_plays(client):
    st, asked = client.app.state, []
    st.player.connect("pc", "PC", True)

    async def find(youtube, title, artist):
        asked.append(title)
        if title == "Gone":
            raise RuntimeError("no answer")
        return yt_track(title, title)
    st.past.find = find
    later = [{"title": n, "artist": "X", "at": i} for i, n in ((0, "zero"), (2, "two"), (3, "Gone"), (5, "five"))]
    body = {"tracks": [yt_track(n, n).model_dump() for n in ("one", "four")], "start": 0, "later": later}
    for shuffle in (False, True):
        r = client.post("/api/player/play", json={**body, "shuffle": shuffle})
        assert r.status_code == 200, r.text
        _until(lambda: st.player.coming is None)
        if shuffle:
            assert st.player.queue[0].title == "one" and len(st.player.queue) == 5
            _on(client, st.player.set_shuffle, False)
        assert [t.title for t in st.player.queue] == ["zero", "one", "two", "four", "five"] and st.player.current.title == "one"
    assert asked[:4] == ["two", "Gone", "five", "zero"]  # what's next comes first


def test_undo_still_works_once_more_songs_arrived(client):
    st = client.app.state
    p = st.player
    p.connect("pc", "PC", True)
    client.post("/api/player/play", json={"tracks": [yt_track(f"o{i}", f"O{i}").model_dump() for i in range(6)]})

    async def find(youtube, title, artist):
        return yt_track(title, title)
    st.past.find = find
    r = client.post("/api/player/play", json={"tracks": [yt_track("n", "N").model_dump()], "later": [{"title": "m", "at": 1}]}).json()
    _until(lambda: len(p.queue) == 2)
    assert client.post(f"/api/undo/{r['undo']}").status_code == 200 and p.current.title == "O0"


def test_looking_up_stops_when_something_else_plays():
    from pulsar.player import Player
    p, mark = Player(), object()
    p.connect("pc", "PC")
    asked = []
    p.on_autoplay = asked.append
    p.play([yt_track("a", "A")], requester="pc", coming=mark)
    assert p.coming is mark and not asked  # more is on its way, so nothing similar is added yet
    p.all_arrived()
    assert asked
    p.play([yt_track("a", "A"), yt_track("b", "B")], requester="pc", coming=mark)
    p.clear()
    assert p.coming is None


def test_your_own_albums_play_in_track_order(client, tmp_path):
    db = client.app.state.db
    files = [("10 Last.mp3", "Last"), ("2 Second.mp3", "Second"), ("1 First.mp3", "First")]
    db.upsert_local([{"id": f"local:{t}", "path": str(tmp_path / "Mix" / f), "mtime": 1, "title": t, "artists": [f"By {t}"], "album": "Mixtape", "duration": 100, "has_cover": 0} for f, t in files]
                    + [{"id": "local:x", "path": str(tmp_path / "x.mp3"), "mtime": 1, "title": "X", "artists": ["X"], "album": "Single", "duration": 100, "has_cover": 0}])
    assert client.post("/api/player/albums", json={}).json() == {"name": "Mixtape", "more": 0, "undo": None}
    assert [t.title for t in client.app.state.player.queue] == ["First", "Second", "Last"]


def test_album_order_goes_by_the_tags(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pulsar.sources import local
    tags = {"a": {"discnumber": ["2/2"], "tracknumber": ["1"]}, "b": {"discnumber": ["1/2"], "tracknumber": ["2/9"]}, "c": {"discnumber": ["1"], "tracknumber": ["1"]}}
    monkeypatch.setattr(local.mutagen, "File", lambda path, easy: SimpleNamespace(tags=tags[path]))
    assert [t.title for t in local.album_order([(k, yt_track(k, k)) for k in "abc"])] == ["c", "b", "a"]


def test_another_copy_of_a_resting_song_wakes_it_too(client):
    a, b = yt_track("rest1", "Tired", "X"), yt_track("rest2", "Tired", "X")
    client.post("/api/rest", json={"track": a.model_dump()})
    assert client.app.state.rest.has(b)
    client.request("DELETE", f"/api/rest/{b.id}", json=b.model_dump())
    assert not client.app.state.rest.all()


def test_when_it_ends_knows_about_the_sleep_timer_and_trims():
    got = node("""const { left } = await import('""" + (PAGES / "js" / "sift.js").as_uri() + """');
      const a = { id: 'a', duration: 200 }, b = { id: 'b', duration: 100 }, s = (x) => ({ current: a, queue: [a, b], index: 0, repeat: 'off', ...x });
      console.log(JSON.stringify([left(s(), 50), left(s({ trim: { start: 0, end: 150 }, auto_next: { id: 'b', trim: { start: 10, end: 90 } } }), 50), left(s({ sleep: { end_of_song: true }, repeat: 'all' }), 50),
        left(s({ sleep: {} }), 50, 60), left(s({ sleep: {}, repeat: 'all' }), 50, 60), left(s({ sleep: {} }), 50, 9000), left(s({ repeat: 'all' }), 50), left(s({ once: true, trim: { start: 20, end: null } }), 50)]))""")
    assert got == [250, 180, 150, 60, 60, 250, None, 430]


def test_album_of_the_day_keeps_looking(client, fake_yt):
    """Small albums and ones that are gone don't leave the card empty for the day."""
    st, asked = client.app.state, []

    async def album(bid):
        asked.append(bid)
        if bid == "MPRE0":
            raise RuntimeError("gone")
        n = 9 if bid == "MPRE19" else 2
        return {"id": bid, "name": bid, "artists": ["A"], "cover": None, "tracks": [yt_track(f"{bid}_{i}", f"{bid} {i}").model_dump() for i in range(n)]}
    fake_yt.album = album
    for i in range(20):
        st.db.like(yt_track(f"MPRE{i}_0", f"MPRE{i} 0").model_copy(update={"album": f"MPRE{i}", "album_id": f"MPRE{i}"}))
    for _ in range(4):
        if a := client.get("/api/today").json()["album"]:
            break
    assert a["id"] == "MPRE19" and len([x for x in asked if x not in ("MPRE0", "MPRE19")]) == len({x for x in asked if x not in ("MPRE0", "MPRE19")})


def test_album_dates_come_in_by_themselves(client, monkeypatch):
    import asyncio

    from pulsar import facts
    monkeypatch.setattr(facts, "PAUSE", 0)
    st, asked = client.app.state, []
    for n in range(12):
        for i in "12":
            st.db.like(yt_track(f"{n}x{i}", f"T{n}{i}", "Artist").model_copy(update={"album": f"Album {n}"}))

    async def get(kind, **q):
        asked.append(q["query"])
        return {"release-groups": []}
    st.facts.mb.get = get
    assert [asyncio.run(st.facts.few()) for _ in range(3)] == [10, 2, 0] and len(asked) == 12 and len(st.facts.dates()) == 12
