"""Following artists and hearing about their new releases (What's new, the bell)."""
import asyncio
import time

import pytest

from pulsar.releases import Releases
from tests.test_shelf_arrows import needs_node, run_js

THIS_YEAR = time.strftime("%Y")
ARTIST = "UCnovaray1234"


def album(bid, title, year=THIS_YEAR):
    return {"type": "album", "id": bid, "title": title, "subtitle": year, "cover": None, "year": year}


@pytest.fixture
def catalog(fake_yt, monkeypatch):
    """What YouTube Music lists for the artist; tests add releases to it."""
    lists = {"albums": [album("MPREb_old", "Old Album", "2019")], "singles": [album("MPREb_s1", "Earlier Single")]}

    async def artist(cid):
        return {"id": cid, "name": "Nova Ray", "description": "", "cover": "https://lh3.googleusercontent.com/nova",
                "songs": [], "albums": list(lists["albums"]), "singles": list(lists["singles"]), "related": []}
    monkeypatch.setattr(fake_yt, "artist", artist)
    return lists


def wait_for(fn, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if v := fn():
            return v
        time.sleep(0.05)
    raise AssertionError("timed out")


def test_follow_and_unfollow(client, catalog):
    assert client.get(f"/api/artist/{ARTIST}").json()["following"] is False
    r = client.put(f"/api/artists/{ARTIST}/follow", json={"name": "Nova Ray", "cover": None})
    assert r.json() == {"following": True}
    assert client.get(f"/api/artist/{ARTIST}").json()["following"] is True
    assert [a["title"] for a in client.get("/api/artists/followed").json()["artists"]] == ["Nova Ray"]
    lib = client.get("/api/library/summary").json()
    assert [a["artist_id"] for a in lib["artists"]] == [ARTIST]
    # pinning works for artists like any other Your Library item
    assert client.put("/api/library/pin", json={"item": f"artist:{ARTIST}", "pinned": True}).status_code == 200
    # the first look notes what's already out, without calling it new
    wait_for(lambda: client.app.state.db.known_releases(ARTIST))
    rel = client.get("/api/releases").json()
    assert rel["unseen"] == 0
    assert [r["title"] for r in rel["releases"]] == ["Earlier Single"], "this year's, not the 2019 album"
    assert rel["releases"][0]["new"] is False
    assert client.delete(f"/api/artists/{ARTIST}/follow").json() == {"following": False}
    assert client.get("/api/artists/followed").json()["artists"] == []
    assert client.get("/api/releases").json()["releases"] == []


def test_bad_artist_ids_are_refused(client):
    assert client.put("/api/artists/a b/follow", json={"name": "x"}).status_code in (400, 404)
    assert client.put("/api/artists/ok123456/follow", json={"name": ""}).status_code == 422


def test_new_release_is_found_and_announced(client, catalog):
    client.put(f"/api/artists/{ARTIST}/follow", json={"name": "Nova Ray"})
    wait_for(lambda: client.app.state.db.known_releases(ARTIST))
    heard = []
    client.app.state.releases.on_new = heard.extend
    catalog["singles"].insert(0, album("MPREb_new", "Brand New Single"))
    catalog["albums"].append(album("MPREb_ancient", "Ancient Deep Cut", "2012"))  # old, just listed now
    r = client.post("/api/releases/check").json()
    assert [x["title"] for x in r["found"]] == ["Brand New Single"] and r["unseen"] == 1
    assert [x["title"] for x in heard] == ["Brand New Single"]
    rel = client.get("/api/releases").json()
    assert rel["releases"][0]["title"] == "Brand New Single" and rel["releases"][0]["new"] is True
    assert rel["releases"][0]["subtitle"] == "Single · Nova Ray"
    home = client.get("/api/home").json()
    assert [x["title"] for x in home["releases"]] == ["Brand New Single"] and home["unseen"] == 1
    # checking again finds nothing new
    assert client.post("/api/releases/check").json()["found"] == []
    # opening What's new clears the dot
    client.post("/api/releases/seen")
    assert client.get("/api/releases").json()["unseen"] == 0


def test_one_broken_artist_does_not_stop_the_rest(settings, fake_yt):
    from pulsar.db import Database
    db = Database(settings.db_path)
    db.follow_artist("UCbroken12345", "Broken", None)
    db.follow_artist("UCfine1234567", "Fine", None)

    async def artist(cid):
        if cid == "UCbroken12345":
            raise RuntimeError("YouTube said no")
        return {"name": "Fine", "cover": None, "albums": [album("MPREb_f", "Fine LP")], "singles": []}
    fake_yt.artist = artist
    rel = Releases(db, fake_yt)
    asyncio.run(rel.check_all())
    assert db.known_releases("UCfine1234567") == {"MPREb_f"}
    assert {a["name"]: a["checked_at"] is not None for a in db.followed_artists()} == {"Broken": False, "Fine": True}
    assert rel.last_check is not None and not rel.checking


def test_pages_have_the_pieces(client):
    views = client.get("/js/views.js").text
    assert "async new(main" in views and 'data-act="follow"' in views and "New from artists you follow" in views
    html = client.get("/").text
    assert 'id="i-bell"' in html and 'href="#/new"' in html
    libjs = client.get("/js/library.js").text
    assert '["artists", "Artists", []]' in libjs and 'kind: "artist"' in libjs


@needs_node
def test_followed_artists_show_in_your_library(tmp_path):
    out = run_js(tmp_path, """
      const m = new Map();
      globalThis.localStorage = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) };
      globalThis.sessionStorage = globalThis.localStorage;
      globalThis.location = new URL("http://pulsar.test/");
      globalThis.history = { replaceState() {} };
      globalThis.document = { querySelector: () => null, addEventListener() {}, documentElement: { style: { setProperty() {}, removeProperty() {} }, dataset: {} } };
      globalThis.window = { addEventListener() {}, dispatchEvent() {} };
      globalThis.matchMedia = () => ({ matches: false, addEventListener() {} });
      globalThis.getComputedStyle = () => ({ getPropertyValue: () => "" });
      const store = await import("@WEB@/store.js");
      const lib = await import("@WEB@/library.js");
      store.summary.artists = [{ artist_id: "UCnova", name: "Nova Ray", cover: null, followed_at: 5 }];
      const items = lib.allItems();
      const a = items.find((x) => x.kind === "artist");
      const menu = lib.itemMenu(a).map((x) => x.text).filter(Boolean);
      console.log(JSON.stringify({ key: a.key, href: a.href, sub: a.sub, following: lib.isFollowing("UCnova"), other: lib.isFollowing("UCx"), menu }));
    """)
    import json
    r = json.loads(out)
    assert r["key"] == "artist:UCnova" and r["href"] == "#/artist/UCnova" and r["sub"] == "Artist"
    assert r["following"] is True and r["other"] is False
    assert "Unfollow" in r["menu"] and "Go to artist" in r["menu"]
