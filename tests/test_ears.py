"""Your ears: the tone test, the weekly ear check, deeper bass, the blind test and matching a song's sound."""
import io
import json
import shutil
import subprocess
import wave
from pathlib import Path

import pytest

from pulsar.models import Track
from tests.test_out import WEB, node


def test_the_tone_test_helps_where_an_ear_hears_less():
    fair, tilted, floor = node(f"""const {{ tuning, TONES }} = await import("{(WEB / 'js/ears.js').as_uri()}");
const even = [2, 0, -3, -6, 9, 11].map((x) => x - 60);
console.log(JSON.stringify([tuning({{ l: even, r: even.map((x) => x + 3) }}), tuning({{ l: even, r: even.map((x, i) => (i > 3 ? x + 25 : x)) }}), tuning({{ l: even, r: even.map(() => -12) }})]));""")
    assert set(fair["l"] + fair["r"]) == {0}  # a few dB is only the test being a test
    assert tilted["l"] == [0] * 6 and tilted["r"][:4] == [0] * 4 and all(8 <= g <= 9 for g in tilted["r"][4:])
    assert max(floor["r"]) <= 9


def test_a_loud_week_adds_up():
    a = node(f"""const e = await import("{(WEB / 'js/ears.js').as_uri()}");
const now = new Date(2026, 5, 20, 12), days = {{ "2026-06-20": {{ min: 60, dose: .1, sum: 60 * 85 }}, "2026-06-14": {{ min: 60, dose: .2, sum: 60 * 75 }}, "2026-06-13": {{ min: 999, dose: 9, sum: 1 }} }};
const w = e.week({{ days }}, now);
console.log(JSON.stringify([e.dose(80, 2400), e.dose(83, 1200), e.dose(60, 99999), Math.round(e.guessDb({{ volume: 1 }})), Math.round(e.guessDb({{ volume: .5, lufs: -20, level: -8 }})), w.minutes, w.dose, w.db, e.guessDb({{ volume: 0 }})]));""")
    assert a == [1, 1, 0, 102, 82, 120, pytest.approx(.3), 80, 0]


def test_guessing_isnt_hearing():
    v = node(f"""const b = await import("{(WEB / 'js/blind.js').as_uri()}");
const tone = (fs, rate = 44100) => Float32Array.from({{ length: rate * 2 }}, (_, i) => fs.reduce((s, [f, a]) => s + a * Math.sin(2 * Math.PI * f * i / rate), 0));
const flat = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000].map((f) => [f, .05]), bassy = flat.map(([f, a]) => [f, f < 200 ? a * 2 : a]);
const x = b.balance(tone(flat), 44100), y = b.balance(tone(bassy), 44100);
console.log(JSON.stringify([b.chance(8, 8), b.verdict(8, 8)[0], b.verdict(4, 8)[0], b.verdict(6, 8)[0], b.shapeTo(y, x, 1), b.shapeTo(x, x)]));""")
    assert v[0] == 1 / 256 and v[1:4] == ["You can hear it", "You can't tell them apart", "Maybe"]
    gains = v[4]
    assert all(g > 4 for g in gains[:3]) and all(abs(g) <= 1.5 for g in gains[3:]) and set(v[5]) == {0}


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_a_clip_as_it_is_and_squeezed(client, tmp_path):
    song = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=440:duration=20", str(song)], check=True)
    st = client.app.state

    async def audio(t):
        return (str(song), False) if t.id == "local:1" else (None, False)
    st.loudness.audio = audio
    t = Track(id="local:1", source="local", title="A", artists=["B"], duration=20).model_dump()
    r = client.post("/api/sound/clip", json={"track": t, "at": 15, "long": 10, "kbps": [0, 48]})
    with wave.open(io.BytesIO(r.content)) as w:
        assert (w.getnchannels(), w.getframerate(), w.getnframes()) == (2, 44100, 882000)
        a, b = w.readframes(441000), w.readframes(441000)
    assert any(a[:400]) and a != b  # it moved the start back so there are ten full seconds
    assert client.post("/api/sound/clip", json={"track": t, "kbps": [47]}).status_code == 400
    assert client.post("/api/sound/clip", json={"track": {**t, "id": "local:2"}}).status_code == 409
