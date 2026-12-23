"""Profiles, parental controls, concerts and friends."""
import asyncio
import json
import time

import httpx
import pytest

from pulsar import friends as fr
from pulsar.concerts import Concerts, geohash, parse
from pulsar.db import Database
from pulsar.limits import DEFAULT, KID, why_blocked
from pulsar.models import Track

from .conftest import yt_track


def song(vid, title="Song", artist="Artist", explicit=False):
    return yt_track(vid, title, artist).model_copy(update={"explicit": explicit})


def new_profile(c, name="Jamie", **more):
    r = c.post("/api/profiles", json={"name": name, **more})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def switch(c, pid, pin=None):
    return c.post("/api/profiles/switch", json={"id": pid, "pin": pin})


def liked(c):
    got = c.get("/api/likes").json()
    return got["tracks"] if isinstance(got, dict) else got


# ---- profiles ----
def test_each_profile_has_its_own_library(client):
    st = client.app.state
    st.db.like(song("mine", "Mine"))
    st.db.create_playlist("Road trip")
    kid = new_profile(client)
    assert switch(client, kid).status_code == 200
    assert liked(client) == []
    assert st.db.playlists() == [] and "Road trip" not in client.get("/api/playlists").text
    st.db.like(song("theirs", "Theirs"))
    assert switch(client, "me").status_code == 200
    assert [t["title"] for t in liked(client)] == ["Mine"]


def test_local_files_and_downloads_are_shared(client, fake_downloader):
    local = client.get("/api/library").json()
    pid = new_profile(client)
    st, t = client.app.state, song("shared")
    client.post("/api/downloads", json={"tracks": [t.model_dump()]})
    for _ in range(50):
        if t.id in st.db.downloaded_ids():
            break
        time.sleep(.05)
    switch(client, pid)
    assert t.id in st.db.downloaded_ids()
    assert client.get("/api/library").json() == local


def test_the_queue_waits_for_its_profile(client):
    p = client.app.state.player
    client.post("/api/player/play", json={"tracks": [song("a").model_dump(), song("b").model_dump()], "start": 1})
    pid = new_profile(client)
    switch(client, pid)
    assert p.queue == [] and not p.playing
    switch(client, "me")
    assert [t.id for t in p.queue] == [song("a").id, song("b").id] and p.index == 1 and not p.playing


def test_history_goes_to_the_profile_that_played_it(client):
    st = client.app.state
    owner = st.db
    pid = new_profile(client)
    switch(client, pid)
    client.post("/api/player/play", json={"tracks": [song("h").model_dump()], "start": 0})
    assert [t.id for _, t, _ in st.db.history()] == [song("h").id]
    assert owner.history() == []


def test_deleting_a_profile(client):
    st = client.app.state
    pid = new_profile(client)
    folder = st.people.profiles.folder(pid)
    switch(client, pid)
    assert client.delete(f"/api/profiles/{pid}").status_code == 400  # not while it's on
    switch(client, "me")
    assert client.delete("/api/profiles/me").status_code == 400
    assert client.delete(f"/api/profiles/{pid}").status_code == 200
    assert not folder.exists()
    assert (st.settings.data_dir / "pulsar.db").exists()


def test_pc_to_pc_sync_is_always_the_owners_library(client):
    st = client.app.state
    pid = new_profile(client)
    switch(client, pid)
    st.db.like(song("secret", "Secret"))
    assert "Secret" not in client.get("/api/sync/snapshot").text


# ---- parental controls ----
def test_limits():
    clean, dirty, video = song("a"), song("b", explicit=True), song("c").model_copy(update={"explicit": None})
    mine = Track(id="local:1", source="local", title="Mine", artists=["Artist"])
    assert not any(why_blocked(t, DEFAULT) for t in (clean, dirty, video, mine))
    assert [bool(why_blocked(t, KID)) for t in (clean, dirty, video, mine)] == [False, True, True, False]
    assert all(why_blocked(t, {**DEFAULT, "artists": ["ARTIST"]}) for t in (clean, mine))


def kid_mode(c):
    assert c.put("/api/profiles/pin", json={"new": "4321"}).status_code == 200
    pid = new_profile(c, "Max", kid=True)
    assert switch(c, pid).status_code == 200
    return pid


def test_a_kid_profile_needs_a_pin_first(client):
    assert client.post("/api/profiles", json={"name": "Max", "kid": True}).status_code == 400


def test_leaving_a_kid_profile_takes_the_pin(client):
    kid_mode(client)
    assert switch(client, "me").status_code == 403
    assert switch(client, "me", "0000").status_code == 403
    assert "4321" not in client.get("/api/profiles").text
    assert switch(client, "me", "4321").status_code == 200


def test_guessing_the_pin_gets_slow(client):
    kid_mode(client)
    for _ in range(5):
        switch(client, "me", "0000")
    assert switch(client, "me", "4321").status_code == 403


@pytest.mark.parametrize("method,path,body", [
    ("PATCH", "/api/profiles/{pid}", {"limits": {"explicit": True}}), ("POST", "/api/profiles", {"name": "New"}),
    ("PUT", "/api/profiles/pin", {"new": None, "old": "4321"}), ("PATCH", "/api/profiles/{pid}", {"kid": False}),
    ("PUT", "/api/settings", {}), ("PUT", "/api/friends/me", {"name": "Max"}), ("PUT", "/api/concerts/setup", {"place": "x"}),
    ("POST", "/api/update", {}), ("DELETE", "/api/profiles/{pid}", None)])
def test_a_kid_cant_change_the_rules(client, method, path, body):
    pid = kid_mode(client)
    assert client.request(method, path.format(pid=pid), json=body).status_code == 403


def test_a_kid_doesnt_see_the_pairing_code(client):
    kid_mode(client)
    s = client.get("/api/settings").json()
    assert s["pair_url"] is None and s["pair_code"] is None
    assert client.get("/api/settings/pair.svg").status_code == 403


def test_blocked_songs_dont_play_or_queue(client):
    kid_mode(client)
    p, dirty, ok = client.app.state.player, song("bad", "Bad", explicit=True), song("ok", "Ok")
    r = client.post("/api/player/play", json={"tracks": [dirty.model_dump()], "start": 0})
    assert 400 <= r.status_code < 500 and "Explicit" in r.json()["detail"]
    assert client.post("/api/player/play", json={"tracks": [dirty.model_dump(), ok.model_dump()], "start": 0}).status_code == 200
    assert [t.id for t in p.queue] == [ok.id]
    r = client.post("/api/queue/add", json={"tracks": [dirty.model_dump()]})
    assert r.status_code < 500 and dirty.id not in [t.id for t in p.queue]


def test_songs_in_lists_say_why_theyre_blocked(client):
    kid_mode(client)
    client.app.state.db.like(song("bad", explicit=True))
    assert "Explicit" in liked(client)[0]["blocked"]


def test_tightening_limits_clears_the_queue(client):
    p = client.app.state.player
    client.post("/api/player/play", json={"tracks": [song("a", artist="Nope").model_dump(), song("b").model_dump()], "start": 1})
    client.patch("/api/profiles/me", json={"limits": {"artists": ["nope"]}})
    assert [t.id for t in p.queue] == [song("b").id]


# ---- concerts ----
def event(eid, acts, day="2027-01-02", status="onsale"):
    return {"id": eid, "name": "Tour", "url": "https://www.ticketmaster.com/x", "dates": {"start": {"localDate": day, "localTime": "20:00:00"}, "status": {"code": status}},
            "_embedded": {"venues": [{"name": "Hall", "city": {"name": "Chicago"}, "state": {"stateCode": "IL"}}], "attractions": [{"name": a} for a in acts]}}


def test_geohash():
    assert geohash(57.64911, 10.40744, 9) == "u4pruydqq"


def test_concerts_only_counts_the_real_artist():
    data = {"_embedded": {"events": [event("1", ["Mara Vale", "Opener"]), event("2", ["Mara Vale Tribute"]), event("3", ["Mara Vale"], status="cancelled")]}}
    got = parse(data, "mara vale")
    assert [(e["id"], e["city"], e["time"], e["with"]) for e in got] == [("1", "Chicago, IL", "20:00", ["Opener"])]
    assert parse({}, "x") == parse(None, "x") == []


def test_concert_alerts(tmp_path, monkeypatch):
    monkeypatch.setattr("pulsar.concerts.BETWEEN", 0)
    day = time.strftime("%Y-%m-%d", time.localtime(time.time() + 9 * 86400))
    events, asked, news = [event("1", ["Artist"], day)], [], []

    def answer(req):
        asked.append(req.url)
        if "geocoding" in req.url.host:
            return httpx.Response(200, json={"results": [{"name": "Portland", "admin1": "Oregon", "country_code": "US", "latitude": 45.5, "longitude": -122.6},
                                                         {"name": "Portland", "admin1": "Maine", "country_code": "US", "latitude": 43.6, "longitude": -70.2}]})
        return httpx.Response(200, json={"_embedded": {"events": events}})

    async def go():
        db = Database(tmp_path / "p.db")
        db.add_history(song("a"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
            c = Concerts(db, tmp_path, lambda: http, on_new=news.append)
            assert await c.check() == [] and not asked  # nothing leaves before it's set up
            await c.setup("abcdefghijkl1234", "Portland, Maine", 50)
            assert c.set["place"] == "Portland, Maine, US" and c.set["point"].startswith("dr")
            await c.check()
            assert len(db.concerts()) == 1 and not news and db.unseen_concerts() == 0  # the first look isn't news
            events.append(event("2", ["Artist"], day))
            await c.check()
            assert [n["id"] for n in news[0]] == ["2"] and db.unseen_concerts() == 1
            assert "key" not in c.status()
    asyncio.run(go())


# ---- friends ----
class Relay:
    """ntfy, as far as Pulsar uses it."""

    def __init__(self):
        self.notes, self.down, self.n = [], False, 0

    def client(self):
        return httpx.AsyncClient(transport=httpx.MockTransport(self.answer))

    def answer(self, req):
        if self.down:
            return httpx.Response(429)
        assert req.method == "POST" and len(req.content) <= 4096
        self.n += 1
        self.notes.append((req.url.path[1:], req.content.decode()))
        return httpx.Response(200, json={})


class Net:
    """Two or more Pulsars and the relay between them. turn() sends and delivers until it's quiet."""

    def __init__(self, tmp_path, *names):
        self.relay, self.all, self.at = Relay(), [], {}
        for n in names:
            db = Database(tmp_path / n / "p.db") if (tmp_path / n).mkdir() is None else None
            f = fr.Friends(db, tmp_path / n, "https://relay.test", client=self.relay.client)
            f.heard = []
            f.tell = f.heard.append
            f.setup(n)
            self.all.append(f)

    def turn(self):
        async def go():
            async with self.relay.client() as http:
                for _ in range(6):
                    for f in self.all:
                        await f.send_waiting(http)
                    for f in self.all:
                        for where, text in self.relay.notes[self.at.get(id(f), 0):]:
                            if where in (topics := f._listening_to()):
                                f.receive(topics[where], text)
                        self.at[id(f)] = len(self.relay.notes)
        asyncio.run(go())

    def friends(self):
        a, b = self.all[:2]
        a.add(b.status()["code"])
        self.turn()
        b.accept(a.keys.public.hex())
        self.turn()
        return a, b, b.keys.public.hex(), a.keys.public.hex()


def state(f):
    return [(x["name"], x["state"]) for x in f.status()["friends"]]


def test_nothing_is_sent_until_friends_are_on(client):
    f = client.app.state.friends
    f.playing(song("a"))
    assert client.get("/api/friends").json() == {"on": False, "friends": [], "unread": 0}
    assert not f.path.exists() and f._feed_due is None


def test_asking_and_accepting(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b = net.all
    a.add(b.status()["code"])
    net.turn()
    assert state(a) == [("Bo", "asked")] and state(b) == [("Ann", "wants")] and b.unread() == 1
    b.accept(a.keys.public.hex())
    net.turn()
    assert state(a) == [("Bo", "friend")] and state(b) == [("Ann", "friend")]
    with a.db.conn() as c, b.db.conn() as d:
        assert not c.execute("SELECT * FROM outbox").fetchall() and not d.execute("SELECT * FROM outbox").fetchall()


def test_asking_each_other_makes_friends(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b = net.all
    a.add(b.status()["code"])
    b.add(a.status()["code"])
    net.turn()
    assert state(a) == [("Bo", "friend")] and state(b) == [("Ann", "friend")]


def test_saying_no_sticks(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b = net.all
    a.add(b.status()["code"])
    net.turn()
    b.remove(a.keys.public.hex())
    a.remove(b.keys.public.hex())
    a.add(b.status()["code"])
    net.turn()
    assert state(b) == [] and state(a) == [("Bo", "asked")]


def test_a_new_code_retires_the_old_one(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b = net.all
    old = b.status()["code"]
    b.new_code()
    a.add(old)
    net.turn()
    assert state(b) == [] and b.status()["code"] != old


def test_messages(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    a.write(bo, "hey 👋", song("s", "Sent Song"))
    assert a.messages(bo)[0]["state"] == "sending"
    net.turn()
    got = b.messages(ann)[0]
    assert (got["text"], got["track"]["id"], got["mine"], b.unread()) == ("hey 👋", song("s").id, False, 1)
    assert a.messages(bo)[0]["state"] == "delivered"
    b.read(ann)
    assert b.unread() == 0


def test_a_message_waits_out_a_busy_relay_and_never_doubles(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    net.relay.down = True
    a.write(bo, "still here")
    net.turn()
    assert a.messages(bo)[0]["state"] == "sending" and a.error
    net.relay.down, a._wait_until = False, 0
    net.turn()
    net.at[id(b)] = 0  # the relay repeats everything
    net.turn()
    assert [m["text"] for m in b.messages(ann)] == ["still here"]


def test_the_relay_and_strangers_cant_read_or_fake(tmp_path):
    net = Net(tmp_path, "Ann", "Bo", "Eve")
    a, b, bo, ann = net.friends()
    a.write(bo, "our secret")
    net.turn()
    assert not any(w in t for _, t in net.relay.notes for w in ("secret", "text"))
    raw = b"".join(__import__("base64").b64decode(t.partition(".")[2] or t) for _, t in net.relay.notes)
    assert b"secret" not in raw and b'"name"' not in raw
    eve = net.all[2]
    assert all(fr.unlock(eve.keys.to(k), t) is None and fr.unlock(eve.keys.by(k), t) is None for _, t in net.relay.notes for k in (a.keys.public, b.keys.public))
    before = len(b.messages(ann))
    b.receive(("notes", ann), fr.lock(eve.keys.to(b.keys.public), {"k": "msg", "id": "a" * 32, "at": 1, "text": "I'm Ann"}))
    for junk in ("", "x", "....", "A" * 400, "é"):
        b.receive(("notes", ann), junk)
        b.receive(("inbox", ""), junk)
        b.receive(("feed", ann), junk)
    assert len(b.messages(ann)) == before and state(b) == [("Ann", "friend")]


def test_bad_songs_from_a_friend_are_cleaned(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    n = {"k": "msg", "at": 1, "text": "", "n": "n"}
    b.receive(("notes", ann), fr.lock(a.keys.to(b.keys.public), {**n, "id": "a" * 32, "song": {"id": "local:../../x", "title": "File", "url": "http://10.0.0.1/", "cover": "http://evil.test/pixel.gif"}}))
    b.receive(("notes", ann), fr.lock(a.keys.to(b.keys.public), {**n, "id": "b" * 32, "at": 2, "song": {"id": song("q").id, "title": "Ok", "cover": "https://evil.test/ytimg.com/x.jpg"}}))
    first, second = b.messages(ann)
    assert first["track"] == {"title": "File", "artists": []}
    assert second["track"]["cover"] is None and "url" not in second["track"]


def hear(f, t):
    f.playing(t)
    f._feed_due = time.time() - 1


def test_friends_see_what_youre_playing(tmp_path):
    net = Net(tmp_path, "Ann", "Bo", "Cy")
    a, b, bo, ann = net.friends()
    a.week = lambda: {"start": 5.0, "minutes": 90, "top_tracks": [{**song("w").model_dump(), "plays": 4}], "top_artists": [{"name": "Artist", "plays": 4, "cover": None}]}
    hear(a, song("p", "On Now"))
    net.turn()
    f = b.status()["friends"][0]
    assert f["song"]["title"] == "On Now" and f["live"] and f["week"]["minutes"] == 90
    sent = net.relay.n
    a.playing(song("p2"))  # five minutes apart at most
    net.turn()
    assert net.relay.n == sent


def test_private_and_not_sharing_send_nothing(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    hear(a, song("p"))
    a.quiet()
    net.turn()
    assert b.status()["friends"][0]["song"] is None
    a.setup(share=False)
    hear(a, song("p"))
    net.turn()
    assert b.status()["friends"][0]["song"] is None


def test_unfriending_changes_the_lock(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    old = a.me["feed"]
    a.remove(bo)
    net.turn()
    assert state(b) == [] and a.me["feed"] != old
    with pytest.raises(fr.FriendError):
        a.write(bo, "hi")


def test_friends_and_messages_through_the_app(client):
    other = fr.Friends(client.app.state.db, client.app.state.settings.data_dir / "x")
    other.setup("Pat")
    assert client.put("/api/friends/me", json={"name": "Me"}).json()["code"].startswith("pulsar-friend:")
    assert client.post("/api/friends", json={"code": "nope"}).status_code == 400
    assert client.post("/api/friends", json={"code": client.get("/api/friends").json()["code"]}).status_code == 400
    r = client.post("/api/friends", json={"code": f"add me!\n{other.status()['code']}"})
    assert r.json()["state"] == "asked"
    assert client.post(f"/api/friends/{r.json()['id']}/messages", json={"text": "hi"}).status_code == 400
    assert client.delete("/api/friends/me").json()["on"] is False


def test_a_private_session_isnt_shared(client):
    f = client.app.state.friends
    f.setup("Me")
    client.post("/api/player/play", json={"tracks": [song("a").model_dump()], "start": 0})
    assert f._feed_due
    client.post("/api/player/private", json={"on": True})
    assert f._feed_due is None
    client.post("/api/player/play", json={"tracks": [song("b").model_dump()], "start": 0})
    assert f._feed_due is None


def test_the_log_never_holds_the_ticketmaster_key():
    import logging
    from pathlib import Path
    assert 'getLogger("httpx").setLevel(logging.WARNING)' in (Path(fr.__file__).parent / "diagnostics.py").read_text()
