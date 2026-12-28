"""Liner notes, a band's people, and opening fast."""
import asyncio
import re
from pathlib import Path

from fastapi.testclient import TestClient

from pulsar import family
from pulsar.app import create_app
from pulsar.config import Settings
from pulsar.shell import Shell

from .conftest import FakeSoundCloud, FakeYouTube
from .test_out import node

WEB = Path(__file__).parent.parent / "pulsar" / "web"
A, B, C, D = (f"{n}0000000-0000-4000-8000-000000000000" for n in "abcd")


class MB:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    async def get(self, path, **params):
        self.asked.append((path, params))
        return self.answers[path]


def member(who, name, way="backward", begin=None, end=None, ended=False, did=()):
    return {"type": "member of band", "direction": way, "begin": begin, "end": end, "ended": ended, "attributes": list(did), "artist": {"id": who, "name": name}}


def test_a_band_has_its_people_with_when_they_were_in_it():
    mb = MB({"artist": {"artists": [{"id": D, "name": "Paper Lantern", "score": 95}, {"id": A, "name": "Paper Lanterns", "score": 100}]},
             f"artist/{A}": {"name": "Paper Lanterns", "type": "Group", "life-span": {"begin": "1998-03", "end": None, "ended": False}, "relations": [
                 member(C, "Cy", begin="2004", did=["drums (drum set)"]),
                 member(B, "Bo", begin="1998", end="2001-05", ended=True, did=["guitar", "original"]), member(B, "Bo", begin="2010", did=["guitar"]),
                 {"type": "collaboration", "direction": "backward", "artist": {"id": D, "name": "Not a member"}}]}})
    d = asyncio.run(family.band(mb, "paper lanterns"))
    assert (d["id"], d["group"], d["from"], d["over"]) == (A, True, 1998, False)
    assert [p["name"] for p in d["people"]] == ["Bo", "Cy"]
    assert d["people"][0]["spans"] == [{"from": 1998, "to": 2001, "left": True}, {"from": 2010, "to": None, "left": False}], "left and came back: one line, two spans"
    assert d["people"][0]["did"] == "guitar"


def test_a_name_nobody_has_exactly_is_nobody():
    assert asyncio.run(family.band(MB({"artist": {"artists": [{"id": A, "name": "Someone Else", "score": 100}]}}), "Nobody")) == {}


def test_a_person_has_their_bands():
    mb = MB({f"artist/{B}": {"relations": [member(A, "Paper Lanterns", "forward", "1998"), member(D, "Night Bus", "forward", "1990", "1995", True)]}})
    assert [x["name"] for x in asyncio.run(family.bands_of(mb, B))] == ["Night Bus", "Paper Lanterns"]


def release(*songs, **more):
    return {"date": "2001-02-03", "label-info": [{"label": {"name": "Small Label"}}], "media": [{"tracks": [{"recording": {"relations": r}} for r in songs]}], **more}


def by(kind, who, name, *did):
    return {"type": kind, "target-type": "artist", "attributes": list(did), "artist": {"id": who, "name": name}}


def test_the_booklet_says_who_did_what_on_which_songs():
    mb = MB({"release": {"releases": [{"id": A, "score": 100, "track-count": 14, "date": "1999"}, {"id": B, "score": 98, "track-count": 3, "date": "2001", "status": "Official"}, {"id": C, "score": 40, "track-count": 3}]},
             f"release/{B}": release([by("instrument", C, "Cy", "drums")], [by("instrument", C, "Cy", "drums")], [], relations=[by("producer", D, "Dee"), {"type": "recorded at", "place": {"name": "Room 5"}}])})
    d = asyncio.run(family.booklet(mb, "LP", "Mara Vale", 3))
    people = {p["name"]: p for g in d["groups"] for p in g["people"]}
    assert people["Cy"]["songs"] == [1, 2] and "drums" in people["Cy"]["did"]
    assert people["Dee"]["songs"] == [], "the whole album"
    assert (d["label"], d["day"], d["places"]) == ("Small Label", "2001-02-03", ["Recorded at Room 5"])
    assert [p for p, _ in mb.asked] == ["release", f"release/{B}"], "the version with your album's length, and nothing more"


def test_an_album_nobody_wrote_down_is_empty():
    assert asyncio.run(family.booklet(MB({"release": {"releases": []}}), "LP", "", 3)) == {}


def test_the_page_words():
    r = node("""
      const { runs, bars, years } = await import('./pulsar/web/js/booklet.js');
      console.log(JSON.stringify([runs([3, 1, 2, 7, 9, 10]), years({ from: 1998, to: 2001, left: true }), years({ from: 2004, to: null, left: false }), years({ from: null, to: null, left: true }),
        bars([{ from: 2000, to: 2010, left: true }, { from: null, to: null, left: true }], 2000, 2020)]));
    """)
    assert r[:4] == ["1 to 3, 7, 9, 10", "1998 to 2001", "Since 2004", "Left"]
    assert r[4][0] == {"left": 0, "width": 50, "vague": False} and r[4][1]["vague"] is True


# ---- opening fast ----
def site(tmp_path):
    return TestClient(create_app(Settings(music_dirs=[], data_dir=tmp_path / "data", path=tmp_path / "p.toml"), youtube=FakeYouTube(), soundcloud=FakeSoundCloud(), scan_on_start=False), client=("127.0.0.1", 5000))


def test_the_page_names_every_script_and_they_are_kept_for_good(tmp_path):
    with site(tmp_path) as c:
        r = c.get("/")
        stamp = re.search(r'src="v/([0-9a-f]{12})/js/main\.js"', r.text)[1]
        early = re.findall(rf'modulepreload" href="(v/{stamp}/[^"]+)"', r.text)
        assert len(early) > 80 and len(set(early)) == len(early)
        for f in [*early, f"v/{stamp}/styles.css", f"v/{stamp}/js/main.js"]:
            got = c.get("/" + f)
            assert got.status_code == 200 and "immutable" in got.headers["cache-control"], f
        assert r.headers["cache-control"] == "no-cache"
        assert c.get("/", headers={"if-none-match": r.headers["etag"]}).status_code == 304


def test_an_old_address_still_answers_but_is_not_kept(tmp_path):
    with site(tmp_path) as c:
        r = c.get("/v/000000000000/js/main.js")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
        assert c.get("/v/000000000000/../../app.py").status_code == 404
        assert c.get("/v/000000000000/%2e%2e/app.py").status_code == 404


def test_every_script_main_js_reaches_is_found():
    found = set(Shell(WEB).scripts())
    for f in found:
        for name in re.findall(r"""(?:^|\s)from\s+["']\./([\w./-]+\.js)["']""", (WEB / f).read_text("utf-8")):
            assert (Path(f).parent / name).as_posix() in found, f"{f} asks for {name}"


def test_a_changed_file_changes_the_address(tmp_path):
    (tmp_path / "js").mkdir()
    (tmp_path / "js/main.js").write_text('import { a } from "./a.js";\nimport "./b.js";\nconst later = () => import("./c.js");\n')
    for n in "abc":
        (tmp_path / f"js/{n}.js").write_text("export const a = 1;")
    (tmp_path / "index.html").write_text('<head><link rel="stylesheet" href="styles.css"><script type="module" src="js/main.js"></script>\n</head>')
    s = Shell(tmp_path)
    one, html = s.page()
    assert s.scripts() == ["js/main.js", "js/a.js", "js/b.js"], "what's only loaded when asked for waits"
    assert f'href="v/{one}/styles.css"' in html
    (tmp_path / "js/a.js").write_text("export const a = 22;")
    s._seen = ("", -10.0)
    assert s.page()[0] != one
