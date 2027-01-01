"""Your day as a soundtrack, the morning show, getting ready for a concert, and Home Assistant."""
import asyncio
import importlib
import io
import sys
import types
import zipfile
from datetime import date, datetime, timedelta

import pytest

from pulsar import day
from pulsar.day import SHOW, events, feel_of, plan
from pulsar.setlists import likely
from tests.conftest import yt_track

ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:a
SUMMARY:Chemistry exam\\, part 2
LOCATION:Room 4
DTSTART:20260615T090000
DTEND:20260615T103000
END:VEVENT
BEGIN:VEVENT
UID:gym
SUMMARY:Gym
DTSTART:20260601T170000
DURATION:PT1H30M
RRULE:FREQ=WEEKLY;BYDAY=MO,TH;UNTIL=20260701T000000
EXDATE:20260618T170000
END:VEVENT
BEGIN:VEVENT
UID:gym
RECURRENCE-ID:20260622T170000
SUMMARY:Gym with
  Sam
DTSTART:20260622T180000
DTEND:20260622T190000
END:VEVENT
BEGIN:VEVENT
UID:b
SUMMARY:Band night
DTSTART:20260609T200000
DTEND:20260609T220000
RRULE:FREQ=MONTHLY;BYDAY=2TU
END:VEVENT
BEGIN:VEVENT
UID:c
SUMMARY:Pat's birthday
DTSTART;VALUE=DATE:20200615
RRULE:FREQ=YEARLY
END:VEVENT
BEGIN:VEVENT
UID:d
SUMMARY:Only three
DTSTART:20260614T080000
RRULE:FREQ=DAILY;COUNT=3
END:VEVENT
BEGIN:VEVENT
UID:x
SUMMARY:Called off
STATUS:CANCELLED
DTSTART:20260615T120000
END:VEVENT
END:VCALENDAR
""".replace("\n", "\r\n")


def on(y, m, d):
    a = datetime(y, m, d)
    return [e["title"] for e in events(ICS, a, a + timedelta(days=1))]


def test_a_calendar_with_things_that_repeat():
    assert on(2026, 6, 15) == ["Pat's birthday", "Only three", "Chemistry exam, part 2", "Gym"]
    assert on(2026, 6, 16) == ["Only three"] and on(2026, 6, 17) == []   # three, and no more
    assert on(2026, 6, 18) == []                                         # that one was taken out
    assert on(2026, 6, 22) == ["Gym with Sam"]                           # that one was moved
    assert on(2026, 7, 14) == ["Band night"] and on(2026, 7, 2) == []    # the second Tuesday; the gym ended
    assert on(2027, 6, 15) == ["Pat's birthday"]


def test_a_calendar_in_another_time_zone():
    text = "BEGIN:VEVENT\nSUMMARY:Call\nDTSTART:20260615T120000Z\nDTEND:20260615T130000Z\nEND:VEVENT"
    there = datetime.fromisoformat("2026-06-15T12:00:00+00:00").astimezone().replace(tzinfo=None)
    e = events(text, there - timedelta(hours=1), there + timedelta(hours=1))[0]
    assert e["start"] == there and e["end"] == there + timedelta(hours=1)
    assert events(text.replace("DTSTART:", "DTSTART;TZID=Nowhere Standard Time:").replace("Z\n", "\n"), datetime(2026, 6, 15), datetime(2026, 6, 16))[0]["start"].hour == 12


def test_the_day_in_pieces():
    d = date(2026, 6, 15)
    got = plan(events(ICS, datetime(2026, 6, 15), datetime(2026, 6, 16)), d, {})
    assert [(b["kind"], b["feel"], b["start"].strftime("%H:%M")) for b in got] == [
        ("music", "usual", "07:00"), ("event", "usual", "08:00"), ("music", "usual", "08:00"), ("music", "calm", "08:30"), ("event", "calm", "09:00"),
        ("music", "usual", "10:30"), ("music", "loud", "16:30"), ("event", "loud", "17:00"), ("music", "usual", "18:30")]
    assert feel_of("Gym", {"gym": "calm"}) == "calm" and feel_of("Contest signup") == "usual"  # "test" is a word of its own


@pytest.fixture
def cal(client, monkeypatch):
    st = client.app.state

    async def read(url):
        return ICS
    st.day._read = read
    st.day.clock = lambda: datetime(2026, 6, 15, 7, 40)
    st.past.put("day", {"calendar": "https://x.test/a.ics"})
    st.player.connect("pc", "PC", True)
    for i in range(30):
        st.db.like(yt_track(f"l{i}", f"Liked {i}"))

    async def search(q, limit=20):
        return [yt_track(f"{q[:4]}{i}", f"{q} {i}") for i in range(limit)]
    monkeypatch.setattr(st.youtube, "search", search)
    return st


def test_the_music_leans_toward_whats_coming(client, cal):
    r = client.post("/api/player/day", json={}).json()
    assert r["until"]["title"] == "Only three" and cal.player.queue[0].title.startswith("Liked")
    cal.day.clock = lambda: datetime(2026, 6, 15, 8, 5)
    r = client.post("/api/player/day", json={}).json()
    assert r["until"]["title"].startswith("Chemistry") and cal.player.queue[-1].title.startswith("calm")  # nothing measured yet: a search
    assert r["undo"]
    assert client.put("/api/day/feel", json={"title": "Chemistry exam, part 2", "feel": "loud"}).status_code == 200
    assert [b["feel"] for b in client.get("/api/day?on=2026-06-15").json()["blocks"] if b.get("before", "").startswith("Chem")] == ["loud"]


def test_by_itself_only_while_you_listen(client, cal):
    cal.day.clock = lambda: datetime(2026, 6, 15, 16, 31)
    run = lambda: client.portal.call(cal.day.tick) if getattr(client, "portal", None) else asyncio.run(cal.day.tick())
    assert run() is None                          # it's off
    client.put("/api/day", json={"auto": True})
    assert run() is None                          # and nothing is playing
    client.post("/api/player/day", json={"feel": "usual", "minutes": 60})
    assert run() == "Loud songs up next, before Gym"
    assert cal.player.queue[cal.player.index + 1].title.startswith("work")
    assert run() is None                          # once


def test_the_morning_show(client, cal, monkeypatch):
    async def weather():
        return {"line": "It's 61 degrees now, going up to 75, with rain. Take an umbrella."}

    async def album(bid):
        return {"tracks": [yt_track("new1", "Brand New").model_dump()]}
    cal.day.weather = weather
    monkeypatch.setattr(cal.youtube, "album", album)
    cal.day.news = lambda: [{"title": "The Album", "artist": "Mara Vale", "browse_id": "b"}]
    lines = client.post("/api/player/morning").json()["lines"]
    assert lines[0] == "Good morning. It's Monday, June 15. It's 61 degrees now, going up to 75, with rain. Take an umbrella."
    assert lines[1] == "Today is Pat's birthday. 3 things in your calendar: Only three at 8 in the morning, then Chemistry exam, part 2 at 9 in the morning and Gym at 5 in the afternoon."
    assert "The Album by Mara Vale. Here it is." in lines[2] and cal.player.queue[3].title == "Brand New"
    assert client.get(f"/api/dj?id={cal.player.queue[0].id}").json()["line"] == lines[0]
    cal.alarm.save({"show": True, "rise_minutes": 1})
    assert client.post("/api/alarm/try").status_code == 200
    assert cal.player.queue[0].id not in cal.dj.shows[SHOW] and cal.player.queue[1].id in cal.dj.shows[SHOW]  # soft at first, so it talks later


def test_no_calendar_no_weather_still_a_morning(client, cal):
    cal.past.put("day", {})
    assert len(client.post("/api/player/morning").json()["lines"]) == 1
    assert client.get("/api/day").json()["blocks"] == []
    assert client.put("/api/day", json={"calendar": "http://127.0.0.1/a.ics"}).status_code == 200  # (the fake reads anything)


def test_a_private_address_isnt_a_calendar(client):
    r = client.put("/api/day", json={"calendar": "http://127.0.0.1:1/a.ics"})
    assert r.status_code == 400 and not client.get("/api/day").json()["calendar"]


def test_weather_in_words():
    w = lambda now, high, code, wet=0: day.weather_line({"current": {"temperature_2m": now}, "daily": {"temperature_2m_max": [high], "weather_code": [code], "precipitation_probability_max": [wet]}})
    assert w(50.4, 71, 0) == "It's 50 degrees now, going up to 71, with clear skies."
    assert w(70, 66, 63, 80) == "It's 70 degrees, with rain. Take an umbrella." and w(20, 30, 73).endswith("snow. Take a coat.")
    from pulsar.concerts import geohash
    lat, lon = day.spot(geohash(41.88, -87.63))
    assert abs(lat - 41.88) < .1 and abs(lon + 87.63) < .1


# ---- getting ready ----
def test_the_likely_setlist():
    show = lambda *t: {"songs": [{"title": x, "by": None} for x in t]}  # noqa: E731
    got = likely([show("Open", "A", "B", "C", "Close"), show("Open", "A", "Rare", "C", "Close"), show("Open", "B", "A", "D", "Close"), show("x")])
    assert [s["title"] for s in got][0] == "Open" and got[-1]["title"] == "Close" and got[0]["of"] == 3
    assert "Rare" not in [s["title"] for s in got] and likely([]) == []


def test_two_weeks_before_a_show(client, monkeypatch):
    st, soon = client.app.state, date.today() + timedelta(days=10)
    for artist, d in (("Mara Vale", soon), ("Novak", soon + timedelta(days=30)), ("Old Band", date.today() - timedelta(days=9))):
        client.post("/api/gigs", json={"artist": artist, "day": d.isoformat(), "venue": "", "city": "", "note": ""})

    async def search(q, limit=20):
        return [yt_track(f"{q[:3]}{i}", f"Hit {i}", q if i % 2 else "Someone Else") for i in range(10)]
    monkeypatch.setattr(st.youtube, "search", search)
    r = client.get("/api/gigs").json()
    assert [g["artist"] for g in r["coming"]] == ["Mara Vale", "Novak"] and [g["artist"] for g in r["gigs"]] == ["Old Band"]
    assert asyncio.run(st.ready.look()) == ["Mara Vale"] and asyncio.run(st.ready.look()) == []
    pid = client.get("/api/gigs").json()["ready"][r["coming"][0]["id"]]
    p = st.db.playlist(pid)
    assert p["name"] == "Get ready: Mara Vale" and len(p["tracks"]) == 5
    client.delete(f"/api/playlists/{pid}")
    assert asyncio.run(st.ready.look()) == []  # you didn't want it
    assert client.post(f"/api/gigs/{r['coming'][1]['id']}/ready").json() == {"songs": 5, "from": 0, "why": "key"}


def test_one_concert_nobody_finds_does_not_stop_the_next(client, fake_yt):
    st, soon, told = client.app.state, date.today() + timedelta(days=5), []
    for who in ("Nobody Knows", "Mara Vale"):
        client.post("/api/gigs", json={"artist": who, "day": soon.isoformat()})
    asked = []

    async def search(q, *a, **k):
        asked.append(q)
        return [yt_track("m1", "One", "Mara Vale")] if q == "Mara Vale" else []
    fake_yt.search = search
    st.player._broadcast = told.append
    assert asyncio.run(st.ready.look()) == ["Mara Vale"] and {"type": "synced"} in told  # the library shows it right away
    assert asyncio.run(st.ready.look()) == [] and asked.count("Nobody Knows") == 1  # and it's left alone for a few hours


# ---- Home Assistant ----
def test_playing_from_home_assistant(client, cal):
    st = cal
    pid = st.db.create_playlist("Gym", tracks=[yt_track(f"g{i}", f"Lift {i}") for i in range(4)])
    names = client.get("/api/ha/lists").json()["lists"]
    assert names[0]["id"] == "liked" and {"id": f"playlist:{pid}", "name": "Gym", "count": 4}.items() <= names[1].items()
    assert client.post("/api/ha/play", json={"what": f"playlist:{pid}"}).json()["songs"] == 4 and st.player.current.title.startswith("Lift")
    assert client.post("/api/ha/play", json={"what": "gym", "when": "add"}).json()["songs"] == 4 and len(st.player.queue) == 8
    assert client.post("/api/ha/play", json={"what": "playlist:gone"}).status_code == 404
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/ha/addon.zip").content))
    assert {"custom_components/pulsar/manifest.json", "custom_components/pulsar/media_player.py", "custom_components/pulsar/translations/en.json"} <= set(z.namelist())
    assert b'"0.0.0"' not in z.read("custom_components/pulsar/manifest.json")


@pytest.fixture
def ha(monkeypatch):
    """Just enough of Home Assistant to load the player."""
    class Any_:
        def __init__(self, *a, **k):
            self.__dict__.update(k)

    class Flag(type):
        def __getattr__(cls, name):
            if name.startswith("_"):
                raise AttributeError(name)
            return 1 if cls.__name__ == "MediaPlayerEntityFeature" else name.lower()
    mods = {n: types.ModuleType(n) for n in ("homeassistant", "homeassistant.components", "homeassistant.components.media_player", "homeassistant.config_entries", "homeassistant.const",
                                             "homeassistant.core", "homeassistant.exceptions", "homeassistant.helpers", "homeassistant.helpers.aiohttp_client", "homeassistant.util", "aiohttp")}
    mp = mods["homeassistant.components.media_player"]
    for n in ("MediaClass", "MediaPlayerDeviceClass", "MediaPlayerEnqueue", "MediaPlayerEntityFeature", "MediaPlayerState", "MediaType", "RepeatMode"):
        setattr(mp, n, Flag(n, (), {}))
    mp.BrowseMedia, mp.MediaPlayerEntity = Any_, type("MediaPlayerEntity", (), {"async_write_ha_state": lambda self: None})
    mods["homeassistant.config_entries"].ConfigEntry = mods["homeassistant.core"].HomeAssistant = Any_
    mods["homeassistant.const"].Platform = Flag("Platform", (), {})
    mods["homeassistant.exceptions"].HomeAssistantError = type("HomeAssistantError", (Exception,), {})
    mods["homeassistant.helpers.aiohttp_client"].async_get_clientsession = lambda h: None
    mods["homeassistant.util"].dt = types.SimpleNamespace(utcnow=datetime.now)
    mods["aiohttp"].ClientTimeout = Any_
    for n, m in mods.items():
        monkeypatch.setitem(sys.modules, n, m)
    from tests.test_out import WEB
    monkeypatch.syspath_prepend(str(WEB))
    yield importlib.import_module("ha.pulsar.media_player")
    for n in [n for n in sys.modules if n == "ha" or n.startswith("ha.")]:
        del sys.modules[n]


def test_the_player_in_home_assistant(client, cal, ha):
    link = sys.modules["ha.pulsar.link"]
    assert link.read_address(" http://192.168.1.5:8765/?token=abc#/home ") == ("http://192.168.1.5:8765", "abc")
    with pytest.raises(ValueError):
        link.read_address("pulsar")
    lk = link.Link(None, "http://pc:1", "k&y")
    assert lk.picture("/api/cover/a") == "http://pc:1/api/cover/a?token=k%26y" and lk.picture(None) is None and lk.picture("https://x/y.jpg") == "https://x/y.jpg"

    async def ask(method, path, body=None):  # straight into the real app
        r = client.request(method, path, json=body)
        if r.status_code >= 400:
            raise RuntimeError(r.json()["detail"])
        return r.json()
    lk.ask = ask
    p = ha.PulsarPlayer(lk, "1")
    go = lambda c: asyncio.run(c)  # noqa: E731
    go(p._read_lists())
    assert "Liked Songs" in p._attr_source_list
    go(p.async_select_source("Liked Songs"))
    p.show(client.get("/api/player").json())
    assert p._attr_state == "playing" and p._attr_media_title.startswith("Liked") and p._attr_source == "Liked Songs" and p._attr_available
    go(p.async_media_pause()), go(p.async_set_volume_level(.3)), go(p.async_set_shuffle(True)), go(p.async_set_repeat("all")), go(p.async_media_next_track()), go(p.async_media_seek(5))
    p.show(client.get("/api/player").json())
    assert (p._attr_volume_level, p._attr_shuffle, p._attr_repeat) == (.3, True, "all")
    go(p.async_mute_volume(True)), go(p.async_mute_volume(False))
    assert cal.player.volume == .3
    assert len(go(p.async_browse_media()).children) >= 1
    with pytest.raises(Exception, match="isn't there"):
        go(p.async_play_media("playlist", "playlist:no"))


def test_home_assistant_hears_every_change(ha):
    link = sys.modules["ha.pulsar.link"]

    class Body:
        def __init__(self):
            self.parts = [b'data: {"type": "hel', b'lo"}\n\n: still here\n\nda', b'ta: {"type": "state"}\r\n\r\n', b""]

        async def readany(self):
            return self.parts.pop(0)

    class Got:
        status, content = 200, Body()
        raise_for_status = lambda self: None  # noqa: E731

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

    async def all_():
        return [m["type"] async for m in link.Link(types.SimpleNamespace(get=lambda *a, **k: Got()), "http://pc", "k").listen()]
    assert asyncio.run(all_()) == ["hello", "state"]
