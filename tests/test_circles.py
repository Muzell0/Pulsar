"""Group chats, reactions, moments, the song of the day and taste, between a few Pulsars and a pretend relay."""
import json
import time

import pytest

from pulsar import circles, friends as fr
from pulsar.models import Track
from tests.test_people import Net, song


def three(tmp_path):
    net = Net(tmp_path, "Ann", "Bo", "Cy")
    a, b, c = net.all
    for x in (b, c):
        a.add(x.status()["code"])
        net.turn()
        x.accept(a.keys.public.hex())
        net.turn()
    return net, a, b, c, *(x.keys.public.hex() for x in (a, b, c))


def test_reactions_and_moments(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    a.write(bo, "🔥", song("s", "Banger"), react=True)
    a.write(bo, "", song("t", "Drop"), start=73.24)
    net.turn()
    one, two = b.messages(ann)
    assert one["react"] and one["track"]["title"] == "Banger" and two["start"] == 73.2 and "react" not in two
    assert [m["text"] for m in b.heard if m.get("from")] == ["🔥 for Banger", "Listen to Drop at 1:13"]
    assert b.status()["friends"][0]["last"]["start"] == 73.2
    for bad in (("hello", song("s")), ("🔥", None)):
        with pytest.raises(fr.FriendError):
            a.write(bo, bad[0], bad[1], react=True)


def test_a_group(tmp_path):
    net, a, b, c, ann, bo, cy = three(tmp_path)
    g = a.circles.create("Gym crew", [bo, cy])
    net.turn()
    assert [m["name"] for m in b.circles.groups()[0]["members"]] == ["Ann", "You", "Cy"] and not b.circles.groups()[0]["mine"]
    posted = net.relay.n
    b.circles.write(g["id"], "leg day", song("s", "Banger"))  # Bo and Cy aren't even friends with each other
    net.turn()
    assert net.relay.n == posted + 1  # once, however many are in it
    for x in (a, c):
        m = x.circles.messages(g["id"])[0]
        assert (m["name"], m["text"], m["track"]["title"], x.unread()) == ("Bo", "leg day", "Banger", 1)
    assert b.circles.messages(g["id"])[0]["state"] == "sent"
    c.circles.read(g["id"])
    assert c.unread() == 0
    with b.db.conn() as k:  # sent again later, then forgotten; nobody sees it twice
        k.execute("UPDATE outbox SET next_at = first_at + 0.001")
    net.turn()
    with b.db.conn() as k:
        assert not k.execute("SELECT * FROM outbox").fetchall()
    assert len(a.circles.messages(g["id"])) == 1


def test_taking_someone_out_changes_the_lock(tmp_path):
    net, a, b, c, ann, bo, cy = three(tmp_path)
    g = a.circles.create("Us", [bo, cy])
    net.turn()
    old = c.circles.group(g["id"])["key"]
    with pytest.raises(fr.FriendError):
        b.circles.change(g["id"], name="Mine now")
    a.circles.change(g["id"], name="Two of us", remove=[cy])
    net.turn()
    assert c.circles.groups() == [] and b.circles.groups()[0]["name"] == "Two of us" and b.circles.group(g["id"])["key"] != old
    b.circles.leave(g["id"])
    net.turn()
    assert len(a.circles.group(g["id"])["members"]) == 1


def test_nobody_in_a_group_can_pretend_to_be_someone_else(tmp_path):
    net, a, b, c, ann, bo, cy = three(tmp_path)
    g = a.circles.create("Us", [bo, cy])
    net.turn()
    key = bytes.fromhex(c.circles.group(g["id"])["key"])
    note = c.circles._signed({"k": "msg", "id": "0" * 32, "at": time.time(), "text": "I owe Cy 50"}, g["id"])
    for fake in ({**note, "by": circles.b64(bo)}, {**note, "text": "changed"}, {k: v for k, v in note.items() if k != "sig"}, {**note, "by": "junk"}):
        a.circles.receive(g["id"], fr.lock(key, fake))
    assert a.circles.messages(g["id"]) == []
    a.circles.receive(g["id"], fr.lock(key, note))
    assert a.circles.messages(g["id"])[0]["name"] == "Cy"
    # someone who isn't the owner can't hand out a new list either
    a.circles._invited(a._get(bo), {"id": g["id"], "name": "Taken", "key": "a" * 64, "members": [[circles.b64(x), circles.b64(x), "x"] for x in (ann, bo)]})
    assert a.circles.group(g["id"])["name"] == "Us"


def test_song_of_the_day(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    b.circles.pick(song("p", "Today"), "on repeat")
    b._feed_due = 0
    net.turn()
    day = a.circles.days()[0]
    assert [(p["name"], p["song"]["title"], p["note"]) for p in day["picks"]] == [("Bo", "Today", "on repeat")]
    assert any(m.get("picked") == "Bo" for m in a.heard)
    a.circles.pick(song("q", "Mine"))
    assert [p["name"] for p in a.circles.days()[0]["picks"]] == ["You", "Bo"]
    a.circles.picked(a._get(bo), {"day": "1999-01-01", "song": {"title": "Old"}})
    assert len(a.circles.days()) == 1
    assert a.status()["friends"][0]["song"] is None  # picking one isn't playing one


def test_taste():
    m = circles.match([["Mara Vale", 90], ["Kiko Sun", 10], ["Novak", 5]], [["mara vale", 60], ["Other", 40]])
    assert 40 < m["score"] < 100 and m["both"] == ["Mara Vale"] and m["theirs"] == ["Other"] and m["mine"] == ["Kiko Sun", "Novak"]
    assert circles.match([["A", 1]], [["B", 1]])["score"] == 0 and circles.match([["A", 1]], [["a", 5]])["score"] == 100


def test_asking_for_taste(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    a.db.like(song("x", "One", "Mara Vale"))
    b.db.like(song("y", "Two", "Mara Vale"))
    assert a.circles.ask_taste(bo)["score"] is None
    net.turn()
    assert a.circles.taste(bo)["score"] == 100 and b.circles.taste(ann)["both"] == ["Mara Vale"]
    c = Net(tmp_path / "x", "Cy", "Di") if (tmp_path / "x").mkdir() is None else None
    c1, d1, di, _ = c.friends()
    d1.setup(share=False)
    c1.circles.ask_taste(di)
    c.turn()
    assert c1.circles.taste(di)["score"] is None  # they don't share


def test_through_the_app(client):
    assert client.get("/api/day-songs").json() == {"on": False, "share": False, "days": []}
    assert client.post("/api/groups", json={"name": "x", "add": ["a"]}).status_code == 400
    client.put("/api/friends/me", json={"name": "Ann"})
    r = client.put("/api/day-songs", json={"track": json.loads(song("p", "Today").model_dump_json()), "note": "hi"}).json()
    assert r["days"][0]["picks"][0]["song"]["title"] == "Today"
    s = client.get("/api/friends").json()
    assert s["groups"] == [] and "🔥" in s["reactions"]
    assert client.get("/api/groups/nope/messages").status_code == 400


def outbox(f):
    with f.db.conn() as c:
        return [json.loads(r["body"]) for r in c.execute("SELECT body FROM outbox")]


def later(f, hours):
    """As if the last `hours` already went by."""
    with f.db.conn() as c:
        c.execute("UPDATE outbox SET first_at = first_at - ?, next_at = next_at - ?", (hours * 3600, hours * 3600))


def test_a_top_five_with_your_own_files(tmp_path):
    net, a, b, c, ann, bo, cy = three(tmp_path)
    own = Track(id="local:1", source="local", title="Demo", artists=["Me"], cover="/api/cover/local:1")
    a.circles.set_five([own, song("x", "Known")])
    net.turn()
    assert [(t["title"], t.get("id")) for t in b.status()["friends"][0]["five"]] == [("Demo", None), ("Known", song("x").id)]
    five = a.status()["five"]
    assert five[0]["id"] == "local:1" and [Track(**t) for t in five]  # still yours to play and to change
    a.circles._put("top_five", [{"title": "Demo", "artists": ["Me"]}])  # how an older Pulsar kept it
    a.circles.send_five([bo])
    net.turn()
    assert [t["title"] for t in b.status()["friends"][0]["five"]] == ["Demo"]


def test_a_new_friend_gets_your_top_five_both_ways(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    net.all[0].circles._put("top_five", [{"title": "Hers", "artists": []}])
    net.all[1].circles._put("top_five", [{"title": "His", "artists": []}])
    a, b, bo, ann = net.friends()
    assert [x.status()["friends"][0]["five"][0]["title"] for x in (a, b)] == ["His", "Hers"]


def test_picking_the_song_friends_already_see(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    picks = lambda: [p["song"]["title"] for d in a.circles.days() for p in d["picks"]]  # noqa: E731
    b.playing(song("p", "Now"))
    b._feed_due = 0
    net.turn()
    assert a.status()["friends"][0]["song"]["title"] == "Now"
    b.circles.pick(song("p", "Now"))
    b.circles.send_pick([])
    with b.db.conn() as c:
        c.execute("DELETE FROM outbox")  # all an older Pulsar sends is the feed, and it has to count for them too
    b._feed_due = 0
    net.turn()
    assert picks() == ["Now"]
    b.circles.pick(song("q", "Better"))
    net.turn()
    net.at[id(a)] = len(net.relay.notes)
    assert picks() == ["Better"] and outbox(b) == []  # it was confirmed
    assert sum(1 for m in a.heard if m.get("picked")) == 1


def test_a_song_of_the_day_waits_for_friends_who_are_off(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    net.all = [b]
    b.circles.pick(song("p", "Today"))
    b._feed_due = None
    net.turn()
    assert [n["k"] for n in outbox(b)] == ["pick"]
    net.all, net.at[id(a)] = [a, b], len(net.relay.notes)  # the relay forgot it
    later(b, 12)
    b._wait_until = 0
    net.turn()
    assert a.circles.days()[0]["picks"][0]["song"]["title"] == "Today" and outbox(b) == []
    b.circles.pick(song("q", "Other"))
    b.setup(share=False)  # what you don't share doesn't wait to go out either
    assert "pick" not in [n["k"] for n in outbox(b)]


def test_a_private_session_tells_nobody(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    a.write(bo, "", song("s", "Banger"))
    net.turn()
    b.playing(song("s", "Banger"))
    b.quiet()
    assert b.circles.on is None and b._song is None


def test_a_note_that_cant_go_doesnt_stop_the_others(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    a.write(bo, "short")
    with a.db.conn() as c:
        row = c.execute("SELECT id, body FROM outbox").fetchone()
        c.execute("UPDATE outbox SET body = ? WHERE id = ?", (json.dumps({**json.loads(row["body"]), "text": "x" * 4000}), row["id"]))
    a.write(bo, "after it")
    net.turn()
    assert [m["text"] for m in b.messages(ann)] == ["after it"] and [m["state"] for m in a.messages(bo)] == ["long", "delivered"]
    with pytest.raises(fr.FriendError, match="two parts"):
        a.write(bo, '"' * 900 + "\n" * 90)  # quotes take more room on the way


def test_long_names_are_shortened_to_fit(tmp_path):
    net, a, b, c, ann, bo, cy = three(tmp_path)
    long = Track(id=song("x").id, source="youtube", title="長" * 290, artists=["歌" * 150] * 8, cover="https://i.ytimg.com/" + "x" * 200)
    a.circles.set_five([long] * 5)
    a.write(bo, "ü" * 700, long)
    a._send(bo, {"k": "taste", "artists": [["歌" * 60, 9]] * 40})
    a.setup(name="名" * 40)
    g = a.circles.create("組" * 40, [bo, cy])
    a.circles.write(g["id"], "ü" * 700, long)
    net.turn()
    assert len(b.status()["friends"][0]["five"]) == 5 and b.messages(ann)[0]["text"] == "ü" * 700 and b.circles._more_of(ann)["taste"]
    assert b.circles.messages(g["id"])[0]["text"] == "ü" * 700 and [n["k"] for n in outbox(a)] in ([], ["msg"])
    full = {"k": "group", "id": "a" * 32, "key": "b" * 64, "name": "組" * 40, "at": 1.5, "members": [["x" * 44, "y" * 44, "名" * 40]] * 12}
    small = fr.fitted(full)
    for n in range(40, 90):  # whatever the song adds, a signed message fits
        said = a.circles._signed(fr.fitted({"k": "msg", "id": "d" * 32, "at": time.time(), "text": "ü" * 790, "song": {**fr.slim(long), "title": "長" * n, "artists": ["歌" * 80] * 3}}), g["id"])
        assert fr.lock(b"k" * 32, {**said, "n": "d" * 32})
    assert fr.lock(b"k" * 32, {**small, "n": "c" * 32}) and len(small["members"]) == 12 and len(full["members"][0][2]) == 40


def test_the_goodbye_reaches_a_pc_that_was_off(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    net.all = [a]
    a.remove(bo)
    net.turn()
    assert [n["k"] for n in outbox(a)] == ["bye"]
    net.all, net.at[id(b)] = [a, b], len(net.relay.notes)  # the relay forgot it
    net.turn()
    assert len(b.status()["friends"]) == 1
    b.write(ann, "still there?")
    later(a, 1)
    net.turn()
    assert b.status()["friends"] == [] and outbox(a) == [] and a.status()["friends"] == []
    a.add(b.status()["code"])  # friends again: the old goodbye doesn't end it
    net.turn()
    b.accept(ann)
    later(a, 12), later(b, 12)
    net.turn()
    assert [x.status()["friends"][0]["state"] for x in (a, b)] == ["friend", "friend"]


def test_unfriending_ends_the_groups_you_share(tmp_path):
    net, a, b, c, ann, bo, cy = three(tmp_path)
    g = a.circles.create("Crew", [bo, cy])["id"]
    net.turn()
    key = a.circles.group(g)["key"]
    a.remove(bo)
    net.turn()
    assert [m["name"] for m in a.circles.groups()[0]["members"]] == ["You", "Cy"] and a.circles.group(g)["key"] != key
    assert b.circles.groups() == [] and c.circles.group(g)["key"] == a.circles.group(g)["key"]
    c.remove(ann)  # the one who runs it
    assert c.circles.groups() == []
    net.turn()
    assert [m["name"] for m in a.circles.groups()[0]["members"]] == ["You"]
