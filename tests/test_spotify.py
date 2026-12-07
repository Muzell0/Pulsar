import asyncio
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from tests.test_library import EMBED

CID = "a" * 32


def trk(sid, name, artist="Artist", ms=200000):
    return {"type": "track", "id": sid, "name": name, "artists": [{"name": artist}], "album": {"name": "LP"}, "duration_ms": ms}


class FakeSpotify:
    """Just enough of accounts.spotify.com and api.spotify.com."""

    def __init__(self):
        self.likes = [{"added_at": "2026-12-01T10:00:00Z", "track": trk("s1" + "x" * 20, "x 1")},
                      {"added_at": "2026-11-01T10:00:00Z", "track": trk("s2" + "x" * 20, "Unfindable", "Nobody")}]
        self.playlists = {
            "mine": {"id": "mine", "name": "Gym", "snapshot_id": "v1", "owner": {"id": "angelo"}, "collaborative": False,
                     "items": [{"item": trk("s3" + "x" * 20, "x 3")}, {"item": trk("s4" + "x" * 20, "x 4")}]},
            "theirs": {"id": "37i9dQZF1DXcBWIGoYBM5M", "name": "Gym Hits", "snapshot_id": "z", "owner": {"id": "someone"}},
        }
        self.calls = []
        self.refreshes = 0
        self.fail_403 = False

    def __call__(self, req: httpx.Request):
        path = req.url.path
        self.calls.append(path)
        if req.url.host == "accounts.spotify.com":
            form = parse_qs(req.content.decode())
            if form["grant_type"] == ["refresh_token"]:
                self.refreshes += 1
            assert form["client_id"] == [CID]
            return httpx.Response(200, json={"access_token": "tok", "refresh_token": "ref", "expires_in": 3600})
        if req.url.host == "open.spotify.com":
            return httpx.Response(200, text=EMBED)
        assert req.headers["authorization"] == "Bearer tok"
        if self.fail_403:
            return httpx.Response(403, json={})
        if path == "/v1/me":
            return httpx.Response(200, json={"id": "angelo", "display_name": "Angelo"})
        if path == "/v1/me/tracks":
            return httpx.Response(200, json={"items": self.likes, "next": None})
        if path == "/v1/me/playlists":
            lists = [{k: v for k, v in p.items() if k != "items"} for p in self.playlists.values()]
            return httpx.Response(200, json={"items": lists, "next": None})
        pid = path.split("/")[3]
        return httpx.Response(200, json={"items": self.playlists[pid]["items"], "next": None})


@pytest.fixture
def spotify(client):
    fake = FakeSpotify()
    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    assert client.put("/api/spotify/client", json={"client_id": CID}).status_code == 200
    return fake


def login(client, monkeypatch):
    monkeypatch.setattr("webbrowser.open", lambda url: None)
    url = client.post("/api/spotify/connect").json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["redirect_uri"] == ["http://127.0.0.1:8765/api/spotify/callback"]
    assert q["code_challenge_method"] == ["S256"] and "client_secret" not in q
    page = client.get(f"/api/spotify/callback?code=abc&state={q['state'][0]}")
    assert "Connected as Angelo" in page.text
    wait(client)


def wait(client):
    for _ in range(200):
        s = client.get("/api/spotify").json()
        if not s["running"]:
            return s
        asyncio.run(asyncio.sleep(0.02))
    raise AssertionError("sync never finished")


def titles(client, pid):
    return [t["title"] for t in client.get(f"/api/playlists/{pid}").json()["tracks"]]


def mirror_ids(client):
    return {p["name"]: p["id"] for p in client.get("/api/playlists").json()["playlists"] if p["origin"] == "spotify-sync"}


def test_client_id_validation(client):
    assert client.put("/api/spotify/client", json={"client_id": "nope"}).status_code == 400
    assert client.post("/api/spotify/connect").status_code == 400  # no client id yet


def test_full_sync_lifecycle(client, spotify, monkeypatch, fake_yt):
    login(client, monkeypatch)
    s = client.get("/api/spotify").json()
    assert s["connected"] and s["user"] == "Angelo" and s["error"] is None
    assert s["liked"] == 1 and s["playlists"] == 2
    assert s["unmatched"] == ["Unfindable by Nobody"] and s["total"] == 6
    assert [t["title"] for t in client.get("/api/likes").json()["tracks"]] == ["x 1"]
    ids = mirror_ids(client)
    assert set(ids) == {"Gym", "Gym Hits"}
    assert titles(client, ids["Gym"]) == ["x 3", "x 4"]            # your playlist, through the API
    assert titles(client, ids["Gym Hits"]) == ["x 0"]                # someone else's, from its public page

    # synced playlists can't be edited here
    assert client.post(f"/api/playlists/{ids['Gym']}/remove", json={"index": 0}).status_code == 409
    assert client.patch(f"/api/playlists/{ids['Gym']}", json={"name": "x"}).status_code == 409

    # nothing changed on Spotify: playlist contents aren't fetched again, matches are reused
    spotify.calls.clear()
    searches = fake_yt.searches
    client.post("/api/spotify/sync"); wait(client)
    assert not any("/items" in c for c in spotify.calls)
    assert fake_yt.searches == searches  # every song was matched last time and remembered

    # changes on Spotify flow over: add a song, rename, unlike, new like, remove a playlist
    gym = spotify.playlists["mine"]
    gym["items"].append({"item": trk("s5" + "x" * 20, "x 5")})
    gym["name"], gym["snapshot_id"] = "Gym 2026", "v2"
    spotify.likes = [{"added_at": "2026-12-05T10:00:00Z", "track": trk("s6" + "x" * 20, "x 6")}]
    del spotify.playlists["theirs"]
    client.post("/api/spotify/sync"); wait(client)
    ids = mirror_ids(client)
    assert set(ids) == {"Gym 2026"} and titles(client, ids["Gym 2026"]) == ["x 3", "x 4", "x 5"]
    assert [t["title"] for t in client.get("/api/likes").json()["tracks"]] == ["x 6"]


def test_pulsar_likes_are_left_alone(client, spotify, monkeypatch):
    mine = {"id": "yt:mmmmmmmmmmm", "source": "youtube", "title": "My own like", "artists": ["Me"]}
    client.put("/api/likes", json=mine)
    login(client, monkeypatch)
    spotify.likes = []  # unliked everything on Spotify
    client.post("/api/spotify/sync"); wait(client)
    assert [t["title"] for t in client.get("/api/likes").json()["tracks"]] == ["My own like"]


def test_empty_answer_never_wipes_the_library(client, spotify, monkeypatch):
    spotify.playlists.update({f"p{i}": {"id": f"p{i}", "name": f"P{i}", "snapshot_id": "1", "owner": {"id": "angelo"},
                                        "items": [{"item": trk(f"t{i}" + "x" * 20, f"x {i}")}]} for i in range(4)})
    login(client, monkeypatch)
    assert len(mirror_ids(client)) == 6
    spotify.playlists = {}
    client.post("/api/spotify/sync"); wait(client)
    assert len(mirror_ids(client)) == 6


def test_errors_and_disconnect(client, spotify, monkeypatch):
    login(client, monkeypatch)
    spotify.fail_403 = True
    client.post("/api/spotify/sync")
    assert "Premium" in wait(client)["error"]
    spotify.fail_403 = False

    # expired token refreshes by itself
    sp = client.app.state.spotify
    sp._token["expires_at"] = 0
    client.post("/api/spotify/sync"); wait(client)
    assert spotify.refreshes == 1

    # stale login link
    assert "expired" in client.get("/api/spotify/callback?code=x&state=old").text

    ids = mirror_ids(client)
    client.post("/api/spotify/disconnect")
    assert client.get("/api/spotify").json()["connected"] is False
    pid = next(iter(ids.values()))
    assert client.get(f"/api/playlists/{pid}").json()["origin"] == "spotify"  # kept, now editable
    assert client.post(f"/api/playlists/{pid}/remove", json={"index": 0}).status_code == 200
    assert not sp.token_path.exists()


def test_token_file_not_in_settings(client, spotify, monkeypatch, settings):
    login(client, monkeypatch)
    assert '"tok"' not in settings.path.read_text() and 'ref' not in settings.path.read_text()
    assert json.loads(client.app.state.spotify.token_path.read_text())["refresh_token"] == "ref"
