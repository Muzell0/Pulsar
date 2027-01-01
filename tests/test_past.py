"""Listening history from other apps, and looking back over it (pulsar/past.py)."""
import io
import json
import time
import zipfile
from datetime import date, datetime

import pytest

from pulsar import past
from pulsar.past import Play
from tests.conftest import yt_track

TS = datetime(2023, 5, 4, 20, 0).timestamp()


def spot(at="2023-05-04T20:00:00Z", ms=200000, title="Night Drive", artist="Mara Vale"):
    return {"ts": at, "ms_played": ms, "master_metadata_track_name": title, "master_metadata_album_artist_name": artist,
            "master_metadata_album_album_name": "LP", "spotify_track_uri": "spotify:track:x"}


def zipped(**files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, text in files.items():
            z.writestr(name.replace("__", "/").replace("_dot_", "."), text)
    return b.getvalue()


def test_spotify_extended_history():
    z = zipped(**{"Spotify Extended Streaming History__Streaming_History_Audio_2023_0_dot_json": json.dumps([
        spot(), spot(ms=9000), {"ts": "2023-05-04T21:00:00Z", "ms_played": 900000, "episode_name": "A podcast", "master_metadata_track_name": None}])})
    rows = past.read_files({"my_spotify_data.zip": z})["spotify"]
    assert len(rows) == 1  # the skip and the podcast aren't plays
    app, at, key, title, artist, album, seconds, yt = rows[0]
    assert (title, artist, album, seconds) == ("Night Drive", "Mara Vale", "LP", 200)
    assert at == int(past.when("2023-05-04T20:00:00Z") - 200)  # when it started
    short = past.read_files({"StreamingHistory_music_0.json": json.dumps([{"endTime": "2023-05-04 20:00", "artistName": "A", "trackName": "B", "msPlayed": 60000}]).encode()})
    assert len(short["spotify"]) == 1


def test_google_takeout():
    rows = past.read_files({"watch-history.json": json.dumps([
        {"header": "YouTube Music", "title": "Watched Night Drive", "titleUrl": "https://music.youtube.com/watch?v=abcdefghijk", "subtitles": [{"name": "Mara Vale - Topic"}], "time": "2023-05-04T20:00:00.123Z"},
        {"header": "YouTube", "title": "Watched a cat", "titleUrl": "https://www.youtube.com/watch?v=abcdefghijk", "time": "2023-05-04T20:00:00Z"}]).encode()})["youtube"]
    assert len(rows) == 1 and rows[0][3:5] == ("Night Drive", "Mara Vale") and rows[0][7] == "abcdefghijk"
    html = ('<div class="content-cell">Watched\xa0<a href="https://music.youtube.com/watch?v=abcdefghijk">Rock &amp; Roll</a><br>'
            '<a href="https://www.youtube.com/channel/x">Kiko - Topic</a><br>May 4, 2023, 8:00:00\u202fPM EDT<br></div>')
    row = past.read_files({"watch-history.html": html.encode()})["youtube"][0]
    assert row[3:5] == ("Rock & Roll", "Kiko") and row[1] == int(TS)


def test_lastfm_csv_and_junk():
    rows = past.read_files({"me.csv": "Mara Vale,LP,Night Drive,04 May 2023 20:00\nbad,row\n".encode()})["lastfm"]
    assert rows[0][3:6] == ("Night Drive", "Mara Vale", "LP")
    with pytest.raises(past.PastError):
        past.read_files({"cat.json": b"[]"})
    with pytest.raises(past.PastError):
        past.read_files({"x.zip": b"nope"})


def test_import_counts_each_play_once(client):
    up = lambda name, data: client.post("/api/past/import", files={"files": (name, data)}).json()["added"][0]  # noqa: E731
    data = json.dumps([spot(), spot("2023-06-01T10:00:00Z")]).encode()
    assert up("endsong_0.json", data) == {"app": "spotify", "name": "Spotify", "read": 2, "new": 2}
    assert up("endsong_0.json", data)["new"] == 0
    # Last.fm heard the same Spotify play: a minute off, so it's that one
    at = datetime.fromtimestamp(past.when("2023-05-04T19:57:40Z"), tz=past.timezone.utc).strftime("%d %b %Y %H:%M")
    assert up("fm.csv", f"Mara Vale,LP,Night Drive,{at}\nMara Vale,LP,Night Drive,04 May 2021 20:00\n".encode())["new"] == 1
    s = client.get("/api/past/sources").json()
    assert {x["app"]: x["plays"] for x in s["sources"]} == {"spotify": 2, "lastfm": 1} and s["lastfm"] == {"user": "", "key": False}
    look = client.get("/api/past/look").json()
    assert look["plays"] == 3 and look["years"] == [2023, 2021] and look["firsts"][0]["plays"] == 3
    assert look["firsts"][0]["lookup"] is True
    t = client.get("/api/past/time/2023-05").json()
    assert t["plays"] == 1 and t["tracks"][0]["title"] == "Night Drive" and t["new_count"] == 0
    assert client.get("/api/past/time/2023-13").status_code == 404
    client.delete("/api/past/sources/spotify")
    assert client.get("/api/past/look").json()["plays"] == 1


def test_old_plays_become_songs_you_have(client):
    t = yt_track("have", "Night Drive", artists=["Mara Vale"]) if "artists" in yt_track.__code__.co_varnames else yt_track("have", "Night Drive")
    t.artists = ["Mara Vale"]
    client.put("/api/likes", json=t.model_dump())
    client.post("/api/past/import", files={"files": ("endsong_0.json", json.dumps([spot()]).encode())})
    row = client.get("/api/past/look").json()["firsts"][0]
    assert row["id"] == t.id and row["liked"] and "lookup" not in row


def P(day, key="a", app="spotify", h=12):
    return Play(datetime(*day, h).timestamp(), key, key.upper(), f"by {key}", 180, app)


def test_streaks():
    plays = [P((2026, 1, d)) for d in (1, 2, 3, 7, 8)]
    s = past.streaks(plays, date(2026, 1, 9))
    assert (s["now"], s["best"], s["best_end"], s["played_today"]) == (2, 3, "2026-01-03", False)
    assert past.streaks(plays, date(2026, 1, 10))["now"] == 0 and past.streaks([], date(2026, 1, 1))["best"] == 0
    # the days the clocks change are still one day apart
    assert past.streaks([P((2026, 3, 7)), P((2026, 3, 8)), P((2026, 3, 9))], date(2026, 3, 9))["now"] == 3


def test_looking_back():
    plays = [P((2024, 5, 4)), P((2024, 5, 4), "b"), P((2024, 5, 4), "b", h=13), P((2025, 5, 4)), P((2026, 5, 4))]
    days = past.on_this_day(plays, date(2026, 5, 4))
    assert [(d["year"], d["plays"]) for d in days] == [(2025, 1), (2024, 3)]
    assert days[1]["top"][0][0].key == "b" and days[1]["top"][0][1] == 2
    assert past.calendar(plays, 2024) == {"2024-05-04": [3, 9]}
    many = [Play(TS + i * 60, "a", "A", "x", 180, "pulsar") for i in range(120)]
    assert [(m["plays"], m["at"]) for m in past.milestones(many)] == [(100, TS + 99 * 60), (50, TS + 49 * 60)]
    f = past.firsts(plays)[0]
    assert f["plays"] == 3 and f["first"] < f["last"]


def test_which_app(client):
    now = time.time()
    plays = [Play(now - 400 * 86400, "a", "A", "x", 3600, "spotify"), Play(now - 5, "a", "A", "x", 7200, "youtube")]
    rows = {r["app"]: r for r in past.by_app(plays, {"spotify": 11.99, "youtube": 10, "tidal": 5}, now)}
    assert rows["spotify"]["year"] == 0 and rows["youtube"]["per_hour"] == 60 and rows["tidal"]["plays"] == 0
    a, b, c = yt_track("a", "One"), yt_track("b", "Two"), yt_track("c", "Three")
    only = past.only_on([("spotify", [a, b]), ("youtube", [b]), ("deezer", [c]), ("pulsar", [c])])
    assert {k: [t.title for t in v.values()] for k, v in only.items()} == {"spotify": ["One"]}
    client.put("/api/past/apps/cost", json={"app": "spotify", "cost": 11.99})
    assert client.get("/api/past/apps").json()["apps"][0]["cost"] == 11.99
    assert client.put("/api/past/apps/cost", json={"app": "nope", "cost": 1}).status_code == 400


def test_lastfm_pages(client):
    class Res:
        def __init__(self, d): self.d = d
        def json(self): return self.d

    class Http:
        asked = []

        async def get(self, url, params):
            self.asked.append(params)
            page = params["page"]
            song = {"name": f"Song {page}", "artist": {"#text": "Mara"}, "album": {"#text": ""}, "date": {"uts": str(1683230400 + page * 1000)}}
            return Res({"recenttracks": {"track": [song, {**song, "date": None, "@attr": {"nowplaying": "true"}}], "@attr": {"totalPages": "2"}}})

    import asyncio
    p, http = client.app.state.past, Http()

    async def go():
        p.lastfm(lambda: http, "me", "k")
        await p._task
        assert p.job["status"] == "done" and p.job["added"] == 2
        p.lastfm(lambda: http, "me", "k")
        await p._task
        assert http.asked[-1]["from"] == 1683230400 + 2000 - past.LATE  # what's new, and what a phone told it late

    asyncio.run(go())
    assert client.post("/api/past/lastfm", json={"user": "me", "key": "short"}).status_code == 400


def test_lastfm_that_stops_halfway_gets_the_rest_next_time(client, monkeypatch):
    import asyncio
    DAY = 86400
    plays = [1683230400 - n * 10 * DAY for n in range(6)]  # newest first, one a page

    class Http:
        broken = True

        async def get(self, url, params):
            have = [p for p in plays if p >= params.get("from", 0)]
            page = params["page"]
            if self.broken and page == 3:
                raise OSError("gone")
            song = {"name": f"Song {have[page - 1]}", "artist": {"#text": "Mara"}, "album": {"#text": ""}, "date": {"uts": str(have[page - 1])}}
            return type("R", (), {"json": lambda s: {"recenttracks": {"track": [song], "@attr": {"totalPages": str(len(have))}}}})()
    p, http = client.app.state.past, Http()

    async def go():
        async def run():
            p.lastfm(lambda: http, "me", "k")
            await p._task
            return p.job
        http.broken = False
        del plays[:5]
        await run()  # the first time, all of it
        plays[:0] = [1683230400 - n * 10 * DAY for n in range(5)]
        http.broken = True
        assert (await run())["status"] == "failed"
        http.broken = False
        assert (await run())["added"] == 3
    asyncio.run(go())
    assert p.sources()[0]["plays"] == 6


def test_keeping_what_only_one_app_has_takes_every_song(client):
    db = client.app.state.db
    pid = db.create_playlist("Theirs", origin="spotify-sync", tracks=[yt_track(f"{i:04}", f"Song {i}") for i in range(620)])
    assert pid and client.get("/api/past/apps").json()["only"][0]["count"] == 620
    r = client.post("/api/past/apps/save", json={"app": "spotify", "name": "Kept"}).json()
    assert r["count"] == 620 and db.playlist(r["id"])["count"] == 620
    assert client.post("/api/past/apps/save", json={"app": "spotify", "name": "Again"}).status_code == 404


def test_takeout_pages_in_another_language():
    cell = lambda words, day: f'<div>{words.replace("X", """<a href="https://music.youtube.com/watch?v=abcdefghijk">Night Drive</a>""")}<br><a href="https://www.youtube.com/channel/x">Mara Vale - Topic</a><br>{day}<br></div>'  # noqa: E731
    read = lambda *a: past.read_files({"Verlauf.html": cell(*a).encode()})["youtube"]  # noqa: E731
    assert read("X angesehen", "04.05.2023, 20:00:00 MESZ")[0][1] == int(datetime(2023, 5, 4, 20).timestamp())
    assert read("Watched\xa0X", "May 4, 2023, 8:00:00\u202fPM CET")[0][3:5] == ("Night Drive", "Mara Vale")
    with pytest.raises(past.PastError, match="pick JSON"):
        read("X 을(를) 시청함", "2023. 5. 4. 오후 8:00:00 KST")
