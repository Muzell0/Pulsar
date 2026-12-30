"""0.15.0: designs with their own menus and player (js/shell.js), and real waveforms."""
import re
import shutil
import subprocess
from array import array
from pathlib import Path

import pytest

from pulsar.loudness import WAVE_BARS, wave_bars, wave_file
from tests.test_loudness import needs_ffmpeg, wait_for

WEB = Path(__file__).resolve().parents[1] / "pulsar" / "web"
ID = "yt:aaaaaaaaaaa"
DESIGNS = ["amazon", "applemusic", "deezer", "pandora", "soundcloud", "spotify", "tidal", "ytmusic"]


# ---- waveforms -----------------------------------------------------------------------
def test_bars_follow_the_volume():
    quiet, loud = [100, -100] * 1500, [10000, -10000] * 1500
    bars = wave_bars(array("h", quiet + loud), 10)
    assert bars == [1] * 5 + [100] * 5


def test_silence_and_too_short():
    assert wave_bars(array("h", [0] * 1000), 10) == [0] * 10
    assert wave_bars(array("h", [1, 2, 3]), 10) is None


@needs_ffmpeg
def test_waveform_of_a_real_file(tmp_path):
    f = tmp_path / "a.mp3"  # two seconds of tone, then two of silence
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                    "-af", "apad=pad_dur=2", str(f)], check=True)
    bars = wave_file(str(f))
    assert len(bars) == WAVE_BARS and max(bars) == 100
    assert min(bars[10:130]) > 80 and max(bars[170:290]) < 5
    (tmp_path / "bad.mp3").write_text("not music")
    assert wave_file(str(tmp_path / "bad.mp3")) is None


@needs_ffmpeg
def test_waveform_route_reads_local_files(client):
    client.post("/api/library/rescan")
    track = client.app.state.db.local_tracks()[0].model_dump()
    first = client.get(f"/api/waveform/{track['id']}").json()
    assert first.get("pending") or first.get("peaks")
    got = wait_for(lambda: client.get(f"/api/waveform/{track['id']}").json().get("peaks"))
    assert len(got) == WAVE_BARS and max(got) == 100
    assert client.post("/api/waveforms", json={"ids": [track["id"], ID]}).json() == {"peaks": {track["id"]: got}}


@needs_ffmpeg
def test_songs_measured_before_waveforms_get_one(client):
    """Everyone who updates has loudness numbers but no waveforms."""
    client.post("/api/library/rescan")
    track = client.app.state.db.local_tracks()[0].model_dump()
    db = client.app.state.db
    db.save_loudness(track["id"], -9.0, -1.0)
    client.get(f"/api/waveform/{track['id']}")
    assert wait_for(lambda: db.waveform(track["id"]))["peaks"]
    assert db.get_loudness(track["id"])["lufs"] == -9.0  # left alone


def test_waveform_route_refuses_nonsense(client):
    assert client.get("/api/waveform/nope").status_code == 400
    assert client.post("/api/waveforms", json={"ids": ["yt:x"] * 201}).status_code == 422
    assert client.post("/api/waveforms", json={"ids": []}).json() == {"peaks": {}}


def test_a_song_that_cant_be_read_isnt_asked_for_again_and_again(client):
    client.app.state.db.save_waveform(ID, None)
    assert client.get(f"/api/waveform/{ID}").json() == {"id": ID, "unknown": True}


# ---- the pages -----------------------------------------------------------------------
def test_every_design_file_is_loaded_and_saved_for_offline():
    index, sw = (WEB / "index.html").read_text(), (WEB / "sw.js").read_text()
    shells = set(re.findall(r"^  (\w+): \{$", (WEB / "js/shell.js").read_text(), re.M))
    files = {f.stem for f in (WEB / "designs").glob("*.css")}
    assert shells == files == set(DESIGNS)
    for f in files:
        assert f'href="designs/{f}.css"' in index and f'"designs/{f}.css"' in sw
    for js in ("shell", "nowpage", "wave", "account", "you", "people", "connect", "window", "platforms"):
        assert f'"js/{js}.js"' in sw


@pytest.mark.parametrize("design", DESIGNS)
def test_a_design_file_only_touches_its_own_design(design):
    css = re.sub(r"/\*.*?\*/", "", (WEB / f"designs/{design}.css").read_text(), flags=re.S)
    css = re.sub(r"@keyframes[^{]+\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", "", css)
    for selectors in re.findall(r"([^{}]+)\{", css):
        if selectors.strip().startswith("@"):
            continue
        while re.search(r"\([^()]*\)", selectors):  # commas inside :is(...) don't start a new selector
            selectors = re.sub(r"\([^()]*\)", "", selectors)
        for one in selectors.split(","):
            assert one.strip().startswith(f':root[data-theme="{design}"]'), one.strip()


def test_every_icon_exists():
    index = (WEB / "index.html").read_text()
    for js in ("shell", "nowpage", "views", "account", "you", "people", "connect", "window", "platforms"):
        for icon in re.findall(r"""["#](i-[a-z-]+)["']""", (WEB / f"js/{js}.js").read_text()):
            assert f'id="{icon}"' in index, icon


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_every_script_is_a_working_module():
    """One typo or a name used twice in any file and the whole page stays empty."""
    for f in sorted((WEB / "js").glob("*.js")):
        r = subprocess.run(["node", "--input-type=module", "--check"], input=f.read_text("utf-8"), capture_output=True, text=True, encoding="utf-8")
        assert r.returncode == 0, f"{f.name}: {r.stderr}"


def test_every_settings_block_has_a_place_on_a_phone():
    """The phone shows Settings one part at a time: a block in no part could never be opened there."""
    you = (WEB / "js/you.js").read_text("utf-8")
    listed = set(re.findall(r'"#([a-z-]+-block)"', you))
    page = "".join((WEB / f"js/{f}.js").read_text("utf-8") for f in ("syncui", "offline", "touch", "tune", "equalizer", "around", "phone", "assist", "plugins", "debug", "safe", "watch", "desk", "sharein", "day", "meaning"))
    views = (WEB / "js/views.js").read_text("utf-8")
    page += views[views.index("PAGES.settings = "):]
    blocks = re.findall(r'<section class="block"(?: id="([a-z-]+)")?', page)
    assert set(filter(None, blocks)) == listed
