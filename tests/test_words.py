"""Credits, artist facts, finding a song by its words, sing-along spelling, concerts you've been to."""
import asyncio
import json
import time

import pytest

from pulsar import credits, gigs, spelling
from pulsar.models import Track
from tests.test_people import song


# ---- spelling ----
@pytest.mark.parametrize("said, spelled", [
    ("사랑해", "saranghae"), ("안녕하세요", "annyeonghaseyo"), ("좋아", "joa"), ("같이", "gachi"), ("합니다", "hamnida"), ("축하", "chuka"),
    ("신라", "silla"), ("한국어", "hangugeo"), ("없어", "eopseo"), ("Oh 넌 baby", "Oh neon baby"), ("좋다", "jota"), ("읽어", "ilgeo"), ("꽃", "kkot")])
def test_korean(said, spelled):
    assert spelling.korean(said) == spelled


@pytest.mark.parametrize("said, spelled", [
    ("ありがとう", "arigatou"), ("ちょっと", "chotto"), ("マッチ", "matchi"), ("スーパー", "suupaa"), ("しんよう", "shin'you"), ("ファイト！", "faito!"),
    ("きゃりー", "kyarii"), ("ジュース", "juusu"), ("こんにちは", "konnichiha")])
def test_kana(said, spelled):
    assert spelling.kana(said) == spelled


def test_japanese_words():
    got = spelling.japanese("", [("今日", "キョウ", "名詞"), ("は", "ハ", "助詞"), ("学校", "ガッコウ", "名詞"), ("へ", "ヘ", "助詞"), ("行き", "イキ", "動詞"),
                                 ("まし", "マシ", "助動詞"), ("た", "タ", "助動詞"), ("、", "、", "補助記号"), ("知っ", "シッ", "動詞"), ("て", "テ", "助詞"), ("Love", "ラブ", "名詞")])
    assert got == "kyou wa gakkou e ikimashita, shitte Love"


def test_which_language(tmp_path):
    s = spelling.Spelling(tmp_path)
    assert s.lines(["hello", "there"]) == {"language": None, "lines": [], "needs": None}
    assert s.lines(["你好"])["language"] is None  # Chinese isn't Japanese
    assert s.lines(["사랑해", "I love you"]) == {"language": "korean", "lines": ["saranghae", ""], "needs": None}
    assert s.lines(["さくら", "la la"])["lines"] == ["sakura", ""]
    assert "MB" in s.lines(["君の名は"])["needs"]  # kanji need the dictionary


# ---- finding a song by its words ----
def test_search_by_words(client):
    db, w = client.app.state.db, client.app.state.words
    db.delete_local_paths(list(db.local_mtimes()))
    a, b, c = song("a", "Alpha"), song("b", "Beta"), song("c", "Not mine")
    db.like(a)
    db.like(b)
    db.save_lyrics(a.id, source="lrclib", synced="[00:10.00] I can't stop\n[00:15.50] Running from the café light", plain=None)
    db.save_lyrics(b.id, source="lrclib", synced=None, plain="light up the cafe\nand then I'm running")
    db.save_lyrics(c.id, source="lrclib", synced=None, plain="running from the cafe light")
    r = client.get("/api/lyrics/search", params={"q": "running from the cafe"}).json()
    assert [(t["title"], t["line_at"]) for t in r["tracks"]] == [("Alpha", 15.5)] and r["songs"] == r["have"] == 2
    assert [t["title"] for t in w.search("cant stop running")] == ["Alpha"]  # over two lines
    assert {t["title"] for t in w.search("light cafe running")} == {"Alpha", "Beta"}  # any order, close together
    assert w.search("!!") == []


def test_getting_the_rest(client, monkeypatch):
    from pulsar import words
    monkeypatch.setattr(words, "GAP", 0)
    db, w = client.app.state.db, client.app.state.words
    db.like(song("a"))
    db.like(song("b"))
    asked = []

    async def get(t):
        asked.append(t.id)
        db.save_lyrics(t.id, source="none", synced=None, plain=None)
    monkeypatch.setattr(w.lyrics, "get", get)

    async def go():
        w.get_all()
        await w.task
    asyncio.run(go())
    assert sorted(asked[:2]) == [song("a").id, song("b").id] and all(x.startswith("local:") for x in asked[2:])
    assert w.status()["have"] == w.status()["songs"] == len(asked) == 4 and not w.status()["getting"]


# ---- credits ----
class MB:
    def __init__(self, **answers):
        self.answers, self.asked = answers, []

    async def get(self, path, **params):
        self.asked.append((path, params))
        return self.answers[path.split("/")[0] + ("_one" if "/" in path else "")]


ID = "11111111-2222-3333-4444-555555555555"
who = lambda n, i=ID: {"id": i, "name": n}  # noqa: E731


def test_song_credits():
    mb = MB(recording={"recordings": [{"id": "r1", "score": 100}, {"id": "r2", "score": 40}]},
            recording_one={"relations": [{"type": "producer", "artist": who("Pat")}, {"type": "instrument", "attributes": ["guitar"], "artist": who("Pat")},
                                         {"type": "performance", "work": {"title": "S", "relations": [{"type": "composer", "artist": who("Pat")}, {"type": "lyricist", "artist": who("Pat")}]}}]})
    got = asyncio.run(credits.of_song(mb, "Song (feat. X)", "Band"))
    assert [(g["title"], g["people"][0]["name"], g["people"][0]["did"]) for g in got] == [
        ("Written by", "Pat", "composer, lyricist"), ("Produced by", "Pat", ""), ("Performed by", "Pat", "guitar")]
    assert '"Song"' in mb.asked[0][1]["query"] and len(mb.asked) == 2


def test_what_else_they_made():
    mb = MB(artist_one={"name": "Pat", "relations": [{"type": "producer", "recording": {"id": "r1", "title": "One"}}, {"type": "mix", "recording": {"id": "r9", "title": "one"}},
                                                     {"type": "composer", "work": {"id": "w", "title": "Two"}}, {"type": "member of band", "artist": who("x")}]},
            recording={"recordings": [{"id": "r1", "artist-credit": [{"name": "A", "joinphrase": " & "}, {"name": "B"}]}]})
    assert asyncio.run(credits.of_person(mb, ID)) == {"id": ID, "name": "Pat", "songs": [
        {"title": "One", "artist": "A & B", "did": "producer, mix"}, {"title": "Two", "artist": "", "did": "composer"}]}


def test_artist_facts():
    a = {"score": 100, "name": "Mara Vale", "type": "Person", "area": {"name": "United States"}, "begin-area": {"name": "Tulsa"},
         "life-span": {"begin": "1994-03-01"}, "tags": [{"name": "pop", "count": 2}, {"name": "indie", "count": 9}, {"name": "junk", "count": 0}]}
    mb = MB(artist={"artists": [a]})
    assert asyncio.run(credits.facts(mb, "mara vale")) == {"from": "Tulsa, United States", "group": False, "begin": "1994", "end": "", "tags": ["indie", "pop"]}
    assert asyncio.run(credits.facts(mb, "Someone Else")) == {}


# ---- concerts you've been to ----
def test_gigs(client):
    g = client.post("/api/gigs", json={"artist": "Mara Vale", "day": "2024-06-01", "venue": "The Hall", "note": "rain"}).json()
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 40
    r = client.post(f"/api/gigs/{g['id']}/photos", files={"file": ("a.png", png, "image/png")}).json()
    name = r["photos"][0]
    assert client.get(f"/api/gig-photo/{name}").content == png
    assert client.post(f"/api/gigs/{g['id']}/photos", files={"file": ("a.txt", b"nope", "text/plain")}).status_code == 400
    client.put(f"/api/gigs/{g['id']}", json={"artist": "Mara Vale", "day": "2024-06-02"})
    assert client.get("/api/gigs").json()["gigs"][0]["photos"] == [name]
    year = client.get("/api/platforms/timeline").json()["years"][0]
    assert year["year"] == 2024 and year["gigs"][0]["day"] == "2024-06-02"
    assert client.post("/api/gigs", json={"artist": "x", "day": "June"}).status_code == 422
    client.delete(f"/api/gigs/{g['id']}")
    assert client.get("/api/gigs").json() == {"gigs": [], "coming": [], "ready": {}} and client.get(f"/api/gig-photo/{name}").status_code == 404


def test_calendar(client):
    show = {"id": "e1", "artist": "Mara Vale; live", "name": "Tour", "day": "2099-01-31", "time": "22:30:00", "venue": "The Hall", "city": "Tulsa, OK", "with": ["Novak"], "url": "https://t.test/" + "x" * 90}
    text = gigs.calendar(show)
    assert "DTSTART:20990131T223000" in text and "DTEND:20990201T013000" in text and "SUMMARY:Mara Vale\\; live" in text and "The Hall\\, Tulsa\\, OK" in text
    assert all(len(x.encode()) <= 75 for x in text.split("\r\n"))
    assert "DTSTART;VALUE=DATE:20990131" in gigs.calendar({**show, "time": None})
    with client.app.state.db.conn() as c:
        c.execute("INSERT INTO concerts (id, artist, day, data, found_at) VALUES ('e1', 'x', '2099-01-31', ?, ?)", (json.dumps(show), time.time()))
    r = client.get("/api/concerts/e1/calendar.ics")
    assert r.headers["content-type"].startswith("text/calendar") and r.text == r.text.strip() + "\r\n"
    assert client.get("/api/concerts/e2/calendar.ics").status_code == 404


def test_the_dictionary_as_it_is_on_pypi(tmp_path, monkeypatch):
    from pulsar import helpers

    def unpack(client, url, sha, to):  # the file is called system.dic in there, not system_small.dic
        d = to / "sudachidict_small" / "resources"
        d.mkdir(parents=True)
        (d / "system.dic").write_bytes(b"words")
    monkeypatch.setattr(helpers, "_wheel", lambda c, name: ("20261015", "u", "s", {}))
    monkeypatch.setattr(helpers, "_unpack", unpack)
    s = spelling.Spelling(tmp_path)
    assert not s.has_dictionary
    s.download()
    assert s.has_dictionary and [p.name for p in s.folder.iterdir()] == ["japanese-20261015"]
