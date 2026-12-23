"""Group chats, reactions, moments, the song of the day and taste, between a few Pulsars and a pretend relay."""
import json
import time

import pytest

from pulsar import circles, friends as fr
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
