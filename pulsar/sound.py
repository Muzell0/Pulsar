"""What a song sounds like: its tempo and beat, how much energy it has, its key and roughly its mood,
and how it starts and ends.

loudness.py has every song's audio in its hands once (to measure how loud it is), so this reads the same
samples then: mono, 4000 a second. Nothing leaves the PC. It's plain arithmetic, so it's a good guess and
not the last word: a waltz can come out at double its tempo, and "happy" mostly means a major key, a
quick tempo and some brightness.

Used by Smart crossfade, beat-matched playlists, sorting a list by sound, the mood picker and Tune the radio.
"""
from __future__ import annotations

import math
import operator
import time
from array import array

SCHEMA = """
CREATE TABLE IF NOT EXISTS sounds (
    track_id TEXT PRIMARY KEY,
    bpm REAL, steady REAL, beat_in REAL, beat_out REAL,  -- one beat near the start, one near the end (seconds)
    energy REAL, mood REAL, note INTEGER, minor INTEGER,
    fade_in REAL, fade_out REAL, length REAL,            -- how long it takes to get going, and to die away
    made_at REAL NOT NULL
);
"""
COLUMNS = ("bpm", "steady", "beat_in", "beat_out", "energy", "mood", "note", "minor", "fade_in", "fade_out", "length")

HOP = 0.01                  # seconds between two looks at how loud it is
BPM_MIN, BPM_MAX = 70, 180
STEADY = 0.18               # from here on the beat is regular enough to mix on
FADE_MAX = 12.0
NOTES = ["C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B"]
# How strongly each note of the scale is felt in a major and a minor key (Krumhansl and Kessler, 1982).
MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]


def _dot(a, b) -> float:
    return sum(map(operator.mul, a, b))


def analyse(samples: array, rate: int = 4000) -> dict | None:
    hop = int(rate * HOP)
    n = len(samples) // hop
    if n < 1000:  # under ten seconds: a sound effect, not a song
        return None
    env = [math.sqrt(_dot(p, p) / hop) for p in (samples[i * hop:(i + 1) * hop] for i in range(n))]
    top = max(env)
    if top < 30:
        return None  # silence
    onsets = _onsets(env)
    bpm, steady = _tempo(onsets)
    length = n * HOP
    loud = sorted(env)
    rms = math.sqrt(_dot(env, env) / n)
    level = max(0.0, min(1.0, (20 * math.log10(rms / 32768 + 1e-9) + 32) / 24))
    squash = loud[n // 2] / (loud[int(n * 0.97)] or 1)       # the middle close to the top: it never lets up
    diff = list(map(operator.sub, samples[1:200001], samples[:200000]))
    part = samples[:200000]
    bright = min(1.0, math.sqrt(_dot(diff, diff) / (_dot(part, part) or 1)) / 1.1)
    busy = min(1.0, sum(1 for x in onsets if x > 0.35) / length / 4)
    energy = 0.4 * level + 0.25 * squash + 0.2 * busy + 0.15 * bright
    note, minor, sure = _key(samples, rate)
    quick = max(0.0, min(1.0, (bpm - 70) / 90))
    mood = (0.5 + (-0.32 if minor else 0.32) * min(1, sure * 4)) * 0.6 + 0.2 * quick + 0.1 * energy + 0.1 * bright
    fade_in, fade_out = _ends(env)
    beat = 60 / bpm
    half = min(n, int(45 / HOP))
    return {"bpm": round(bpm, 2), "steady": round(steady, 3), "beat_in": round(_phase(onsets[:half], beat), 3),
            "beat_out": round((n - half) * HOP + _phase(onsets[n - half:], beat), 3),
            "energy": round(energy, 3), "mood": round(mood, 3), "note": note, "minor": int(minor),
            "fade_in": fade_in, "fade_out": fade_out, "length": round(length, 2)}


def _onsets(env: list[float]) -> list[float]:
    """Where notes and drums hit: how much louder it got, against how much it usually does around there."""
    floor = max(env) * 0.003
    logs = [math.log(e + floor) for e in env]
    rise = [0.0, 0.0] + [max(0.0, logs[i] - logs[i - 2]) for i in range(2, len(logs))]
    w, out, run = 50, [], sum(rise[:50])
    for i, r in enumerate(rise):
        if i + w < len(rise):
            run += rise[i + w]
        if i - w >= 0:
            run -= rise[i - w]
        out.append(max(0.0, r - run / (2 * w)))
    return out


def _tempo(onsets: list[float]) -> tuple[float, float]:
    # Two minutes from the middle are plenty.
    k = min(len(onsets), int(120 / HOP))
    s = (len(onsets) - k) // 2
    x = onsets[s:s + k]
    x = [0.25 * a + 0.5 * b + 0.25 * c for a, b, c in zip([0.0] + x[:-1], x, x[1:] + [0.0])]
    mean = sum(x) / len(x)
    x = [v - mean for v in x]
    zero = _dot(x, x) or 1.0
    seen: dict[int, float] = {}

    def corr(lag: int) -> float:
        if lag not in seen:
            seen[lag] = _dot(x, x[lag:]) / zero * len(x) / max(1, len(x) - lag) if 0 < lag < len(x) else 0.0
        return seen[lag]

    def near(lag: float) -> float:
        i = int(lag)
        return corr(i) + (corr(i + 1) - corr(i)) * (lag - i)

    best, score = 120.0, -9.0
    bpm = BPM_MIN
    while bpm <= BPM_MAX:
        lag = 60 / bpm / HOP
        v = (near(lag) + 0.8 * near(2 * lag) + 0.6 * near(4 * lag)) * math.exp(-0.5 * (math.log2(bpm / 118) / 0.75) ** 2)
        if v > score:
            best, score = bpm, v
        bpm += 0.5
    # A beat 16 or 64 beats on pins the tempo down far better than one beat does.
    lag = 60 / best / HOP
    for beats, reach in ((4, 2.0), (16, 3.0), (64, 4.0)):
        if beats * lag + reach + 2 >= len(x):
            break
        steps = [beats * lag + reach * i / 8 for i in range(-8, 9)]
        lag = max(steps, key=near) / beats
    return 60 / (lag * HOP), max(0.0, min(1.0, near(lag * 4)))


def _phase(onsets: list[float], beat: float) -> float:
    step = beat / HOP
    if len(onsets) < step:
        return 0.0
    def hits(p):
        return sum(onsets[int(p + i * step)] for i in range(int((len(onsets) - 1 - p) / step)))
    return max(range(int(step)), key=hits) * HOP


def _key(samples: array, rate: int) -> tuple[int, bool, float]:
    """The note it's built on, minor or major, and how sure that is (0 to 1)."""
    size, looks = 4096, 36
    if len(samples) < size * 2:
        return 0, False, 0.0
    window = [0.5 - 0.5 * math.cos(2 * math.pi * i / size) for i in range(size)]
    waves = []
    for midi in range(48, 84):  # three octaves from the C under middle C
        f = 2 * math.pi * 440 * 2 ** ((midi - 69) / 12) / rate
        waves.append((midi % 12, [w * math.cos(f * i) for i, w in enumerate(window)], [w * math.sin(f * i) for i, w in enumerate(window)]))
    chroma = [0.0] * 12
    gap = (len(samples) - size) // looks
    for k in range(looks):
        part = samples[k * gap:k * gap + size]
        got = [(note, math.hypot(_dot(part, c), _dot(part, s))) for note, c, s in waves]
        most = max(v for _, v in got)
        if most > 0:
            for note, v in got:
                chroma[note] += v / most
    scores = sorted(((_corr(chroma[t:] + chroma[:t], shape), t, minor) for t in range(12) for shape, minor in ((MAJOR, False), (MINOR, True))), reverse=True)
    other = next(s for s, _, m in scores if m != scores[0][2])
    return scores[0][1], scores[0][2], max(0.0, min(1.0, scores[0][0] - other))


def _corr(a: list[float], b: list[float]) -> float:
    ma, mb = sum(a) / 12, sum(b) / 12
    a, b = [x - ma for x in a], [x - mb for x in b]
    return _dot(a, b) / (math.sqrt(_dot(a, a) * _dot(b, b)) or 1)


def _ends(env: list[float]) -> tuple[float, float]:
    """How many seconds the song takes to reach about half its usual level, and to fall away from it."""
    w = 25
    blocks = [sum(env[i:i + w]) / w for i in range(0, len(env) - w + 1, w)]
    usual = sorted(blocks)[len(blocks) * 6 // 10] * 0.5
    first = next((i for i, b in enumerate(blocks) if b >= usual), 0)
    last = next((i for i, b in enumerate(reversed(blocks)) if b >= usual), 0)
    return round(first * w * HOP, 2), round(last * w * HOP, 2)


# ---- keeping it ----
def save(db, track_id: str, found: dict | None) -> None:
    found = found or {}
    with db.conn() as c:
        c.execute(f"INSERT OR REPLACE INTO sounds (track_id, {', '.join(COLUMNS)}, made_at) VALUES ({', '.join('?' * (len(COLUMNS) + 2))})",
                  (track_id, *(found.get(k) for k in COLUMNS), time.time()))


def row(db, track_id: str) -> dict | None:
    with db.conn() as c:
        r = c.execute("SELECT * FROM sounds WHERE track_id = ?", (track_id,)).fetchone()
    return dict(r) if r else None


def known(db, ids) -> dict[str, dict]:
    """What's known about these songs. (All of them at once: a library has thousands.)"""
    want = set(ids)
    with db.conn() as c:
        return {r["track_id"]: dict(r) for r in c.execute("SELECT * FROM sounds WHERE energy IS NOT NULL") if r["track_id"] in want}


def wheel(note: int, minor: int) -> int:
    """Its place on the wheel DJs use, 1 to 24: neighbours sound good after each other."""
    hour = (note * 7 + (4 if minor else 7)) % 12 + 1
    return hour * 2 - (1 if minor else 0)


def light(r: dict) -> dict:
    """What a list needs to sort by, and to say in words."""
    return {"bpm": round(r["bpm"]), "energy": r["energy"], "mood": r["mood"], "key": wheel(r["note"], r["minor"]),
            "key_name": f"{NOTES[r['note']]} {'minor' if r['minor'] else 'major'}"}


# ---- one song into the next ----
def fade_between(a: dict | None, b: dict | None) -> float | None:
    """Smart crossfade: quiet endings blend for as long as they last, hard endings go straight on.
    None when one of them hasn't been looked at yet."""
    if not a or not b or a.get("fade_out") is None or b.get("fade_in") is None:
        return None
    out, start = a["fade_out"], b["fade_in"]
    if out < 1.0:
        return 0.0
    if out < 2.5:
        return 2.0 if start < 1 else 3.0
    return round(min(FADE_MAX, out + min(start, 2.0)), 1)


def beat_mix(a: dict | None, b: dict | None, start: float = 0.0, end: float | None = None, beats: int = 16) -> dict | None:
    """Lining up the beats: when (in the song that's ending) to bring the next one in, where to start that,
    how much faster or slower to play it meanwhile, and for how long. None when they don't fit together."""
    if not a or not b or not a.get("bpm") or not b.get("bpm") or min(a["steady"], b["steady"]) < STEADY:
        return None
    speed = min((a["bpm"] * k / b["bpm"] for k in (0.5, 1, 2)), key=lambda r: abs(math.log(r)))
    if abs(speed - 1) > 0.09:
        return None
    beat = 60 / a["bpm"]
    while beats > 4 and beats * beat > FADE_MAX:
        beats //= 2
    length = beats * beat
    stop = (end or a["length"]) - min(a["fade_out"] or 0, 20)
    at = a["beat_out"] + math.floor((stop - length - a["beat_out"]) / beat) * beat
    if at < 30:
        return None
    other = 60 / b["bpm"]
    first = b["beat_in"] + math.ceil((max(start, b["fade_in"] if b["fade_in"] < 12 else 0) - b["beat_in"]) / other - 0.01) * other
    return {"at": round(at, 3), "from": round(max(0.0, first), 3), "rate": round(speed, 4), "fade": round(length, 2)}
