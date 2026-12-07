import asyncio
import io
import json
import zipfile

import httpx
import pytest

from pulsar.importers import (Wanted, parse_export, parse_spotify_embed, parse_spotify_url, score)
from pulsar.models import Track
from pulsar.sources.soundcloud import to_track as sc_track
from pulsar.sources.youtube import card
from tests.conftest import yt_track


def strip(t):
    return {k: v for k, v in t.items() if k not in ("liked", "downloaded")}


# ---- playlists -----------------------------------------------------------------------
def test_playlist_lifecycle(client):
    pid = client.post("/api/playlists", json={"name": "  Late night  "}).json()["id"]
    tracks = [yt_track(f"t{i}", f"Song {i}").model_dump() for i in range(3)]
    assert client.post(f"/api/playlists/{pid}/tracks", json={"tracks": tracks}).json() == {"added": 3}
    p = client.get(f"/api/playlists/{pid}").json()
    assert p["name"] == "Late night" and [t["title"] for t in p["tracks"]] == ["Song 0", "Song 1", "Song 2"]
    client.post(f"/api/playlists/{pid}/move", json={"src": 2, "dst": 0})
    client.post(f"/api/playlists/{pid}/remove", json={"index": 1})
    assert [t["title"] for t in client.get(f"/api/playlists/{pid}").json()["tracks"]] == ["Song 2", "Song 1"]
    client.patch(f"/api/playlists/{pid}", json={"name": "Drive"})
    listing = client.get("/api/playlists").json()["playlists"]
    assert listing[0]["name"] == "Drive" and listing[0]["count"] == 2
    assert client.post(f"/api/playlists/{pid}/remove", json={"index": 9}).status_code == 400
    assert client.delete(f"/api/playlists/{pid}").status_code == 200
    assert client.get(f"/api/playlists/{pid}").status_code == 404
    assert client.post("/api/playlists/nope/tracks", json={"tracks": tracks}).status_code == 404


# ---- downloads -----------------------------------------------------------------------------
def test_download_and_play_offline(client, fake_downloader):
    t = yt_track("dl", "Keep me").model_dump()
    assert client.post("/api/downloads", json={"tracks": [t]}).json() == {"queued": 1}
    for _ in range(50):
        if client.get("/api/downloads").json()["tracks"]:
            break
        asyncio.run(asyncio.sleep(0.02))
    saved = client.get("/api/downloads").json()["tracks"]
    assert [x["title"] for x in saved] == ["Keep me"] and saved[0]["downloaded"]
    r = client.get(f"/api/stream/{t['id']}", headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and r.headers["content-type"] == "audio/mpeg"  # from disk, not YouTube
    assert client.get("/api/search?q=x").json()["tracks"][0]["downloaded"] is False
    client.delete(f"/api/downloads/{t['id']}")
    assert client.get("/api/downloads").json()["tracks"] == []


def test_soundcloud_plays_through_cache(client, fake_downloader):
    tracks = [strip(t) for t in client.get("/api/search?q=deep&kind=soundcloud").json()["tracks"]]
    assert tracks[0]["source"] == "soundcloud"
    client.post("/api/player/play", json={"tracks": tracks})
    r = client.get(f"/api/stream/{tracks[0]['id']}")
    assert r.status_code == 200 and len(r.content) > 1000
    assert fake_downloader.count(tracks[0]["id"]) == 1
    client.get(f"/api/stream/{tracks[0]['id']}")  # second play: cached, no refetch
    assert fake_downloader.count(tracks[0]["id"]) == 1
    assert client.get("/api/downloads").json()["tracks"] == []  # cache isn't "Downloads"


# ---- browse ---------------------------------------------------------------------------------
def test_home_and_pages(client):
    client.post("/api/playlists", json={"name": "Mine"})
    h = client.get("/api/home").json()
    assert h["sections"][0]["title"] == "Quick picks" and h["playlists"][0]["name"] == "Mine"
    assert client.get("/api/artist/UCx").json()["songs"][0]["liked"] is False
    assert client.get("/api/album/MPREx").json()["tracks"][0]["title"] == "Track 1"
    assert len(client.get("/api/ytplaylist/PLx").json()["tracks"]) == 4


# ---- paste a link ----------------------------------------------------------------------------
def test_import_links(client):
    r = client.post("/api/import/link", json={"url": "https://youtu.be/dQw4w9WgXcQ"}).json()
    assert r["kind"] == "tracks" and r["tracks"][0]["title"] == "Pasted video"
    r = client.post("/api/import/link", json={"url": "https://music.youtube.com/playlist?list=PLabc"}).json()
    assert r["kind"] == "playlist" and r["count"] == 4
    assert client.get(f"/api/playlists/{r['id']}").json()["origin"] == "youtube"
    r = client.post("/api/import/link", json={"url": "https://soundcloud.com/dj/sets/late"}).json()
    assert r["kind"] == "playlist" and client.get(f"/api/playlists/{r['id']}").json()["name"] == "Late night set"
    r = client.post("/api/import/link", json={"url": "https://soundcloud.com/dj/one-song"}).json()
    assert r["kind"] == "tracks" and len(r["tracks"]) == 1
    assert client.post("/api/import/link", json={"url": "https://example.com/x"}).status_code == 400


EMBED = """<html><script id="__NEXT_DATA__" type="application/json">%s</script></html>""" % json.dumps({
    "props": {"pageProps": {"state": {"data": {"entity": {
        "type": "playlist", "name": "Gym Hits",
        "trackList": [
            {"uri": "spotify:track:1", "title": "x 0", "subtitle": "Artist", "duration": 200000},
            {"uri": "spotify:track:2", "title": "Unfindable", "subtitle": "Nobody", "duration": 100000},
        ]}}}}}})


def test_spotify_link_import_runs_matching_job(client):
    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, text=EMBED)))
    r = client.post("/api/import/link", json={"url": "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=1"}).json()
    assert r["kind"] == "job"
    job = r["job"]
    for _ in range(100):
        job = client.get(f"/api/import/jobs/{job['id']}").json()
        if job["status"] != "running":
            break
        asyncio.run(asyncio.sleep(0.02))
    assert job["status"] == "done" and job["total"] == 2 and job["matched"] == 1
    assert job["missed"] == ["Unfindable by Nobody"]
    p = client.get(f"/api/playlists/{job['playlist_ids'][0]}").json()
    assert p["name"] == "Gym Hits" and p["origin"] == "spotify" and [t["title"] for t in p["tracks"]] == ["x 0"]


def test_spotify_export_upload(client):
    lib = json.dumps({"tracks": [{"artist": "Artist", "album": "A", "track": "x 1", "uri": "spotify:track:1"}]})
    pls = json.dumps({"playlists": [{"name": "Road trip", "items": [
        {"track": {"trackName": "x 2", "artistName": "Artist", "albumName": "B", "trackUri": "u"}},
        {"track": None, "episode": {"episodeName": "pod"}}]}]})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Spotify Account Data/YourLibrary.json", lib)
        z.writestr("Spotify Account Data/Playlist1.json", pls)
        z.writestr("Spotify Account Data/StreamingHistory0.json", "[]")
    r = client.post("/api/import/spotify-export", files=[("files", ("my_spotify_data.zip", buf.getvalue()))]).json()
    assert r["liked"] == 1 and r["playlists"] == 1
    for _ in range(100):
        job = client.get(f"/api/import/jobs/{r['job']['id']}").json()
        if job["status"] != "running":
            break
        asyncio.run(asyncio.sleep(0.02))
    assert job["liked_added"] == 1 and job["matched"] == 2
    assert [t["title"] for t in client.get("/api/likes").json()["tracks"]] == ["x 1"]
    assert client.post("/api/import/spotify-export", files=[("files", ("notes.txt", b"hi"))]).status_code == 400


def test_parse_export_csv():
    csv_text = "Track URI,Track Name,Artist Name(s),Album Name,Duration (ms)\nu,Blinding Lights,The Weeknd,After Hours,200040\nu,,x,y,1\n"
    out = parse_export({"Gym_Bangers.csv": csv_text.encode(), "Liked_Songs.csv": csv_text.encode()})
    assert out.playlists[0][0] == "Gym Bangers"
    w = out.playlists[0][1][0]
    assert (w.title, w.artists, w.duration) == ("Blinding Lights", ["The Weeknd"], 200.04)
    assert len(out.liked) == 1


def test_spotify_url_and_embed_parsing():
    assert parse_spotify_url("https://open.spotify.com/intl-de/playlist/37i9dQZF1DXcBWIGoYBM5M?si=x") == ("playlist", "37i9dQZF1DXcBWIGoYBM5M")
    assert parse_spotify_url("spotify:album:4aawyAB9vmqN3uQ7FjRGTy") == ("album", "4aawyAB9vmqN3uQ7FjRGTy")
    assert parse_spotify_url("https://youtube.com") is None
    name, songs = parse_spotify_embed(EMBED)
    assert name == "Gym Hits" and songs[0].duration == 200


def test_match_scoring_prefers_right_song():
    want = Wanted("Blinding Lights", ["The Weeknd"], duration=200)
    right = Track(id="yt:aaaaaaaaaaa", source="youtube", title="Blinding Lights", artists=["The Weeknd"], duration=201)
    cover = Track(id="yt:bbbbbbbbbbb", source="youtube", title="Blinding Lights (Piano Cover)", artists=["Some Pianist"], duration=260)
    assert score(want, right) > score(want, cover)
    assert score(want, right) >= 1.6 > score(want, cover)


# ---- parsers ----------------------------------------------------------------------------------
def test_soundcloud_entry_parsing():
    t = sc_track({"id": "123", "title": "Mix", "uploader": "DJ", "duration": 61.5,
                  "thumbnail": "https://i1.sndcdn.com/artworks-x-large.jpg", "webpage_url": "https://soundcloud.com/dj/mix"})
    assert t.id == "sc:123" and t.cover.endswith("-t500x500.jpg") and t.url.endswith("/mix")
    assert sc_track({"id": "not-a-number"}) is None


def test_home_cards():
    assert card({"videoId": "dQw4w9WgXcQ", "title": "S", "artists": [{"name": "A", "id": "UC1"}]})["track"]["artist_id"] == "UC1"
    assert card({"browseId": "MPREb_1", "title": "LP", "year": "2020", "thumbnails": [{"url": "u=w60-h60", "width": 60}]})["cover"] == "u=w544-h544"
    assert card({"browseId": "UC9", "title": "Band"})["type"] == "artist"
    assert card({"playlistId": "PL1", "title": "Mix", "author": [{"name": "YT"}]})["subtitle"] == "YT"
    assert card({"title": "nothing"}) is None


def test_match_rules():
    from pulsar.importers import acceptable
    want = Wanted("Blinding Lights", ["The Weeknd"], duration=200)
    same = Track(id="yt:aaaaaaaaaaa", source="youtube", title="Blinding Lights", artists=["The Weeknd"], duration=201)
    spelled_differently = Track(id="yt:ccccccccccc", source="youtube", title="Blinding Lights", artists=["Weeknd, The"], duration=199)
    similar_title_wrong_artist = Track(id="yt:ddddddddddd", source="youtube", title="Lights", artists=["Someone"], duration=200)
    assert acceptable(want, same) and acceptable(want, spelled_differently)
    assert not acceptable(want, similar_title_wrong_artist)


def test_search_hiccups_are_not_remembered_as_missing(client, monkeypatch):
    import asyncio as aio
    from pulsar.importers import SearchFailed, match
    calls = []

    class Flaky:
        async def search(self, q, kind="songs", limit=5):
            calls.append(q)
            raise RuntimeError("429 Too Many Requests")

    monkeypatch.setattr("pulsar.importers.asyncio.sleep", lambda s: _noop())
    with pytest.raises(SearchFailed):
        aio.run(match(Flaky(), Wanted("Song", ["A"])))
    assert len(calls) == 3  # tried, retried twice, then gave up loudly


async def _noop():
    return None


def test_folders_pins_and_recents(client):
    a = client.post("/api/playlists", json={"name": "A"}).json()["id"]
    b = client.post("/api/playlists", json={"name": "B"}).json()["id"]
    gym = client.post("/api/folders", json={"name": "Gym"}).json()["id"]
    heavy = client.post("/api/folders", json={"name": "Heavy", "parent_id": gym}).json()["id"]
    assert client.put(f"/api/playlists/{a}/folder", json={"folder_id": heavy}).status_code == 200
    assert client.put(f"/api/playlists/{b}/folder", json={"folder_id": "nope"}).status_code == 404
    # a folder can't go inside itself
    assert client.patch(f"/api/folders/{gym}", json={"parent_id": heavy, "move": True}).status_code == 400
    assert client.patch(f"/api/folders/{heavy}", json={"name": "Heavy days"}).status_code == 200
    assert client.put("/api/library/pin", json={"item": f"folder:{gym}"}).status_code == 200
    assert client.put("/api/library/pin", json={"item": "bad item"}).status_code == 422
    client.put("/api/library/touch", json={"item": f"playlist:{b}"})
    s = client.get("/api/library/summary").json()
    assert {f["name"] for f in s["folders"]} == {"Gym", "Heavy days"}
    assert next(p for p in s["playlists"] if p["id"] == a)["folder_id"] == heavy
    assert s["meta"][f"folder:{gym}"]["pinned_at"] and s["meta"][f"playlist:{b}"]["touched_at"]
    assert s["meta"]["liked"]["pinned_at"]  # Liked Songs starts pinned, like Spotify
    # deleting a folder keeps what's inside, one level up
    client.delete(f"/api/folders/{heavy}")
    s = client.get("/api/library/summary").json()
    assert next(p for p in s["playlists"] if p["id"] == a)["folder_id"] == gym


def test_spotify_folders_mirror_the_app(tmp_path):
    from pathlib import Path
    from pulsar.db import Database
    from pulsar.spotify_folders import read_folders
    tree = read_folders("angelo123", [Path(__file__).parent / "fixtures" / "spotify-cache"])
    assert [n.get("name") for n in tree] == ["Gym Stuff", None]
    db = Database(tmp_path / "x.db")
    a, b, c = (db.create_playlist(n, origin="spotify-sync") for n in "abc")
    assert db.sync_spotify_folders(tree, {"A" * 22: a, "B" * 22: b, "C" * 22: c}) == 2
    folders = {f["name"]: f for f in db.folders()}
    assert folders["Heavy"]["parent_id"] == folders["Gym Stuff"]["id"]
    by = {p["name"]: p for p in db.playlists()}
    assert by["a"]["folder_id"] == folders["Gym Stuff"]["id"] and by["b"]["folder_id"] == folders["Heavy"]["id"]
    assert by["c"]["folder_id"] is None and by["a"]["lib_pos"] < by["b"]["lib_pos"] < by["c"]["lib_pos"]
    # you moved one yourself: the next sync leaves it alone; a folder removed in Spotify goes away
    db.move_playlist(b, None)
    tree[0]["children"].pop()  # Heavy deleted in the Spotify app
    assert db.sync_spotify_folders(tree, {"A" * 22: a, "B" * 22: b, "C" * 22: c}) == 1
    assert {p["name"]: p["folder_id"] for p in db.playlists()}["b"] is None
    assert [f["name"] for f in db.folders()] == ["Gym Stuff"]


def test_snappy_matches_the_reference():
    from pulsar.spotify_folders import snappy_decompress
    # "hello hello hello hello" compressed by Google's snappy
    assert snappy_decompress(bytes.fromhex("171468656c6c6f20420600")) == b"hello hello hello hello"


def test_pin_order(client):
    a = client.post("/api/playlists", json={"name": "A"}).json()["id"]
    f = client.post("/api/folders", json={"name": "Gym"}).json()["id"]
    assert client.put("/api/library/pins", json={"items": [f"folder:{f}", f"playlist:{a}", "liked"]}).status_code == 200
    meta = client.get("/api/library/summary").json()["meta"]
    order = sorted((k for k, v in meta.items() if v["pinned_at"]), key=lambda k: -meta[k]["pinned_at"])
    assert order == [f"folder:{f}", f"playlist:{a}", "liked"]
    assert client.put("/api/library/pins", json={"items": ["nope nope"]}).status_code == 422


def test_same_song_from_another_source_shows_liked(client):
    a = {"id": "yt:aaaaaaaaaaa", "source": "youtube", "title": "Heart-Shaped Box", "artists": ["Nirvana"]}
    b = {"id": "yt:bbbbbbbbbbb", "source": "youtube", "title": "Heart-Shaped Box", "artists": ["Nirvana"]}
    remix = {"id": "yt:ccccccccccc", "source": "youtube", "title": "Heart-Shaped Box (Remix)", "artists": ["Nirvana"]}
    client.put("/api/likes", json=a)
    pid = client.post("/api/playlists", json={"name": "P", "tracks": [b, remix]}).json()["id"]
    rows = client.get(f"/api/playlists/{pid}").json()["tracks"]
    assert [t["liked"] for t in rows] == [True, False]  # same song yes, a remix no
    player = client.app.state.player
    player.connect("pc", "PC")
    client.post("/api/player/play", json={"tracks": [b]}, headers={"X-Pulsar-Client": "pc"})
    assert player.snapshot()["current_liked"] is True
    # unliking from the copy you're playing removes the like for the song
    client.request("DELETE", f"/api/likes/{b['id']}", json=b)
    assert player.snapshot()["current_liked"] is False and client.get("/api/likes").json()["tracks"] == []
