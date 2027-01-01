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
            "mine": {"id": "mine", "name": "Gym", "snapshot_id": "v1", "owner": {"id": "sam"}, "collaborative": False,
                     "items": [{"item": trk("s3" + "x" * 20, "x 3")}, {"item": trk("s4" + "x" * 20, "x 4")}]},
            "theirs": {"id": "37i9dQZF1DXcBWIGoYBM5M", "name": "Gym Hits", "snapshot_id": "z", "owner": {"id": "someone"}},
        }
        self.calls = []
        self.refreshes = 0
        self.fail_403 = False
        # the Spotify app, for "Play through Spotify"
        self.devices = [{"id": "dev1", "name": "MY-PC", "type": "Computer", "is_active": False, "is_restricted": False}]
        self.now = None   # what GET /me/player answers
        self.commands = []

    def __call__(self, req: httpx.Request):
        path = req.url.path
        self.calls.append(path)
        if req.url.host == "accounts.spotify.com":
            form = parse_qs(req.content.decode())
            if form["grant_type"] == ["refresh_token"]:
                self.refreshes += 1
            assert form["client_id"] == [CID]
            return httpx.Response(200, json={"access_token": "tok", "refresh_token": "ref", "expires_in": 3600,
                                             "scope": "playlist-read-private user-modify-playback-state"})
        if req.url.host == "open.spotify.com":
            return httpx.Response(200, text=EMBED)
        assert req.headers["authorization"] == "Bearer tok"
        if self.fail_403:
            return httpx.Response(403, json={})
        if path.startswith("/v1/me/player"):
            body = json.loads(req.content) if req.content else None
            self.commands.append((req.method, path, dict(req.url.params), body))
            if path == "/v1/me/player/devices":
                return httpx.Response(200, json={"devices": self.devices})
            if path == "/v1/me/player" and req.method == "GET":
                return httpx.Response(200, json=self.now) if self.now else httpx.Response(204)
            if req.method == "PUT" and path == "/v1/me/player/play" and body:
                tid = body["uris"][0].split(":")[-1]
                self.now = {"is_playing": True, "progress_ms": body.get("position_ms", 0), "item": {"id": tid, "duration_ms": 200000}}
            elif req.method == "PUT" and path == "/v1/me/player/pause" and self.now:
                self.now["is_playing"] = False
            return httpx.Response(204)
        if path == "/v1/me":
            return httpx.Response(200, json={"id": "sam", "display_name": "Sam"})
        if path == "/v1/me/tracks":
            return httpx.Response(200, json={"items": self.likes, "next": None})
        if path == "/v1/me/playlists":
            lists = [{k: v for k, v in p.items() if k != "items"} for p in self.playlists.values()]
            return httpx.Response(200, json={"items": lists, "next": None})
        pid = path.split("/")[3]
        return httpx.Response(200, json={"items": self.playlists[pid]["items"], "next": None})


@pytest.fixture
def spotify(client, monkeypatch):
    monkeypatch.setattr("pulsar.spotify.read_folders", lambda me: None)  # no Spotify app in tests
    monkeypatch.setattr("pulsar.spotify.MIN_GAP", 0)
    monkeypatch.setattr("pulsar.spotify.LIKES_FULL_EVERY", 0)  # every test sync is a full pass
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
    assert "Connected as Sam" in page.text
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
    assert s["connected"] and s["user"] == "Sam" and s["error"] is None
    assert s["liked"] == 1 and s["playlists"] == 2
    assert s["unmatched"] == ["Unfindable by Nobody"] and s["total"] == 4
    assert s["saved_playlists"] == 1
    assert [t["title"] for t in client.get("/api/likes").json()["tracks"]] == ["x 1"]
    ids = mirror_ids(client)
    assert set(ids) == {"Gym", "Gym Hits"}
    assert titles(client, ids["Gym"]) == ["x 3", "x 4"]            # your playlist, through the API
    gym = client.get(f"/api/playlists/{ids['Gym']}").json()
    assert gym["owner"] is None and gym["tracks"][0]["added_at"] is not None
    # someone else's: waits in Saved playlists, songs load from its public page when opened
    hits = client.get(f"/api/playlists/{ids['Gym Hits']}").json()
    assert hits["owner"] == "someone" and hits["tracks"] == [] and hits["spotify_loaded"] is False
    assert client.post(f"/api/spotify/load/{ids['Gym Hits']}").status_code == 200
    for _ in range(100):
        hits = client.get(f"/api/playlists/{ids['Gym Hits']}").json()
        if not hits["spotify_loading"]:
            break
        asyncio.run(asyncio.sleep(0.02))
    assert [t["title"] for t in hits["tracks"]] == ["x 0"] and hits["spotify_loaded"] is True
    assert client.get("/api/spotify").json()["total"] == 4  # an on-demand load isn't part of the sync numbers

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
    spotify.playlists.update({f"p{i}": {"id": f"p{i}", "name": f"P{i}", "snapshot_id": "1", "owner": {"id": "sam"},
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
    pid = ids["Gym"]
    assert client.get(f"/api/playlists/{pid}").json()["origin"] == "spotify"  # kept, now editable
    assert client.post(f"/api/playlists/{pid}/remove", json={"index": 0}).status_code == 200
    assert not sp.token_path.exists()


def test_token_file_not_in_settings(client, spotify, monkeypatch, settings):
    login(client, monkeypatch)
    assert '"tok"' not in settings.path.read_text() and 'ref' not in settings.path.read_text()
    assert json.loads(client.app.state.spotify.token_path.read_text())["refresh_token"] == "ref"


def test_youtube_hiccup_during_sync_fills_in_next_time(client, spotify, monkeypatch, fake_yt):
    real_sleep = asyncio.sleep
    monkeypatch.setattr("pulsar.importers.asyncio.sleep", lambda s: real_sleep(0))
    real = fake_yt.search
    down = {"on": True}

    async def flaky(query, kind="songs", limit=20):
        if down["on"] and query.startswith("x 4"):
            raise RuntimeError("429")
        return await real(query, kind, limit)

    fake_yt.search = flaky
    login(client, monkeypatch)
    s = client.get("/api/spotify").json()
    assert s["search_errors"] == 1 and "x 4 by Artist" not in s["unmatched"]  # a hiccup isn't "not found"
    pid = mirror_ids(client)["Gym"]
    p = client.get(f"/api/playlists/{pid}").json()
    assert [t["title"] for t in p["tracks"]] == ["x 3"] and (p["spotify_found"], p["spotify_total"]) == (1, 2)

    down["on"] = False  # YouTube is fine again; Spotify didn't change the playlist
    client.post("/api/spotify/sync"); wait(client)
    p = client.get(f"/api/playlists/{pid}").json()
    assert [t["title"] for t in p["tracks"]] == ["x 3", "x 4"] and p["spotify_found"] == 2


def test_retry_missing_songs(client, spotify, monkeypatch):
    login(client, monkeypatch)
    assert client.get("/api/spotify").json()["unmatched_count"] == 1
    r = client.post("/api/spotify/retry").json()
    assert r["forgotten"] >= 1
    assert wait(client)["unmatched_count"] == 1  # still genuinely not on YouTube Music


def test_upgrade_repairs_old_empty_matches(tmp_path):
    import sqlite3
    from pulsar.db import Database
    path = tmp_path / "old.db"
    db = Database(path)
    with db.conn() as c:  # pretend to be a 0.5.0 database with bad cached misses
        c.execute("INSERT INTO spotify_matches VALUES ('k', NULL, 1)")
        c.execute("INSERT INTO spotify_playlists (spotify_id, playlist_id, snapshot_id, name, synced_at) VALUES ('s', 'p', 'v9', 'Gym', 1)")
        c.execute("PRAGMA user_version = 1")
    Database(path)  # opening runs the upgrade
    c = sqlite3.connect(path)
    assert c.execute("SELECT COUNT(*) FROM spotify_matches").fetchone()[0] == 0
    assert c.execute("SELECT snapshot_id FROM spotify_playlists").fetchone()[0] is None


def test_covers_owners_dates_and_folders(client, spotify, monkeypatch):
    spotify.playlists["mine"]["images"] = [{"url": "https://i/640", "width": 640}, {"url": "https://i/300", "width": 300}]
    spotify.playlists["mine"]["description"] = "Lift &amp; <a href='x'>run</a>"
    spotify.playlists["mine"]["items"][0].update(added_at="2021-12-19T10:00:00Z", added_by={"id": "pagz"})
    tree = [{"type": "folder", "key": "abc", "name": "Workout", "children": [{"type": "playlist", "id": "mine"}]}]
    monkeypatch.setattr("pulsar.spotify.read_folders", lambda me: tree)
    login(client, monkeypatch)
    s = client.get("/api/library/summary").json()
    gym = next(p for p in s["playlists"] if p["name"] == "Gym")
    hits = next(p for p in s["playlists"] if p["name"] == "Gym Hits")
    assert gym["image"] == "https://i/300" and gym["description"] == "Lift & run" and not gym["saved"]
    assert hits["saved"] and hits["owner"] == "someone"
    assert [f["name"] for f in s["folders"]] == ["Workout"] and gym["folder_id"] == s["folders"][0]["id"]
    assert client.get("/api/spotify").json()["folders"] == 1
    t = client.get(f"/api/playlists/{gym['id']}").json()["tracks"][0]
    assert t["added_by"] == "pagz" and t["added_at"] == 1639908000.0
    # Spotify folders are changed in Spotify, not here
    assert client.patch(f"/api/folders/{gym['folder_id']}", json={"name": "x"}).status_code == 409


def _wait_for(cond, tries=150):
    import time as _t
    for _ in range(tries):
        if cond():
            return True
        _t.sleep(0.02)
    return False


def test_play_through_spotify(client, spotify, monkeypatch):
    login(client, monkeypatch)
    assert client.get("/api/spotify").json()["playback"]["can_control"] is True
    assert client.put("/api/spotify/playback", json={"enabled": True}).json()["active"] is True
    player = client.app.state.player
    player.connect("pc", "PC")
    gym = client.get(f"/api/playlists/{mirror_ids(client)['Gym']}").json()["tracks"]
    local_song = {"id": "yt:zzzzzzzzzzz", "source": "youtube", "title": "Not from Spotify"}
    client.post("/api/player/play", json={"tracks": gym + [local_song]}, headers={"X-Pulsar-Client": "pc"})
    assert player.snapshot()["external"] == "spotify"
    plays = lambda: [c for c in spotify.commands if c[0] == "PUT" and c[1] == "/v1/me/player/play" and c[3]]
    assert _wait_for(lambda: len(plays()) == 1)
    assert plays()[0][2]["device_id"] == "dev1" and plays()[0][3]["uris"] == ["spotify:track:s3" + "x" * 20]

    # pausing in Pulsar pauses the Spotify app
    client.post("/api/player/pause")
    assert _wait_for(lambda: any(c[1] == "/v1/me/player/pause" for c in spotify.commands))

    # the song ends in Spotify: Pulsar moves on and tells Spotify to play the next one
    client.post("/api/player/resume", headers={"X-Pulsar-Client": "pc"})
    spotify.now.update(is_playing=True, progress_ms=199000)
    assert _wait_for(lambda: abs(player.position - 199) < 0.5, tries=300)
    spotify.now.update(is_playing=False, progress_ms=0)
    assert _wait_for(lambda: player.index == 1, tries=300)
    assert _wait_for(lambda: len(plays()) == 2) and plays()[1][3]["uris"] == ["spotify:track:s4" + "x" * 20]

    # a song that isn't from Spotify plays in Pulsar as usual, and the Spotify app gets paused
    client.post("/api/player/next")
    assert player.snapshot()["external"] is None


def test_spotify_app_closed_falls_back_to_pulsar(client, spotify, monkeypatch):
    login(client, monkeypatch)
    client.put("/api/spotify/playback", json={"enabled": True})
    spotify.devices = []
    player = client.app.state.player
    player.connect("pc", "PC")
    gym = client.get(f"/api/playlists/{mirror_ids(client)['Gym']}").json()["tracks"]
    client.post("/api/player/play", json={"tracks": gym}, headers={"X-Pulsar-Client": "pc"})
    assert _wait_for(lambda: player.snapshot()["external"] is None)
    assert "Spotify app isn't open" in client.get("/api/spotify").json()["playback"]["note"]


def test_long_rate_limit_waits_instead_of_hammering(client, spotify, monkeypatch):
    login(client, monkeypatch)
    real = spotify.__call__
    def limited(req):
        if req.url.host == "api.spotify.com" and req.url.path == "/v1/me/tracks":
            return httpx.Response(429, headers={"Retry-After": "3600"})
        return real(req)
    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(limited))
    tree = [{"type": "folder", "key": "abc", "name": "Workout", "children": [{"type": "playlist", "id": "mine"}]}]
    monkeypatch.setattr("pulsar.spotify.read_folders", lambda me: tree)
    client.post("/api/spotify/sync")
    s = wait(client)
    assert "picks up again after" in s["error"]
    assert s["folders"] == 1  # folders still came over from the Spotify app
    before = len(spotify.calls)
    client.post("/api/spotify/sync"); wait(client)
    assert len(spotify.calls) == before  # didn't knock again while Spotify said wait


def test_quick_likes_pass_adds_new_likes(client, spotify, monkeypatch):
    login(client, monkeypatch)
    monkeypatch.setattr("pulsar.spotify.LIKES_FULL_EVERY", 10**9)
    spotify.likes.insert(0, {"track": trk("s9" + "x" * 20, "x 9"), "added_at": "2026-12-02T10:00:00Z"})
    before = len(spotify.calls)
    client.post("/api/spotify/sync"); wait(client)
    likes = client.get("/api/likes").json()["tracks"]
    assert likes[0]["title"] == "x 9" and likes[0]["added_at"] == 1796205600.0
    assert sum(1 for c in spotify.calls[before:] if "/me/tracks" in c) == 1  # one page, not the whole list


def test_remixes_are_not_matches():
    from pulsar.importers import Wanted, acceptable
    from pulsar.models import Track
    w = Wanted("Blinding Lights", ["The Weeknd"], duration=200)
    mk = lambda t: Track(id="yt:aaaaaaaaaaa", source="youtube", title=t, artists=["The Weeknd"], duration=200)
    assert acceptable(w, mk("Blinding Lights")) and acceptable(w, mk("Blinding Lights - Remastered 2020"))
    assert not any(acceptable(w, mk(t)) for t in ["Blinding Lights (Sped Up)", "Blinding Lights - Live", "Blinding Lights (Remix)"])
    assert acceptable(Wanted("Blinding Lights - Remix", ["The Weeknd"], duration=200), mk("Blinding Lights (Remix)"))


def test_upgrade_forgets_remix_matches(tmp_path):
    import json as _j
    import sqlite3
    from pulsar.db import Database
    path = tmp_path / "old.db"
    db = Database(path)
    remix = {"id": "yt:rrrrrrrrrrr", "source": "youtube", "title": "Song (Sped Up)", "artists": ["A"]}
    good = {"id": "yt:ggggggggggg", "source": "youtube", "title": "Other Song", "artists": ["A"]}
    pid = db.create_playlist("Gym", origin="spotify-sync")
    with db.conn() as c:
        c.execute("INSERT INTO spotify_matches VALUES ('k1', ?, 1)", (_j.dumps(remix),))
        c.execute("INSERT INTO spotify_matches VALUES ('k2', ?, 1)", (_j.dumps(good),))
        c.execute("INSERT INTO playlist_items (playlist_id, pos, track_id, track, added_at) VALUES (?, 0, ?, ?, 1)",
                  (pid, remix["id"], _j.dumps(remix)))
        c.execute("INSERT INTO spotify_playlists (spotify_id, playlist_id, snapshot_id, name, synced_at) VALUES ('s', ?, 'v9', 'Gym', 1)", (pid,))
        c.execute("PRAGMA user_version = 3")
    Database(path)
    c = sqlite3.connect(path)
    assert [r[0] for r in c.execute("SELECT spotify_key FROM spotify_matches")] == ["k2"]
    assert c.execute("SELECT snapshot_id FROM spotify_playlists").fetchone()[0] is None


def test_spotify_plays_what_nothing_else_can(client, spotify, monkeypatch):
    from pulsar.sources.youtube import SourceError
    from tests.conftest import yt_track
    login(client, monkeypatch)
    client.put("/api/spotify/playback", json={"enabled": True})
    app = client.app.state
    app.player.connect("pc", "PC")
    t = yt_track("lost", "Lost Song", "Artist", 200)
    client.post("/api/player/play", json={"tracks": [t.model_dump()]}, headers={"X-Pulsar-Client": "pc"})

    async def no(*a, **k):
        raise SourceError("Video unavailable")

    async def nobody(*a, **k):
        return None
    app.youtube.resolve, app.tidy.stand_in = no, nobody
    found, real = [trk("z9" + "x" * 20, "Another One")], app.spotify.get

    async def get(path, params=None):
        return {"tracks": {"items": found}} if path == "/search" else await real(path, params)
    monkeypatch.setattr(app.spotify, "get", get)
    told = []
    app.tidy.changed = told.append
    assert client.get(f"/api/stream/{t.id}").status_code == 502 and app.player.external() is None and not told  # another song is no help
    found.append(trk("s9" + "x" * 20, "Lost Song"))
    assert client.get(f"/api/stream/{t.id}").status_code == 502
    assert app.player.external() == "spotify" and told[0]["where"] == "Spotify"
    assert _wait_for(lambda: any(c[3] and c[3].get("uris") == ["spotify:track:s9" + "x" * 20] for c in spotify.commands))
