"""The weekly chart, its countdown, two years, the river, the yearbook, and questions about your listening."""
from datetime import date, datetime, timedelta

import pytest

from pulsar import charts
from pulsar.past import Play
from pulsar.sources.youtube import SourceError
from tests.conftest import yt_track


def play(day: str, title: str, artist: str = "Novak", n: int = 1, hour: int = 12):
    d = datetime.fromisoformat(day).replace(hour=hour)
    return [Play((d + timedelta(minutes=4 * i)).timestamp(), f"{title}|{artist}".lower(), title, artist, 200, "pulsar") for i in range(n)]


def test_the_weekly_chart():
    # 2027-01-01 is a Friday
    plays = play("2027-01-01", "A", n=5) + play("2027-01-02", "B", n=3) + play("2027-01-08", "B", n=6) + play("2027-01-09", "C", n=2) + play("2027-01-15", "Today", n=9)
    all_ = charts.charts(plays, date(2027, 1, 15))
    one, two = [c for c in all_ if c["rows"]]
    assert (one["date"], two["date"]) == ("2027-01-08", "2027-01-15")
    assert [r["key"][0] for r in one["rows"]] == ["a", "b"]
    assert [(r["key"][0], r["at"], r["last"], r["weeks"]) for r in two["rows"]] == [("b", 1, 2, 2), ("a", 2, 1, 2), ("c", 3, None, 1)]
    assert two["rows"][1]["best"] == 1 and two["rows"][1]["ones"] == 1 and not any("today" in r["key"] for r in two["rows"])
    assert charts.charts([]) == []


def test_what_the_dj_says():
    rows = [{"key": str(i), "at": i, "last": 9 if i == 2 else None if i == 4 else i, "best": 1, "weeks": 1 if i == 4 else 3, "ones": 3 if i == 1 else 0, "plays": 1} for i in range(1, 11)]
    said = charts.lines(rows, {str(i): (f"Song {i}", "Novak") for i in range(1, 11)}, "January 8th")
    assert said["10"].startswith("This is your top 10 for January 8th") and "3rd week at the top" in said["1"] and "again" in said["1"]
    assert "biggest climber" in said["2"] and said["4"] == "New at number 4: Song 4 by Novak." and "still at 3" in said["3"] and "7" not in said
    assert [charts.nth(n) for n in (1, 2, 3, 11, 12, 21, 111)] == ["1st", "2nd", "3rd", "11th", "12th", "21st", "111th"]


def test_two_years():
    plays = play("2025-02-01", "Old", "Gone", 20) + play("2025-02-02", "Both", "Stays", 20) + play("2025-11-01", "Late", "Late", 50) + play("2026-02-01", "Both", "Stays", 40) + play("2026-02-02", "New", "Fresh", 10)
    v = charts.versus(plays, 2025, 2026, {}, date(2026, 3, 1))
    assert v["part"] and v["then"]["plays"] == 40  # November isn't counted: this year hasn't had one yet
    assert v["gone"][0]["name"] == "Gone" and v["new"][0]["name"] == "Fresh" and v["rose"][0] == {"name": "Stays", "then": 20, "now": 40, "was": 2, "is": 1}
    assert charts.versus(plays, 2024, 2026, {}, date(2026, 3, 1)) is None


def test_the_river():
    r = charts.river(play("2026-01-05", "A", n=4) + play("2026-03-05", "B", n=2) + play("2026-03-06", "?"), {"a|novak": ["Rock"], "b|novak": ["Jazz", "Pop"]})
    assert r["at"] == ["2026-01-01", "2026-02-01", "2026-03-01"] and r["streams"][0] == {"name": "Rock", "values": [4, 0, 0]} and round(r["known"], 2) == .86
    many = charts.river([p for i in range(12) for p in play(f"20{10 + i}-01-05", f"S{i}")], {f"s{i}|novak": [f"G{i}"] for i in range(12)})
    assert many["months"] == 3 and len(many["streams"]) == 8 and many["streams"][-1]["name"] == "Other" and len(many["at"]) == 45 and many["at"][1] == "2010-04-01"
    assert sum(sum(s["values"]) for s in many["streams"]) == 12


NOW = datetime(2026, 12, 20, 15)
PLAYS = play("2024-07-04", "Sun", "Mara Vale", 6) + play("2025-06-10", "Low Tide", "The Low Tides", 9) + play("2025-06-11", "Sun", "Mara Vale", 2, hour=23) + play("2026-12-19", "Snow", "Novak", 3)
SONGS = {"sun|mara vale": {"album": "Bright"}, "low tide|the low tides": {"album": "Water"}}


@pytest.mark.parametrize("q,has,first", [
    ("What did I play most in summer 2025?", "Low Tide by The Low Tides in the summer of 2025, 9 times", "Low Tide"),
    ("What did I play the most last summer?", "Nothing played", None),
    ("who did I listen to most in 2025", "Mostly The Low Tides in 2025, 9 times", "Low Tide"),
    ("when did I first hear Mara Vale", "July 4, 2024. It was Sun. You've played Mara Vale 8 times", "Sun"),
    ("When was the last time I played Sun?", "June 11, 2025", "Sun"),
    ("how many times have I played sun", "You played Sun 8 times", "Sun"),
    ("How often did I play the low tides in 2024", "Not once in 2024", None),
    ("what did I play yesterday?", "3 songs yesterday, in this order", "Snow"),
    ("my top songs by mara vale", "Sun by Mara Vale", "Sun"),
    ("What do I play at night?", "Sun by Mara Vale at night, twice", "Sun"),
    ("how many different artists did I play since June 2025", "3 different artists since june 2025", None),
    ("what did I discover in 2025", "One song was new to you in 2025", "Low Tide"),
    ("which album did I play most", "Water, 9 times", None),
    ("how much did I listen in 2025", "You played music for", "Low Tide"),
    ("When did I first hear Nobody Known", "can't find", None),
])
def test_questions(q, has, first):
    r = charts.ask(PLAYS, SONGS, q, {}, NOW)
    assert has in r["says"], r["says"]
    assert (r["songs"][0][0].title if r.get("songs") else None) == first


def test_things_only_you_know():
    q = "What did I play most the summer I moved to Oslo?"
    r = charts.ask(PLAYS, SONGS, q, {}, NOW)
    assert r["when"] == "moved to Oslo"
    events = charts.keep_event({}, r["when"], date(2025, 6, 1), date(2025, 8, 31))
    assert charts.ask(PLAYS, SONGS, q, events, NOW)["says"] == "Low Tide by The Low Tides the summer you moved to Oslo, 9 times."
    assert "Low Tide" in charts.ask(PLAYS, SONGS, "top songs when I moved", events, NOW)["says"]


def test_the_pages(client):
    st = client.app.state
    assert client.get("/api/chart").status_code == 404
    assert client.get("/api/river").json()["streams"] == [] and client.get("/api/versus").json()["versus"] is None
    now = datetime.now()
    rows = []
    for i in range(12):
        t = yt_track(f"c{i}", f"Song {i}", "Novak")
        st.db.like(t)
        rows += [("spotify", (now - timedelta(days=8, minutes=60 * n + 4 * i)).timestamp(), t) for n in range(14 - i)]
    with st.db.conn() as c:
        c.executemany("INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)", [(t.id, t.model_dump_json(), at) for _, at, t in rows])
    st.past.forget_kept()
    d = client.get("/api/chart").json()
    assert d["rows"][0]["title"] == "Song 0" and d["rows"][0]["chart"]["at"] == 1 and d["ones"][0]["title"] == "Song 0"
    assert client.post("/api/chart/show?count=10").json() == {"songs": 10}
    assert st.player.current.title == "Song 9" and [t.title for t in st.player.queue][-1] == "Song 0"
    assert client.get(f"/api/dj?id={st.player.queue[-1].id}").json() == {"on": False, "line": st.dj.shows["#/chart/show"][st.player.queue[-1].id]}
    y = (now - timedelta(days=8)).year
    b = client.get(f"/api/yearbook/{y}").json()
    assert b["ten"][0]["title"] == "Song 0" and b["month_pages"][0]["songs"]
    client.put(f"/api/yearbook/{y}", json={"page": "cover", "text": "Good one"})
    assert client.get(f"/api/yearbook/{y}").json()["notes"] == {"cover": "Good one"}
    assert client.post("/api/ask-past", json={"text": "my top song"}).json()["tracks"][0]["title"] == "Song 0"


def test_last_winter_is_the_one_that_ended():
    january, july = datetime(2027, 1, 10), datetime(2027, 7, 10)
    def at(text, now):
        (a, b, words), _, _ = charts.when(text, {}, now)
        return date.fromtimestamp(a), words
    assert at("what did I play last winter", january) == (date(2025, 12, 1), "last winter")
    assert at("what did I play this winter", january) == (date(2026, 12, 1), "this winter")
    assert at("what did I play in winter", january) == (date(2026, 12, 1), "this winter")
    assert at("what did I play last winter", july) == (date(2026, 12, 1), "last winter")
    assert at("what did I play last summer", july) == (date(2026, 6, 1), "last summer")
    assert at("what did I play last summer", january) == (date(2026, 6, 1), "last summer")


def test_the_show_goes_on_without_songs_it_cannot_find(client):
    st, now = client.app.state, datetime.now()
    rows = [("spotify", int((now - timedelta(days=8, minutes=30 * n + i)).timestamp()), f"song {i}|novak|", f"Song {i}", "Novak", None, 200, None) for i in range(6) for n in range(9 - i)]
    st.past.add(rows)

    async def find(youtube, title, artist):
        if title == "Song 2":
            raise SourceError("no answer")
        return yt_track(title.replace(" ", ""), title, artist)
    st.past.find = find
    assert client.post("/api/chart/show").json() == {"songs": 5}
    assert st.player.current.title == "Song 5" and st.player.queue[-1].title == "Song 0"
