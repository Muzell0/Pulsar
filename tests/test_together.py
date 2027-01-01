"""Party guests, voting, Blend and shared playlists."""
import time

import pytest

from pulsar import friends as fr
from pulsar import guests, together
from tests.test_circles import three
from tests.test_people import Net, song

ids = lambda f, pid: [t.id for t in f.db.playlist(pid)["tracks"]]  # noqa: E731


# ---- Blend ----
def test_both_sides_mix_the_same_blend():
    a = [{"title": f"A{i}", "artists": ["x"]} for i in range(30)] + [{"title": "Ours", "artists": ["z"]}]
    b = [{"title": f"B{i}", "artists": ["y"]} for i in range(30)] + [{"title": "ours", "artists": ["Z"]}]
    one = together.blended(a, b, "2026-12-23", "ab")
    assert one == together.blended(a, b, "2026-12-23", "ab") != together.blended(a, b, "2026-12-24", "ab")
    assert len(one) == 40 and one[0][1] == "both" and len({t["title"].lower() for t, _ in one}) == 40
    who = [w for _, w in one]
    assert abs(who.count("a") - who.count("b")) <= 1
    assert together.blended([], b, "2026-12-23", "ab") and together.blended([], [], "d", "ab") == []


def test_a_blend_needs_both(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    for i in range(30):
        a.db.like(song(f"a{i}", f"Ann song {i}", "Big Band Of Ann"))
        b.db.like(song(f"b{i}", f"Bo song {i}", "Bo's Artist"))
    a.db.like(song("both", "The one", "Shared"))
    b.db.like(song("both", "The one", "Shared"))
    assert a.together.blend(bo)["blend"] == "asked"
    net.turn()
    assert b.together.status()["blends"] == {ann: "wants"} and b.unread() == 1 and b.heard[-1]["blend_ask"] == "Ann"
    assert b.together.mixes() == [] and not a._feed_due
    with b.db.conn() as c:
        assert not c.execute("SELECT mine FROM blends").fetchone()[0]  # nothing of theirs is sent before they say yes
    b.together.blend(ann)
    net.turn()
    one, two = a.together.mix(bo), b.together.mix(ann)
    assert one["name"] == "Ann + Bo" and [t.id for t in one["tracks"]] == [t.id for t in two["tracks"]] and len(one["tracks"]) == 40
    assert one["tracks"][0].title == "The one" and one["blend"]["who"][one["tracks"][0].id] == "both"
    x = one["tracks"][1].id
    assert {one["blend"]["who"][x], two["blend"]["who"][x]} == {"me", "them"}
    assert one["blend"]["score"] > 0 and one["blend"]["both"] == ["Shared"]
    # A day later: only sent again when something changed
    n = net.relay.n
    a.together._set_blend(bo, mine_at=time.time() - 2 * 86400)
    a.together.tick()
    net.turn()
    assert net.relay.n == n
    a.db.like(song("new", "Brand new", "Fresh"))
    a.together._set_blend(bo, mine_at=time.time() - 2 * 86400)
    a.together.tick()
    net.turn()
    assert "Brand new" in str(b.together._blend(ann)["theirs"])
    b.together.end_blend(ann)
    net.turn()
    assert a.together.status()["blends"] == {} == b.together.status()["blends"]


def test_asking_each_other_is_a_yes(tmp_path):
    a, b, bo, ann = (net := Net(tmp_path, "Ann", "Bo")).friends()
    a.db.like(song("a")), b.db.like(song("b", "Other"))
    a.together.blend(bo), b.together.blend(ann)
    net.turn()
    assert a.together.blend_state(bo) == b.together.blend_state(ann) == {"blend": "on"}


# ---- shared playlists ----
def shared(tmp_path):
    net, a, b, c, ann, bo, cy = three(tmp_path)
    pid = a.db.create_playlist("Road trip", tracks=[song("one", "One"), song("two", "Two")])
    s = a.together.share(pid, [bo, cy])
    net.turn()
    pids = [x.together.join(s["id"])["playlist"] for x in (b, c)]
    net.turn()
    return net, a, b, c, pid, *pids, s["id"]


def test_everyone_adds_and_takes_out(tmp_path):
    net, a, b, c, pa, pb, pc, sid = shared(tmp_path)
    assert ids(a, pa) == ids(b, pb) == ids(c, pc) == [song("one").id, song("two").id] and b.db.playlist(pb)["name"] == "Road trip"
    b.db.add_to_playlist(pb, [song("three", "Three")])  # Bo and Cy aren't friends with each other
    b.together.tick()
    c.db.remove_from_playlist(pc, 0)
    c.together.tick()
    net.turn()
    for x, p in ((a, pa), (b, pb), (c, pc)):
        assert ids(x, p) == [song("two").id, song("three").id]
    assert [x.together.of(p)["who"][song("three").id] for x, p in ((a, pa), (b, pb), (c, pc))] == ["Bo", "You", "Bo"]
    assert any(m.get("shared_added") == 1 and m["by"] == "Bo" for m in c.heard)
    n = net.relay.n
    for x in (a, b, c):
        x.together.tick()
    net.turn()
    assert net.relay.n == n  # it settles


def test_order_files_and_names_stay_yours(tmp_path):
    from pulsar.models import Track
    net, a, b, c, pa, pb, pc, sid = shared(tmp_path)
    b.db.add_to_playlist(pb, [Track(id="local:1", source="local", title="Demo", artists=["Bo"])])
    b.db.replace_playlist_items(pb, list(reversed(b.db.playlist(pb)["tracks"])))
    b.together.tick()
    a.db.add_to_playlist(pa, [song("four", "Four")])
    a.db.update_playlist(pa, name="Long drive")
    a.together.tick()
    net.turn()
    assert ids(b, pb) == ["local:1", song("two").id, song("one").id, song("four").id] and "local:1" not in ids(a, pa)
    assert b.db.playlist(pb)["name"] == "Long drive"


def test_out_of_order_and_twice(tmp_path):
    net, a, b, c, pa, pb, pc, sid = shared(tmp_path)
    ann, one, now = a.keys.public.hex(), song("one"), time.time()
    gone, back = {"i": one.id, "at": now + 1, "x": 1}, {"i": one.id, "at": now + 2, "s": fr.slim(one), "d": now}
    for ops in ([back], [gone], [back], [gone]):  # the newest wins whatever comes last
        b.together._pl_note(b._get(ann), {"id": sid, "ops": ops})
    assert one.id in ids(b, pb)
    for bad in ([{"i": "local:1", "at": now + 9, "s": {"title": "x"}}], [{"i": song("z").id, "at": now, "s": fr.slim(one)}], ["x", {}, None], [{"i": 4, "at": "soon"}]):
        b.together._pl_note(b._get(ann), {"id": sid, "ops": bad})
    assert len(ids(b, pb)) == 2


def test_only_people_in_it_can_change_it(tmp_path):
    net, a, b, c, ann, bo, cy = three(tmp_path)
    pid = a.db.create_playlist("Mine", tracks=[song("one")])
    sid = a.together.share(pid, [bo])["id"]
    net.turn()
    op = {"id": sid, "ops": [{"i": song("one").id, "at": time.time() + 5, "x": 1}]}
    a.together._pl_note(a._get(cy), op)      # not in it
    a.together._pl_note(a._get(bo), op)      # hasn't said yes yet
    c.together._pl_note(c._get(ann), op)
    assert len(ids(a, pid)) == 1 and c.together.status()["shared"] == [] and b.unread() == 1
    b.together.leave(sid)                    # says no
    net.turn()
    assert a.together.status()["shared"][0]["people"] == []


def test_ending_and_leaving_keeps_the_songs(tmp_path):
    net, a, b, c, pa, pb, pc, sid = shared(tmp_path)
    c.db.delete_playlist(pc)  # deleting it is leaving
    c.together.tick()
    net.turn()
    assert [p["name"] for p in a.together.of(pa)["people"]] == ["Bo"] and len(ids(a, pa)) == 2
    a.remove(b.keys.public.hex())
    net.turn()
    assert b.together.of(pb) is None and len(ids(b, pb)) == 2


def test_big_and_odd_playlists(tmp_path):
    a, b, bo, ann = (net := Net(tmp_path, "Ann", "Bo")).friends()
    long = "🎵 a very long name for a song " * 7
    pid = a.db.create_playlist("Big", tracks=[song(f"n{i}", long, "ü" * 80) for i in range(60)])
    s = a.together.share(pid, [bo])
    net.turn()
    b.together.join(s["id"])
    for _ in range(4):
        net.turn()
    assert len(ids(b, b.together.of(b.db.playlists()[0]["id"])["playlist"])) == 60
    huge = a.db.create_playlist("Huge", tracks=[song(f"h{i}") for i in range(301)])
    with pytest.raises(fr.FriendError, match="300"):
        a.together.share(huge, [bo])


def test_a_full_playlist_keeps_everyones_songs(tmp_path, monkeypatch):
    monkeypatch.setattr(together, "MAX_SONGS", 4)
    net, a, b, c, pa, pb, pc, sid = shared(tmp_path)
    a.together.tick()
    a.db.add_to_playlist(pa, [song(x, x) for x in ("s3", "s4", "s5", "s6", "s7")])
    a.together.tick()
    net.turn()
    assert len(ids(b, pb)) == 4 and len(ids(a, pa)) == 7
    assert [(m["shared_full"], m["left"]) for m in a.heard if m.get("shared_full")] == [("Road trip", 3)]
    got = a.together.of(pa)
    assert (got["left_out"], got["most"], b.together.of(pb)["left_out"]) == (3, 4, 0)
    b.db.remove_from_playlist(pb, 0)
    b.together.tick()
    net.turn()
    assert ids(a, pa) == [song(x).id for x in ("two", "s3", "s4", "s5", "s6", "s7")]  # only what Bo took out went
    a.together.tick()
    net.turn()
    assert len(ids(b, pb)) == 4 and a.together.of(pa)["left_out"] == 2  # and the next one took its place
    assert sum(1 for m in a.heard if m.get("shared_full")) == 1
    a.db.add_to_playlist(pa, [song("one", "One")])  # the one that was taken out, added again while it's full
    a.together.tick()
    b.db.replace_playlist_items(pb, list(reversed(b.db.playlist(pb)["tracks"]))[1:])
    b.together.tick()
    net.turn()
    assert song("one").id in ids(a, pa)


def test_songs_keep_the_name_of_who_left(tmp_path):
    net, a, b, c, pa, pb, pc, sid = shared(tmp_path)
    b.db.add_to_playlist(pb, [song("three", "Three")])
    b.together.tick()
    net.turn()
    b.together.leave(sid)
    net.turn()
    three_ = song("three").id
    assert a.together.of(pa)["who"][three_] == "Bo" == c.together.of(pc)["who"][three_]
    c.together.leave(sid)
    net.turn()
    a.together.share(pa, [c.keys.public.hex()])  # someone who comes later sees it too
    net.turn()
    again = c.together.join(sid)["playlist"]
    net.turn()
    assert c.together.of(again)["who"][three_] == "Bo"


# ---- party ----
def party(client):
    st = client.app.state
    st.settings.host = "0.0.0.0"
    st.party.start()
    code = st.party.code
    you = [{"X-Guest": client.post(f"/api/guest/{code}/join", json={"name": n}).json()["you"]} for n in ("Sam", "Kim", "Lee")]
    return st, f"/api/guest/{code}", *you


def add(client, at, who, q, n=0):
    st = client.app.state
    for g in st.party.guests.values():
        g["asked_at"] = 0
    t = client.get(f"{at}/search", params={"q": q}, headers=who).json()["tracks"][n]
    return client.post(f"{at}/songs", json={"id": t["id"]}, headers=who), t["id"]


def test_guests_add_and_vote(client):
    client.post("/api/player/play", json={"tracks": [song(x, x.upper()).model_dump() for x in "abc"], "start": 0})
    st, at, sam, kim, lee = party(client)
    (r, x), (r2, y) = add(client, at, sam, "first", 0), add(client, at, kim, "second", 1)
    assert r.status_code == r2.status_code == 200
    q = lambda: [t.id for t in st.player.queue]  # noqa: E731
    b, c = song("b").id, song("c").id
    assert q() == [song("a").id, x, y, b, c] and st.player.current.id == song("a").id
    client.post(f"{at}/vote", json={"id": y, "way": 1}, headers=lee)
    assert q()[1:] == [y, x, b, c]
    for w in (sam, lee):
        client.post(f"{at}/vote", json={"id": c, "way": 1}, headers=w)  # your own queue can be voted up too
    assert q()[1:] == [c, y, x, b]
    seen = client.post(f"{at}/vote", json={"id": b, "way": -1}, headers=sam).json()
    assert [(t["votes"], t["mine"], t["by"]) for t in seen["next"]] == [(2, 1, ""), (1, 0, "Kim"), (0, 0, "Sam"), (-1, -1, "")]
    client.post(f"{at}/vote", json={"id": b, "way": -1}, headers=kim)
    assert b not in q()  # two of three don't want it
    assert client.delete(f"/api/guests/songs/{x}").status_code == 200 and x not in q()


def test_skipping_takes_most_of_the_room(client):
    client.post("/api/player/play", json={"tracks": [song(x).model_dump() for x in "ab"], "start": 0})
    st, at, sam, kim, lee = party(client)
    assert client.post(f"{at}/skip", headers=sam).json()["said"] == "1 more to skip it"
    client.post(f"{at}/skip", headers=sam)
    assert st.player.index == 0
    assert client.post(f"{at}/skip", headers=kim).json()["said"] == "Skipped" and st.player.index == 1
    st.party.set(skip=False)
    assert client.post(f"{at}/skip", headers=sam).status_code == 400


def test_the_host_can_be_asked_first(client):
    st, at, sam, kim, lee = party(client)
    st.party.set(ask=True, most=1)
    r, x = add(client, at, sam, "please")
    assert r.json()["asking"][0]["id"] == x and not st.player.queue
    assert add(client, at, sam, "more")[0].status_code == 400  # one at a time
    a = client.get("/api/guests").json()["asking"][0]
    client.post(f"/api/guests/asks/{a['id']}")
    assert st.player.current.id == x
    client.delete(f"/api/guests/people/{st.party.guest(sam['X-Guest'])['id']}")
    assert client.get(at, headers=sam).status_code == 400 and client.post(f"{at}/join", json={"name": "SAM"}).status_code == 400


def test_a_guest_gets_nothing_else(client):
    st, at, sam, *_ = party(client)
    st.settings.token = "secret"
    assert client.get(at, headers=sam).status_code == 200
    for path in ("/api/player", "/api/guests", "/api/likes", "/api/guests/code.svg", "/api/settings"):
        assert client.get(path, headers=sam).status_code == 401
    assert client.get("/api/guest/wrong", headers=sam).status_code == client.get(at).status_code == 400
    assert client.post(f"{at}/songs", json={"id": "local:1"}, headers=sam).status_code == 400
    assert client.post(f"{at}/songs", json={"id": song("made", "up").id}, headers=sam).status_code == 400
    st.party.stop()
    assert client.get(at, headers=sam).status_code == 400


def test_a_party_ends_by_itself(client):
    st, at, sam, *_ = party(client)
    st.party.started -= guests.LASTS + 1
    assert client.get(at, headers=sam).status_code == 400 and not client.get("/api/guests").json()["on"]


def test_starting_needs_other_devices_on(client):
    client.app.state.settings.host = "127.0.0.1"
    assert client.put("/api/guests", json={"on": True}).status_code == 400
    client.app.state.settings.host = "0.0.0.0"
    r = client.put("/api/guests", json={"on": True, "most": 3}).json()
    assert r["on"] and r["rules"]["most"] == 3
    if r["url"]:
        assert r["url"].endswith(r["code"]) and client.get("/api/guests/code.svg").text.startswith("<?xml")


def test_flags_in_long_mixes_come_along(tmp_path):
    """Yours go with a mix you share, new ones follow, and nobody gets them twice."""
    from pulsar.books import add_marks
    net, a, b, c, pa, pb, pc, sid = shared(tmp_path)

    def flags(x, t):
        with x.db.conn() as con:
            return [(r["position"], r["note"]) for r in con.execute("SELECT position, note FROM bookmarks WHERE track_id = ? ORDER BY position", (t.id,))]
    mix, short = song("mix", "Sunrise set").model_copy(update={"duration": 5400}), song("one", "One")
    add_marks(b.db, mix.id, [(600, "the drop"), (3000, "")])
    add_marks(b.db, short.id, [(30, "not a mix")])
    b.db.add_to_playlist(pb, [mix])
    b.together.tick()
    net.turn()
    assert flags(a, mix) == flags(c, mix) == [(600, "the drop"), (3000, "")] and flags(a, short) == []
    add_marks(c.db, mix.id, [(4000.5, "x" * 200)])
    c.together.tick()
    net.turn()
    assert flags(a, mix)[-1] == flags(b, mix)[-1] == (4000.5, "x" * 60) and len(flags(c, mix)) == 3
    n = net.relay.n
    for x in (a, b, c):
        x.together.tick()
    net.turn()
    assert net.relay.n == n  # it settles
    ann = b._get(a.keys.public.hex())
    for bad in ([[9999999, "after the end"]], [["nan", "x"]], "no", [[1]], [[-4, "x"]]):
        b.together._pl_note(ann, {"id": sid, "ops": [{"i": mix.id, "at": 1, "m": bad}]})
    assert len(flags(b, mix)) == 3


def test_a_friends_songs_for_guess_the_song(tmp_path):
    a, b, bo, ann = (net := Net(tmp_path, "Ann", "Bo")).friends()
    a.db.like(song("a")), b.db.like(song("b", "His"))
    with pytest.raises(fr.FriendError, match="Blend"):
        a.together.theirs(bo)
    a.together.blend(bo), b.together.blend(ann)
    net.turn()
    assert [t.title for t in a.together.theirs(bo)] == ["His"]
