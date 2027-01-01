"""Festival lineups, the words in a picture, country charts, and albums that are coming."""
import asyncio
from datetime import datetime

from pulsar import scout
from tests.conftest import yt_track

POSTER = """SUMMER FIELDS 2027 PRESENTS
FRIDAY 12 JULY
MARA VALE • THE LOW TIDES • Kiko Sun (live)
Doors at 14:00
20:30 Orchid Club, Dane Mercer
Saturday
Main Stage
Ivy & Ash / Novak / mara vale
and many more"""


def test_a_lineup():
    days = scout.lineup(POSTER)
    assert [d["name"] for d in days] == ["Friday 12 July", "Saturday"]
    assert days[0]["acts"] == ["Mara Vale", "The Low Tides", "Kiko Sun", "Orchid Club", "Dane Mercer"]
    assert days[1]["acts"] == ["Ivy & Ash", "Novak", "mara vale"]
    assert scout.lineup("One\nTwo")[0] == {"name": "", "acts": ["One", "Two"]}
    assert [d["name"] for d in scout.lineup("Day 1\nA Band\nSunday Service\nFri\nThe Others")] == ["Day 1", "Fri"]  # a band called Sunday Service isn't a day


def test_a_festival(client, fake_yt):
    st = client.app.state
    st.db.like(yt_track("a", "Known", "Novak"))
    fid = client.post("/api/festivals", json={"name": "Summer", "text": POSTER}).json()["id"]
    f = client.get(f"/api/festivals/{fid}").json()
    assert f["days"][1]["acts"][0] == {"name": "Novak", "songs": 1, "plays": 0, "cover": None, "artist_id": None}

    async def search(q, kind="songs", limit=20):
        return [yt_track("n1", "New", "Novak"), yt_track("n2", "Other", "Novaks"), yt_track("n3", "Newer", "Novak")]
    fake_yt.search = search
    got = client.post("/api/festival-act", json={"name": "Novak", "count": 3}).json()["tracks"]
    assert [t["title"] for t in got] == ["Known", "New", "Newer"]
    assert client.post("/api/festivals", json={"text": "14:00"}).status_code == 400
    undo = client.delete(f"/api/festivals/{fid}").json()["undo"]
    client.post(f"/api/undo/{undo}")
    assert len(client.get("/api/festivals").json()["festivals"]) == 1


def test_songs_in_a_screenshot():
    spotify = ["9:41   100%", "Road trip 2027", "Midnight City   ...", "M83", "Electric Feel", "E  MGMT • Oracular", "Home   Search   Your Library"]
    assert scout.songs_in(spotify[2:]) == [{"title": "Midnight City", "artist": "M83"}, {"title": "Electric Feel", "artist": "MGMT"}]
    assert scout.songs_in(["1. M83 - Midnight City", "2. MGMT – Kids", "PLAYLIST"]) == [{"title": "Midnight City", "artist": "M83"}, {"title": "Kids", "artist": "MGMT"}]
    assert scout.in_order([(200, 12, 20, "right"), (10, 10, 20, "left"), (10, 60, 20, "below")]) == ["left   right", "below"]


def test_reading_a_picture(client, monkeypatch):
    monkeypatch.setattr(scout, "read_picture", lambda p: ["Midnight City", "M83"])
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 40
    r = client.post("/api/read-picture", files={"file": ("a.png", png)}).json()
    assert r["songs"] == [{"title": "Midnight City", "artist": "M83"}]
    assert client.post("/api/read-picture", files={"file": ("a.txt", b"hello")}).status_code == 400
    job = client.post("/api/read-songs", json={"name": "Pic", "text": "Midnight City - Artist\nJust A Title"}).json()["job"]
    assert job["label"] == "Pic" and job["total"] == 2


def test_charts(client, fake_yt):
    async def charts(code, name):
        assert (code, name) == ("NO", "Norway")
        return {"about": "Top Norway", "tracks": [yt_track("no", "Hei").model_dump()], "artists": []}
    fake_yt.charts = charts
    assert client.get("/api/charts/no?name=Norway").json()["tracks"][0]["title"] == "Hei"
    assert client.get("/api/charts/norway").status_code == 404


def test_charts_from_youtube_music():
    from pulsar.sources.youtube import YouTubeSource
    yt = YouTubeSource.__new__(YouTubeSource)

    class Music:
        def get_charts(self, c):
            return {"countries": {"options": ["NO"]}, "videos": [{"playlistId": "VLPL1"}], "artists": [{"browseId": "UC1", "title": "A", "thumbnails": []}]}

        def search(self, q, filter, limit):
            return [{"browseId": "VLPLfound"}]

        def get_playlist(self, pid, limit):
            return {"title": pid, "tracks": []}
    yt._ytm = Music()
    assert asyncio.run(yt.charts("NO", "Norway"))["about"] == "PL1"
    other = asyncio.run(yt.charts("TV", "Tuvalu"))
    assert other["about"] == "PLfound" and other["artists"] == []


def test_coming_soon_says_when_nobody_answered(client):
    from pulsar.musicbrainz import MusicBrainzError
    st = client.app.state

    class MB:
        async def get(self, path, **p):
            raise MusicBrainzError("busy")
    st.musicbrainz = MB()
    st.db.follow_artist("UC1", "Novak", None)
    asyncio.run(st.coming.look(True))
    got = client.get("/api/coming").json()
    assert got["failed"] and got["albums"] == [] and not got["looking"]


def test_coming_soon(client, fake_yt):
    st = client.app.state
    asked = []

    class MB:
        async def get(self, path, **p):
            asked.append(p["query"])
            g = {"id": "g1", "title": "Next One", "first-release-date": "2027-03-05", "primary-type": "Album", "artist-credit": [{"name": "Novak"}]}
            return {"release-groups": [g, {**g, "id": "g2", "artist-credit": [{"name": "Somebody Else"}]}, {**g, "id": "g3", "first-release-date": "2027"}]}
    st.musicbrainz = MB()
    st.db.follow_artist("UC1", "Novak", None)
    st.coming.clock = lambda: datetime(2027, 3, 1, 9)
    asyncio.run(st.coming.look(True))
    got = client.get("/api/coming").json()
    assert [a["title"] for a in got["albums"]] == ["Next One"] and 'artist:"Novak"' in asked[0] and not got["albums"][0]["play"]
    client.put("/api/coming/g1", json={"on": True})
    assert client.get("/api/coming").json()["albums"][0]["play"]

    async def find_album(title, artist):
        return "MPRE1"
    fake_yt.find_album = find_album
    said = []
    st.player.connect("pc", "PC", True)
    st.player._broadcast, was = said.append, st.player._broadcast

    async def go(at):
        st.coming.clock = lambda: at
        return await st.coming.morning()

    def run(at):
        return client.portal.call(go, at)
    assert run(datetime(2027, 3, 4, 9)) == [] and run(datetime(2027, 3, 5, 7)) == []
    assert run(datetime(2027, 3, 5, 8)) == ["Next One"]
    assert st.player.current.title == "Track 1" and any(m.get("type") == "out-now" for m in said)
    assert run(datetime(2027, 3, 5, 9)) == []
    st.player._broadcast = was
