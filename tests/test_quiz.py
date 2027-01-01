"""The daily song, missing words, years, bingo, CDs, and the records you own."""
import json
import random
import shutil
import threading
from datetime import date
from pathlib import Path

import pytest

from pulsar import disc, quiz
from pulsar.models import Track
from pulsar.sources.youtube import SourceError
from tests.conftest import yt_track
from tests.test_out import node

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="Node.js needed to run the app's JavaScript")


def test_the_daily_song_is_the_same_for_everyone_and_takes_its_time_to_repeat():
    n = len(quiz.hits())
    days = [quiz.daily(date.fromordinal(quiz.FIRST.toordinal() + i)) for i in range(n)]
    assert len({(d["title"], d["artist"]) for d in days}) == n and days[0]["number"] == 1
    assert all(1960 < h["year"] < 2030 for h in quiz.hits())


def test_a_missing_word():
    lines = ["Walking down the silver road", "Counting every falling star", "Nobody could tell me why", "Morning never looked so far", "Walking down the silver road", "[Chorus]"]
    for i in range(30):
        q = quiz.missing_word(lines, random.Random(i))
        assert "____" in q["line"] and len(set(q["choices"])) == 4 and q["answer"] in q["choices"]
        assert q["line"].replace("____", q["answer"]).lower() == q["whole"].lower() == lines[q["at"]].lower()
        assert not set(q["choices"]) & (set(q["whole"].lower().split()) - {q["answer"]})
        assert q["at"] and q["whole"] != "Walking down the silver road"  # it comes twice, so the first time gives it away
    assert quiz.missing_word(["la la la la", "oh oh oh oh"], random.Random(1)) is None


def test_the_games_ask(client, fake_yt):
    st = client.app.state

    async def search(q, kind="songs", limit=20):
        return [Track(id="yt:live", title=f"{q} (Live)", artists=[q], source="youtube"), Track(id="yt:it", title=q, artists=[q], source="youtube")]
    async def offline(q, kind="songs", limit=20):
        raise SourceError("You seem to be offline.")
    fake_yt.search = offline
    r = client.get("/api/daily")  # the page still opens, with the other games on it
    assert r.status_code == 200 and r.json()["track"] is None and r.json()["error"] == "You seem to be offline." and r.json()["number"] >= 1
    fake_yt.search = search
    today = client.get("/api/daily").json()
    assert today["track"]["id"] == "yt:it" and today["number"] >= 1
    assert client.get("/api/daily?day=2020-01-01").status_code == 404
    assert client.get("/api/quiz/year").json()["year"] > 1960
    assert "needs 8 songs" in client.get("/api/quiz/year?yours=true").json()["detail"]  # says what's missing, not that it's looking
    assert "there aren't any yet" in client.get("/api/quiz/line").json()["detail"]
    t = yt_track("w", "Words", "Novak")
    st.db.add_history(t, None)
    st.past.forget_kept()
    st.db.save_lyrics(t.id, source="lrclib", synced="[00:01.00] Walking down the silver road\n[00:05.00] Counting every falling star\n[00:09.00] Nobody could tell me why", plain=None)
    q = client.get("/api/quiz/line").json()
    assert q["track"]["title"] == "Words" and q["start"] in (5, 9)


def test_bingo():
    b = quiz.Bingo([yt_track(str(i), f"Song {i}") for i in range(40)], random.Random(1))
    card = b.card("a")
    assert b.size == 5 and len(card) == 25 and card[12] is None and b.card("a") is card and b.card("b") != card
    with pytest.raises(ValueError):
        b.mark("a", 0)
    b.played = {t.id for t in b.songs}
    assert [b.mark("a", i) for i in (10, 11, 13, 14)] == [False, False, False, True]
    assert not b.mark("a", 0)
    with pytest.raises(ValueError):
        quiz.Bingo([yt_track(str(i), "Same") for i in range(40)])


def test_bingo_at_a_party(client):
    st = client.app.state
    st.settings.host = "0.0.0.0"
    for i in range(14):
        st.db.like(yt_track(f"b{i}", f"Song {i}"))
    assert client.post("/api/guests/bingo", json={"playlist": "liked"}).status_code == 400
    client.put("/api/guests", json={"on": True})
    code = st.party.code
    you = client.post(f"/api/guest/{code}/join", json={"name": "Sam"}).json()["you"]
    host = client.post("/api/guests/bingo", json={"playlist": "liked"}).json()
    assert host["bingo"]["of"] == 14 and host["bingo"]["played"] == 1
    me = {"X-Guest": you}
    seen = client.get(f"/api/guest/{code}", headers=me).json()
    assert seen["now"] is None and seen["next"] == [] and len(seen["bingo"]["songs"]) == 9 and st.player.current.title not in str(seen["guests"])
    st.party.bingo.played = {t.id for t in st.party.bingo.songs}
    for i in (0, 1):
        client.post(f"/api/guest/{code}/mark", json={"at": i}, headers=me)
    r = client.post(f"/api/guest/{code}/mark", json={"at": 2}, headers=me).json()
    assert r["said"] == "Bingo!" and r["bingo"]["won"] == ["Sam"]
    assert client.delete("/api/guests/bingo").json()["bingo"] is None
    assert client.get(f"/api/guest/{code}", headers=me).json()["now"]


# ---- CDs ----
OFFSETS = [150, 15363, 32314, 46592, 63414, 80489]


def _raw(offsets, end, data=()):
    msf = lambda f: bytes([0, f // 75 // 60, f // 75 % 60, f % 75])
    rows = [*((i + 1, o, i + 1 in data) for i, o in enumerate(offsets)), (0xAA, end, False)]
    return bytes([0, 0, 1, len(offsets)]) + b"".join(bytes([0, 0x14 if d else 0x10, n, 0]) + msf(o) for n, o, d in rows)


def test_reading_a_disc():
    toc = disc.read_toc(_raw(OFFSETS, 95462))
    assert disc.disc_id(toc) == "49HHV7Eb8UKF3aQiNmu1GR8vKTY-"  # the example MusicBrainz gives
    assert toc["tracks"][0] == {"n": 1, "start": 0, "count": 15213}
    enhanced = disc.read_toc(_raw([*OFFSETS, 95462 + disc.GAP], 200000, data=(7,)))
    assert disc.disc_id(enhanced) == disc.disc_id(toc)
    with pytest.raises(disc.DiscError):
        disc.read_toc(_raw([150], 9000, data=(1,)))
    assert disc.safe('AC/DC: "Live"?') == "AC_DC_ _Live__" and disc.safe("...") == "Unknown" and disc.safe("CON") == "CON_"


class FakeDrive:
    scratched = {30}

    def __init__(self, letter):
        pass

    def toc(self):
        return disc.read_toc(_raw([150, 250], 330))

    def read(self, start, count):
        if self.scratched & set(range(start, start + count)):
            return None
        return b"\x10\x00\x20\x00" * (disc.SECTOR // 4) * count

    def close(self):
        pass


@pytest.mark.skipif(not (disc.ffmpeg_path() or shutil.which("ffmpeg")), reason="needs ffmpeg")
def test_copying_a_disc(tmp_path, monkeypatch):
    from mutagen.flac import FLAC
    monkeypatch.setattr(disc.time, "sleep", lambda s: None)
    r, out = disc.Rip(FakeDrive), []
    info = {"title": "First/Last", "artist": "Novak", "year": "1999", "tracks": [{"title": "One", "artist": ""}, {"title": "Two", "artist": "Guest"}]}
    r.start("D", info, tmp_path, b"\x89PNG....", lambda made, on: out.append((made, dict(on))))
    for _ in range(200):
        if out:
            break
        threading.Event().wait(.05)  # disc.time.sleep is off here
    made, on = out[0]
    assert on["status"] == "done" and on["skipped"] == 1 and on["part"] == 1
    f = FLAC(made[1])
    assert made[1].relative_to(tmp_path).as_posix() == "Novak/First_Last/02 Two.flac"
    assert f["artist"] == ["Guest"] and f["albumartist"] == ["Novak"] and f["tracknumber"] == ["2"] and len(f.pictures) == 1
    assert f.info.sample_rate == 44100 and abs(f.info.length - 80 / 75) < .01
    with pytest.raises(disc.DiscError):
        r.start("D", {**info, "tracks": []}, tmp_path, None, None)


def test_names_for_a_disc():
    r = {"releases": [{"id": "r", "title": "T", "date": "1999-02-03", "artist-credit": [{"name": "A", "joinphrase": " & "}, {"name": "B"}],
                       "media": [{"position": 1, "discs": [{"id": "x"}], "tracks": []}, {"position": 2, "discs": [{"id": "me"}], "tracks": [{"title": "S", "artist-credit": [{"name": "C"}]}]}]}]}
    n = disc.names_from(r, "me")
    assert (n["artist"], n["year"], n["disc"], n["discs"], n["tracks"]) == ("A & B", "1999", 2, 2, [{"title": "S", "artist": "C"}])
    assert disc.names_from({}, "me") is None


def test_no_cd_drive_here(client):
    d = client.get("/api/disc").json()
    assert d["drives"] == [] and client.get("/api/disc/D").status_code == 404


# ---- records ----
def test_records(client, fake_yt):
    st = client.app.state

    class MB:
        async def get(self, path, **p):
            assert "barcode:75678263026" in p["query"]
            x = {"id": "r1", "title": "Blue", "date": "1971-06", "artist-credit": [{"name": "Joni"}], "media": [{"format": "12\" Vinyl"}]}
            return {"releases": [x, {**x, "id": "r2", "date": "2010"}]}
    st.musicbrainz = MB()
    found = client.get("/api/records/scan/075678263026").json()["found"]
    assert len(found) == 1 and found[0]["format"] == "Vinyl" and found[0]["year"] == "1971"
    assert client.get("/api/records/scan/abc").status_code == 400
    rid = client.post("/api/records", json=found[0]).json()["id"]
    assert client.post("/api/records", json=found[0]).status_code == 409

    async def find_album(title, artist):
        return "MPREb"
    fake_yt.find_album = find_album
    assert client.get(f"/api/records/{rid}/album").json() == {"id": "MPREb"}
    undo = client.delete(f"/api/records/{rid}").json()["undo"]
    assert client.get("/api/records").json()["records"] == []
    client.post(f"/api/undo/{undo}")
    assert client.get("/api/records").json()["records"][0]["album_id"] == "MPREb"


def test_finish_the_line_doesnt_look_forever(client, monkeypatch):
    import asyncio

    from pulsar.routes import quiz as routes
    st = client.app.state
    st.db.add_history(yt_track("w", "Words", "Novak"), None)
    st.past.forget_kept()

    async def slow(track):
        await asyncio.sleep(30)
    monkeypatch.setattr(st.lyrics, "get", slow)
    monkeypatch.setattr(routes, "LOOK_FOR", .2)
    r = client.get("/api/quiz/line")
    assert r.status_code == 504 and "too long" in r.json()["detail"]


# ---- pages opened with little or nothing in the library ----
WEB = Path(__file__).parent.parent / "pulsar/web/js"
PAGE = """globalThis.asked = []; globalThis.fetch = async (u) => { const p = String(u).replace(/^https?:..[^/]+/, ""); asked.push(p); const b = SAYS[p] ?? {}; return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => b, text: async () => JSON.stringify(b) }; };
const main = { innerHTML: "", querySelector: () => null, querySelectorAll: () => [] }, part = () => ({ addEventListener() {}, insertAdjacentHTML() {} });
main.querySelector = part;
"""


def opened(says: dict, js: str):
    return node(f"globalThis.SAYS = {json.dumps(says)};" + PAGE + js.replace("WEB", WEB.as_uri()))


@needs_node
def test_guess_the_song_says_what_it_needs_and_plays_a_friends_songs():
    js = """const g = await import("WEB/guess.js"); await g.page(main, () => true, () => {}); console.log(JSON.stringify(main.innerHTML)); process.exit();"""
    empty = opened({"/api/likes": {"tracks": []}, "/api/friends": {"on": False, "friends": []}}, js)
    assert "at least 4 liked songs" in empty and "#/import" in empty and "<form" not in empty
    bo = {"id": "b0", "name": "Bo", "state": "friend"}
    page = opened({"/api/likes": {"tracks": [{}] * 9}, "/api/friends": {"on": True, "friends": [bo, {**bo, "id": "c0", "name": "Cy"}], "blends": {"b0": "on", "c0": "asked"}}}, js)
    assert '<option value="likes">Liked Songs' in page and '<option value="blends/b0/songs">Bo' in page and "Cy" not in page


@needs_node
def test_swaps_and_battles_open_without_saying_whose():
    js = """const c = await import("WEB/circles.js"), g = await import("WEB/gifts.js");
    const has = { friends: () => SAYS.has, avatar: () => "", reload: async () => {} }; c.init({}, has); g.init({}, has);
    const out = []; for (const f of [g.swap, g.battle]) { await f(main, "", () => true, () => {}); out.push(main.innerHTML); } console.log(JSON.stringify(out)); process.exit();"""
    bo = {"id": "b0", "name": "Bo", "state": "friend"}
    for has in ({"on": False, "friends": []}, {"on": True, "friends": [], "groups": []}):
        for page in opened({"has": has}, js):
            assert 'href="#/friends"' in page and "Nothing here" not in page
    gifts = {"tapes": [], "swaps": [{"friend": "b0", "title": "Blue"}], "given": [], "battles": {"g1": "votes"}}
    groups = [{"id": "g2", "name": "Mine", "mine": True, "members": []}, {"id": "g1", "name": "Crew", "mine": False, "members": []}]
    swap, battle = opened({"has": {"on": True, "friends": [bo], "groups": groups}, "/api/gifts": gifts}, js)
    assert 'href="#/swap/b0"' in swap and "Gave you Blue" in swap
    assert battle.index("#/battle/g1") < battle.index("#/battle/g2") and "On now: time to vote" in battle and "Start one" in battle
