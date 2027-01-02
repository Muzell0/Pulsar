"""The big cover: how it opens by itself, and how the cover travels. Runs the app's own JavaScript under Node."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "pulsar" / "web"
CALM, STAGE, CSS = (WEB / "js/calm.js").read_text("utf-8"), (WEB / "js/stage.js").read_text("utf-8"), (WEB / "cinema.css").read_text("utf-8")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def run(tmp_path, code):
    f = tmp_path / "t.mjs"
    f.write_text(code, "utf-8")
    r = subprocess.run(["node", str(f)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_it_only_opens_by_itself_when_nobody_is_doing_anything(tmp_path):
    part = CALM[CALM.index("const BIG ="):CALM.index("function watchIdle()")].replace("export ", "")
    out = run(tmp_path, """
let after = "15", opened = 0, over = null, game = false, busy = null, video = false, playing = true;
const read = () => after, write = () => {}, gaming = () => game;
const document = { hidden: false, querySelector: () => busy }, location = { hash: "#/home" };
const $ = () => ({ checkVisibility: () => video });
const ctx = { state: () => ({ playing }), current: () => ({ id: "a" }), big: () => { opened += 1; } };
""" + part + """
const opens = (quiet = 20000) => { opened = 0; bigCover(quiet); return opened; };
const out = { yes: opens(), soon: opens(14000) };
after = "0"; out.off = opens(); after = "15";
playing = false; out.paused = opens(); playing = true;
busy = {}; out.dialog = opens(); busy = null;
video = true; out.video = opens(); video = false;
game = true; out.game = opens(); game = false;
document.hidden = true; out.hidden = opens(); document.hidden = false;
location.hash = "#/lyrics"; out.lyrics = opens(); location.hash = "#/home";
out.again = opens();
console.log(JSON.stringify(out));""")
    assert {k for k, v in out.items() if v} == {"yes", "again"}


@needs_node
def test_the_cover_starts_exactly_where_the_small_one_was(tmp_path):
    line = re.search(r"^export const landOn = .*$", STAGE, re.M)[0]
    assert run(tmp_path, line + """
const big = { left: 400, top: 40, width: 500 }, small = { left: 20, top: 840, width: 50 };
console.log(JSON.stringify([landOn(big, small), landOn(big, small, 2)]));""") == [
        "translate(-380px, 800px) scale(0.1)", "translate(-190px, 400px) scale(0.1)"]


def test_the_buttons_stay_while_the_rest_goes_dark():
    assert '.stage[data-view="big"].idle .buttons { opacity: 1; }' in CSS
    assert "opacity: var(--dim, .6)" in CSS and 'vars["--dim"]' in (WEB / "js/theme.js").read_text("utf-8")


def test_full_screen_has_the_same_volume_as_the_player_bar():
    main = (WEB / "js/main.js").read_text("utf-8")
    assert '<input type="range"' in STAGE and main.count("stage.volume(") == 2  # when it's dragged, and when the state says so
    assert ".stage-vol { position: absolute;" in CSS
