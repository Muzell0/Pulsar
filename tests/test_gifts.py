"""Mixtapes, album swaps, battles and voice notes, between a few Pulsars and a pretend relay."""
import math
import shutil
import struct
import time
import wave

import pytest

from pulsar import friends as fr
from pulsar import gifts
from tests.test_circles import three
from tests.test_people import Net, song


def test_a_mixtape(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    sides = [[(song(f"a{i}", f"Side A {i}"), "remember this one?" if i == 0 else "") for i in range(12)], [(song("b", "Side B"), "")]]
    t = a.gifts.send_tape(bo, "For the drive", "Play it loud.", 2, sides)
    net.turn()
    got = b.gifts.tape(t["id"])
    assert got["who"] == "Ann" and got["sides"][0][0]["w"] == "remember this one?" and len(got["sides"][0]) == 12 and got["sides"][1][0]["title"] == "Side B" and got["opened"] is None
    assert [m["gift"] for m in b.heard if m.get("gift")] == ["Ann made you a mixtape: For the drive"]
    b.gifts.open_tape(t["id"])
    net.turn()
    assert a.gifts.tape(t["id"])["opened"] and [m["gift"] for m in a.heard if m.get("gift")] == ["Bo unwrapped For the drive"]
    net.at[id(b)] = 0  # the relay repeats everything
    net.turn()
    assert len(b.gifts.tapes()) == 1
    for bad in (("", sides), ("x", [[], []]), ("x", [sides[0] * 3, []])):
        with pytest.raises(fr.FriendError):
            a.gifts.send_tape(bo, bad[0], "", 0, bad[1])


def test_junk_isnt_kept(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    a._send(bo, {"k": "gift", "p": "a" * 32, "i": 0, "of": 1, "d": "bm90IHppcA=="})
    a._send(bo, {"k": "gift", "p": "b" * 32, "i": 5, "of": 2, "d": "x"})
    a._send(bo, {"k": "gift", "p": "../x", "i": 0, "of": 1, "d": "x"})
    a.gifts._send(bo, {"t": "tape", "id": "c" * 32, "at": 1, "name": "x", "note": "", "look": 1, "sides": "no"})
    a.gifts._send(bo, {"t": "voice", "id": "../../x", "d": "T2dnUw=="})
    a.gifts._send(bo, {"t": "enter", "id": "d" * 32, "song": {}})
    net.turn()
    assert b.gifts.tapes() == [] and not b.gifts.voices.exists() and b.gifts.voice("../x") is None


def test_an_album_for_an_album(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    a.gifts.give(bo, "Blue", "Joni", "MPREb_x", "https://evil.example/x.jpg", "Start here")
    net.turn()
    s = b.gifts.swaps(ann)[0]
    assert (s["title"], s["artist"], s["album_id"], s["cover"], s["mine"]) == ("Blue", "Joni", "MPREb_x", None, False)
    with pytest.raises(fr.FriendError, match="One album a week"):
        a.gifts.give(bo, "Other", "X", None, None, "")
    b.gifts.rate(s["id"], 5, "Wow")
    net.turn()
    assert (a.gifts.swaps(bo)[0]["stars"], a.gifts.swaps(bo)[0]["said"]) == (5, "Wow")
    a.gifts.give(bo, "Other", "X", None, None, "")  # rated: the next one can go


def test_a_battle(tmp_path):
    net, a, b, c, ann, bo, cy = three(tmp_path)
    g = a.circles.create("Crew", [bo, cy])["id"]
    net.turn()
    with pytest.raises(fr.FriendError, match="made the group"):
        b.gifts.start_battle(g, "x")
    a.gifts.start_battle(g, "Best bassline", weekly=True)
    net.turn()
    bid = b.gifts.battles(g)[0]["id"]
    assert b.gifts.battles(g)[0]["theme"] == "Best bassline"
    a.gifts.enter(bid, song("x", "Ann's"))
    b.gifts.enter(bid, song("y", "Bo's"))
    net.turn()
    v = a.gifts.battles(g)[0]
    assert v["sent"] == 2 and v["songs"] == [] and "in" not in v  # whose is whose stays off the host's screen
    c.gifts.enter(bid, song("z", "Cy's"))
    net.turn()
    v = c.gifts.battles(g)[0]
    assert v["state"] == "votes" and {s["title"] for s in v["songs"]} == {"Ann's", "Bo's", "Cy's"} and v["songs"][v["own"]]["title"] == "Cy's" and v["result"] == []
    with pytest.raises(fr.FriendError, match="somebody else"):
        c.gifts.vote(bid, v["own"])
    at = next(i for i, s in enumerate(v["songs"]) if s["title"] == "Bo's")
    c.gifts.vote(bid, at)
    a.gifts.vote(bid, at)
    b.gifts.vote(bid, next(i for i, s in enumerate(v["songs"]) if s["title"] == "Ann's"))
    net.turn()
    for x in (a, b, c):
        r = x.gifts.battles(g)[0]
        assert r["state"] == "done" and (r["result"][0]["who"] in ("Bo", "You"), r["result"][0]["votes"]) == (True, 2)
    all_ = a.gifts._get("battles")
    all_[bid]["at"] -= 8 * 86400
    a.gifts._put("battles", all_)
    a.gifts.tick()
    assert [x["state"] for x in a.gifts.battles(g)] == ["songs", "done"]
    new = a.gifts.battles(g)[0]
    all_ = a.gifts._get("battles")
    all_[new["id"]]["ends"] = time.time() - 1  # nobody sent anything
    a.gifts._put("battles", all_)
    a.gifts.tick()
    assert a.gifts.battles(g)[0]["state"] == "done"


def battle(tmp_path):
    net, a, b, c, ann, bo, cy = three(tmp_path)
    g = a.circles.create("Crew", [bo, cy])["id"]
    net.turn()
    a.gifts.start_battle(g, "Best bassline")
    net.turn()
    return net, a, b, c, g, a.gifts.battles(g)[0]["id"]


def test_everyone_sees_how_many_sent_and_voted(tmp_path):
    net, a, b, c, g, bid = battle(tmp_path)
    b.gifts.enter(bid, song("y", "Bo's"))
    net.turn()
    assert c.gifts.battles(g)[0]["sent"] == 0  # not at once each time: the relay counts notes
    a.gifts._told[bid] -= 1000
    a.gifts.tick()
    net.turn()
    assert [x.gifts.battles(g)[0]["sent"] for x in (a, b, c)] == [1, 1, 1]
    n = net.relay.n
    a.gifts._told[bid] -= 1000
    a.gifts.tick()
    net.turn()
    assert net.relay.n == n  # only when there's something new


def test_a_vote_waits_for_everyone_and_can_be_a_tie(tmp_path):
    net, a, b, c, g, bid = battle(tmp_path)
    b.gifts.enter(bid, song("y", "Bo's")), c.gifts.enter(bid, song("z", "Cy's"))
    net.turn()
    a.gifts.next(bid)  # Ann sent nothing
    net.turn()
    at = {s["title"]: i for i, s in enumerate(a.gifts.battles(g)[0]["songs"])}
    b.gifts.vote(bid, at["Cy's"]), c.gifts.vote(bid, at["Bo's"])
    net.turn()
    assert a.gifts.battles(g)[0]["state"] == "votes"  # two songs, two votes, but Ann hasn't
    a.circles.change(g, remove=[b.keys.public.hex()])
    all_ = a.gifts._get("battles")
    all_[bid]["by"][a.keys.public.hex()] = at["Cy's"]
    all_[bid]["by"].pop(b.keys.public.hex())
    a.gifts._put("battles", all_)
    a.gifts.tick()  # everyone who's still there has
    net.turn()
    assert a.gifts.battles(g)[0]["state"] == "done"
    assert [m["gift"] for m in c.heard if m.get("gift")][-1].endswith(" tied")


def test_who_won():
    row = lambda who, n: {"at": 0, "who": who, "votes": n}  # noqa: E731
    assert gifts.winners([row("A", 2), row("B", 2), row("C", 1)]) == ["A", "B"]
    assert gifts.winners([row("A", 2), row("B", 1)]) == ["A"] and gifts.winners([row("A", 0), row("B", 0)]) == [] == gifts.winners([])


def test_a_voice_note_is_kept_when_it_cant_be_converted(tmp_path, monkeypatch):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    monkeypatch.setattr(gifts, "ffmpeg_path", lambda: None)
    a.gifts._send(bo, {"t": "voice", "id": "e" * 32, "d": "T2dnUw=="})
    net.turn()
    assert b.gifts.voice("e" * 32).suffix == ".ogg"  # most phones play it like this
    monkeypatch.setattr(gifts, "_ffmpeg", lambda args, data: b"mp3")
    assert b.gifts.voice("e" * 32).read_bytes() == b"mp3" and [p.suffix for p in b.gifts.voices.iterdir()] == [".mp3"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_a_voice_note(tmp_path):
    net = Net(tmp_path, "Ann", "Bo")
    a, b, bo, ann = net.friends()
    with wave.open(str(tmp_path / "v.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(i * (.05 + .03 * math.sin(i / 900))))) for i in range(16000 * 10)))
    m = a.gifts.send_voice(bo, (tmp_path / "v.wav").read_bytes(), "", song("s", "Banger"), None)
    assert m["voice"] == 10 and m["track"]["title"] == "Banger"
    net.turn()
    got = b.messages(ann)[0]
    assert got["voice"] == 10 and b.gifts.voice(got["id"]).stat().st_size > 10000 and a.gifts.voice(m["id"])
    with pytest.raises(fr.FriendError, match="couldn't read"):
        a.gifts.send_voice(bo, b"not sound", "", None, None)


def test_the_page_online_is_the_page_in_the_app():
    from pathlib import Path
    root = Path(__file__).parent.parent
    assert (root / "docs/list/index.html").read_text(encoding="utf-8") == (root / "pulsar/web/list.html").read_text(encoding="utf-8")
