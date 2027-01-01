"""What plays next, picked on purpose: a drive, a path, scenes, DJ sets, year radio and the discovery cards."""
import time
from datetime import datetime

from pulsar import flow
from pulsar.models import Track
from tests.conftest import yt_track
from tests.test_out import WEB, node
from tests.test_shelf_arrows import needs_node

SET = """Recorded live in March
Tracklist:
01. 0:00 Mara Vale - Night Drive
02. [04:15] Orchid Club – Silver Rivers (Extended Mix)
3) 9:02 ID - ID
1:02:30 - Novak - Midnight Letters | Label
Follow me at 12 o'clock"""


def test_a_drive_ends_on_time_with_a_song_you_love():
    songs = [yt_track(f"d{i}", f"D{i}", f"A{i % 9}", 150 + (i * 37) % 160) for i in range(80)]
    love = {songs[5].id: 90, songs[7].id: 80, songs[9].id: 70}
    for minutes in (12, 25, 90):
        got = flow.drive(songs, minutes * 60, love, lambda t: t.duration)
        assert abs(sum(t.duration for t in got) - minutes * 60) <= 20 and len({t.id for t in got}) == len(got)
        assert got[-1].id in {t.id for t in sorted(songs, key=lambda t: -love.get(t.id, 0))[:12]}


def test_drive_plays(client):
    st = client.app.state
    st.player.connect("pc", "PC", True)
    for i in range(60):
        st.db.like(yt_track(f"v{i}", f"V{i}", f"B{i}", 140 + (i * 41) % 170))
    r = client.post("/api/player/drive", json={"minutes": 25}).json()
    assert abs(r["ends"] - time.time() - 1500) < 60 and st.player.queue[-1].title == r["last"]
    assert client.get("/api/player").json()["finish"] == "drive"  # so autoplay adds nothing when you've arrived
    assert client.post("/api/player/drive", json={"minutes": 600}).status_code == 400


def test_a_path_walks_from_one_to_the_other():
    t = lambda i: yt_track(f"p{i}", f"P{i}", f"C{i}").model_dump()
    places = [{"track": t(i), "x": i / 40, "y": i / 40} for i in range(41)]
    got = flow.path(places[0]["track"], places[40]["track"], places, {}, 9)
    steps = [int(x["title"][1:]) for x in got]
    assert steps[0] == 0 and steps[-1] == 40 and steps == sorted(steps) and len(set(steps)) == 9
    assert max(b - a for a, b in zip(steps, steps[1:])) <= 7


def test_a_path_needs_songs_it_has_heard(client):
    r = client.post("/api/path", json={"a": yt_track("a", "One").model_dump(), "b": yt_track("b", "Two").model_dump()})
    assert r.status_code == 400 and "One" in r.json()["detail"]


def test_reading_a_tracklist():
    got = flow.tracklist(SET, 4000)
    assert [(x["start"], x["artist"], x["song"]) for x in got] == [(0, "Mara Vale", "Night Drive"), (255, "Orchid Club", "Silver Rivers (Extended Mix)"), (542, "ID", ""), (3750, "Novak", "Midnight Letters | Label")]
    assert got[0]["end"] == 255 and got[-1]["end"] == 4000
    assert flow.tracklist("Doors at 19:30\nCurfew 23:00") == []


def test_a_set_is_split_and_found(client, fake_yt):
    async def details(tid):
        fake_yt.asked = getattr(fake_yt, "asked", 0) + 1
        return {"description": SET, "chapters": []}
    fake_yt.details = details
    r = client.get("/api/set/yt:abcdefghijk?duration=4000").json()
    assert len(r["parts"]) == 4 and client.get("/api/set/yt:abcdefghijk").json() == r and fake_yt.asked == 1
    assert client.post("/api/set-song", json={"artist": "Artist", "song": "Night Drive"}).json()["track"]["title"] == "Night Drive"
    assert client.post("/api/set-song", json={"artist": "Nobody", "song": "Unfindable"}).status_code == 404
    assert client.put("/api/set/sc:1", json={"text": "hello"}).status_code == 400
    assert len(client.put("/api/set/sc:1", json={"text": SET, "duration": 5000}).json()["parts"]) == 4


def test_scenes(client):
    st = client.app.state
    p = st.player
    assert client.post("/api/scenes", json={"name": "Rain"}).status_code == 400
    p.connect("pc", "PC", True)
    me = {"x-pulsar-client": "pc"}

    def play(tracks, **more):
        assert client.post("/api/player/play", json={"tracks": [t.model_dump() for t in tracks], **more}, headers=me).status_code == 200
    play([yt_track(f"s{i}", f"S{i}") for i in range(4)], start=2, shuffle=False, at=61)
    client.post("/api/player/speed", json={"speed": 0.9})
    p.set_volume(0.3)
    s = client.post("/api/scenes", json={"name": "Rain", "device": {"pulsar.sound": '{"room":"hall"}'}}).json()
    assert s["track"]["title"] == "S2" and s["speaker"] == "PC"
    client.post("/api/player/speed", json={"speed": 1})
    p.set_volume(0.8)
    play([yt_track("z", "Z")])
    r = client.post(f"/api/scenes/{s['id']}/play").json()
    assert r["device"] == {"pulsar.sound": '{"room":"hall"}'} and r["missing"] is None
    assert p.current.title == "S2" and 60 <= p.live_position() < 64 and p.speed_song == 0.9 and p.volume == 0.3 and [t.title for t in p.queue] == ["S0", "S1", "S2", "S3"]
    undo = client.delete(f"/api/scenes/{s['id']}").json()["undo"]
    assert client.get("/api/scenes").json()["scenes"] == []
    client.post(f"/api/undo/{undo}")
    assert len(client.get("/api/scenes").json()["scenes"]) == 1


def test_year_radio(client, fake_yt):
    db = client.app.state.db
    mine = yt_track("mine", "Had it")
    with db.conn() as c:
        c.execute("INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)", (mine.id, mine.model_dump_json(), datetime(2019, 5, 1).timestamp()))

    async def hits(year):
        return [yt_track("h1", "Big one"), yt_track("mine2", "Had it")]
    fake_yt.hits = hits
    r = client.get("/api/year/2019").json()
    assert [t["title"] for t in r["then"]] == ["Had it"] and [t["title"] for t in r["missed"]] == ["Big one"]
    assert {t["title"] for t in r["mix"]} == {"Had it", "Big one"} and len(r["mix"]) == 2
    assert client.get("/api/year/1200").status_code == 404


def test_discovery_cards(client, fake_yt):
    st = client.app.state
    assert client.get("/api/discover/cards").status_code == 400
    seed = yt_track("seed", "Seed", "Someone")
    st.db.like(seed)
    with st.db.conn() as c:
        c.execute("INSERT INTO history (id, track, played_at) VALUES (?, ?, ?)", (seed.id, seed.model_dump_json(), time.time() - 60))

    async def radio(tid, limit=25):
        return [yt_track("seed2", "Seed", "Someone"), *(yt_track(f"n{i}", f"New {i}", f"Artist {i}") for i in range(4))]
    fake_yt.radio = radio
    got = client.get("/api/discover/cards").json()["cards"]
    assert {c["title"] for c in got} == {"New 0", "New 1", "New 2", "New 3"} and got[0]["because"] == "Seed"
    no, yes = got[0], got[1]
    pid = client.post("/api/discover", json={"track": yes, "keep": True}).json()["playlist"]
    undo = client.post("/api/discover", json={"track": no, "keep": False}).json()["undo"]
    assert [t.title for t in st.db.playlist(pid)["tracks"]] == [yes["title"]]
    left = {c["title"] for c in client.get("/api/discover/cards").json()["cards"]}
    assert no["title"] not in left and yes["title"] not in left and len(left) == 2
    client.post(f"/api/undo/{undo}")
    assert no["title"] in {c["title"] for c in client.get("/api/discover/cards").json()["cards"]}
    assert isinstance(Track(**yes), Track)


def test_a_scene_finds_its_speaker_after_it_was_opened_again(client):
    p = client.app.state.player
    pc = p.connect("old-id", "PC", True)
    client.post("/api/player/play", json={"tracks": [yt_track("s", "S").model_dump()]}, headers={"x-pulsar-client": "old-id"})
    s = client.post("/api/scenes", json={"name": "Desk", "device": {"pulsar.eq": ""}}).json()
    p.disconnect(pc)
    p.connect("new-id", "PC", True)
    p.connect("phone", "Phone")
    r = client.post(f"/api/scenes/{s['id']}/play", headers={"x-pulsar-client": "phone"}).json()
    assert r["missing"] is None and p.output == "new-id" and r["device"] == {"pulsar.eq": ""}  # "": back to how it comes


def test_a_scene_you_may_not_play_changes_nothing(client):
    p = client.app.state.player
    p.connect("pc", "PC", True)
    client.post("/api/player/play", json={"tracks": [yt_track("s", "S").model_dump()]}, headers={"x-pulsar-client": "pc"})
    client.post("/api/player/speed", json={"speed": 0.8})
    s = client.post("/api/scenes", json={"name": "Loud"}).json()
    client.post("/api/player/speed", json={"speed": 1})
    p.blocked = lambda t: "Not on this profile"
    r = client.post(f"/api/scenes/{s['id']}/play")
    assert r.status_code == 400 and r.json()["detail"] == "Not on this profile" and p.speed_song == 1


def test_practice_gives_a_long_mix_its_own_speed_back(client):
    p = client.app.state.player
    p.connect("pc", "PC", True)
    client.post("/api/player/play", json={"tracks": [yt_track("mix", "Mix", duration=4000).model_dump(), yt_track("s", "S").model_dump()]}, headers={"x-pulsar-client": "pc"})
    client.post("/api/player/speed", json={"speed": 0.7, "long": True})
    client.post("/api/player/next")
    client.post("/api/player/speed", json={"speed": 1.25, "long": True})  # the song changed before the practice ended
    assert p.speed_long == 1.25 and p.speed_song == 1


@needs_node
def test_swipe_says_when_it_could_not_get_more():
    """The last card is gone and YouTube doesn't answer: it says so, and Try again goes on from there."""
    said = node(f"""
      const mk = () => {{ const o = {{ innerHTML: "", textContent: "", dataset: {{}}, style: {{ setProperty() {{}} }}, classList: {{ add() {{}}, toggle() {{}} }}, kids: {{}} }};
        o.querySelector = (s) => (o.kids[s] ??= mk()); o.querySelectorAll = () => []; return o; }};
      globalThis.Audio = class {{ pause() {{}} async play() {{}} }};
      let asked = 0;
      globalThis.fetch = async (u) => {{
        const cards = String(u).includes("cards"), ok = !cards || ++asked !== 2;
        const body = !ok ? {{ detail: "You seem to be offline." }} : cards ? {{ cards: [{{ id: "yt:" + asked, title: "Song " + asked, artists: ["Ann"], duration: 200 }}] }} : {{ playlist: "p" }};
        return {{ ok, status: ok ? 200 : 502, headers: {{ get: () => "application/json" }}, json: async () => body, text: async () => JSON.stringify(body) }};
      }};
      const flow = await import("{(WEB / 'js/flow.js').as_uri()}"), main = mk(), out = [];
      flow.init({{ pause() {{}} }});
      const press = async (key) => {{ const b = {{ dataset: {{ [key]: "" }}, textContent: "" }}; await main.onclick({{ target: {{ closest: () => b }} }}); await new Promise((go) => setTimeout(go, 400)); out.push(main.innerHTML); }};
      await flow.swipe(main, "", () => true, () => {{}});
      await press("start"); await press("no"); await press("start");
      console.log(JSON.stringify(out)); process.exit(0);""")
    assert "Song 1" in said[0] and "couldn't get more songs. You seem to be offline." in said[1] and "Try again" in said[1] and "Song 3" in said[2]
