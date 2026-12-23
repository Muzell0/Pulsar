"""What Pulsar does with how songs sound (sound.py): Smart crossfade and beat-matched playlists, the mood
picker, and Tune the radio."""
from __future__ import annotations

import random
import threading

from . import sound
from .db import _fold
from .models import Track

KNOBS = ("new", "deep", "loud")  # each -1 to 1: familiar to new, popular to deep cuts, calm to loud
PLAIN_FADE = 6.0                 # when a mix is wanted and the beats don't fit, or a song hasn't been looked at


def _lead(t) -> str:
    names = t.artists if isinstance(t, Track) else t.get("artists") or []
    return _fold(names[0]) if names else ""


def _ranks(values: dict[str, float]) -> dict[str, float]:
    """Each one's place among the others, 0 to 1: your calmest song is calm for you, whatever the numbers say."""
    order = sorted(values, key=values.get)
    top = max(1, len(order) - 1)
    return {k: i / top for i, k in enumerate(order)}


class Ear:
    def __init__(self, player, db, past, tidy, views):
        self.player, self.db, self.past, self.tidy = player, db, past, tidy
        self.views = views  # () -> {track id: how often it was played on YouTube}
        self._known: tuple[object, dict[str, dict]] | None = None
        self._lock = threading.Lock()

    # ---- what's known ----
    def heard(self, _track_id: str = "") -> None:
        self._known = None

    def all(self) -> dict[str, dict]:
        with self._lock:
            db = self.db()
            if not self._known or self._known[0] is not db:
                with db.conn() as c:
                    rows = c.execute("SELECT * FROM sounds WHERE energy IS NOT NULL").fetchall()
                self._known = (db, {r["track_id"]: sound.light(dict(r)) for r in rows})
            return self._known[1]

    # ---- one song into the next ----
    def party(self) -> list[str]:
        return self.past.get("party", [])

    def set_party(self, href: str, on: bool) -> None:
        self.past.put("party", [h for h in self.party() if h != href] + ([href] if on else []))

    def _is_party(self, *tracks: Track) -> bool:
        lists = self.party()
        return bool(lists) and all((self.player.played_from(t) or {}).get("href") in lists for t in tracks)

    def blend(self, a: Track, b: Track) -> dict | None:
        party = self._is_party(a, b)
        if not party and not self.player.smart_fade:
            return None
        db = self.db()
        one, two = sound.row(db, a.id), sound.row(db, b.id)
        if party:
            ta, tb = self.player.trim(a) or {}, self.player.trim(b) or {}
            mix = sound.beat_mix(one, two, tb.get("start") or 0, ta.get("end"))
            return {"mix": mix} if mix else {"fade": PLAIN_FADE}
        if a.album and a.album == b.album and _lead(a) == _lead(b):
            return {"fade": 0.0}  # an album is already the way it's meant to go
        fade = sound.fade_between(one, two)
        return {"fade": PLAIN_FADE if fade is None else fade}

    # ---- the mood picker ----
    def places(self) -> list[dict]:
        """Your songs on the map: x is sad to happy, y is calm to wild."""
        known = self.all()
        have = {i: t for i, t in self.tidy.library().items() if i in known}
        x, y = _ranks({i: known[i]["mood"] for i in have}), _ranks({i: known[i]["energy"] for i in have})
        return [{"track": t, "x": round(x[i], 3), "y": round(y[i], 3)} for i, t in have.items()]

    def mood(self, x: float, y: float, count: int = 50) -> list[dict]:
        near = sorted(self.places(), key=lambda p: (p["x"] - x) ** 2 + (p["y"] - y) ** 2)[:count]
        # The closest ones come first, though not in the same order every time.
        near = [p["track"] for _, p in sorted(enumerate(near), key=lambda e: e[0] + random.uniform(0, 12))]
        return near

    # ---- Tune the radio ----
    def radio(self) -> dict:
        saved = self.past.get("radio", {}) or {}
        return {k: float(saved.get(k, 0)) for k in KNOBS}

    def set_radio(self, knobs: dict) -> dict:
        self.past.put("radio", {k: max(-1.0, min(1.0, float(knobs.get(k) or 0))) for k in KNOBS})
        return self.radio()

    def tuned(self) -> bool:
        return any(abs(v) > 0.05 for v in self.radio().values())

    def tune(self, found: list[Track], count: int, seeds: list[Track] = ()) -> list[Track]:
        """The songs radio found, the way you set it: put in another order, with some of your own on the familiar side."""
        knobs = self.radio()
        if not found or not self.tuned():
            return found[:count]
        mine = self.tidy.library()
        artists = {_lead(t) for t in mine.values()} | {_lead(p.track) for p in self.past.plays() if p.track}
        views, known = self.views(), self.all()
        fame = _ranks({t.id: views[t.id] for t in found if t.id in views})
        loud = _ranks({i: k["energy"] for i, k in known.items()})
        by: dict[str, list[float]] = {}
        for i, t in mine.items():
            if i in loud:
                by.setdefault(_lead(t), []).append(loud[i])

        def score(at: int, t: Track) -> float:
            s = -at / len(found)  # radio's own order still counts
            s += knobs["new"] * (-0.7 if t.id in mine else -0.4 if _lead(t) in artists else 0.6)
            s += knobs["deep"] * (0.5 - fame.get(t.id, 0.5)) * 1.8
            near = by.get(_lead(t))
            return s + knobs["loud"] * ((loud[t.id] if t.id in loud else sum(near) / len(near) if near else 0.5) - 0.5) * 1.8

        out = [t for _, _, t in sorted(((-score(i, t), i, t) for i, t in enumerate(found)), key=lambda e: e[:2])]
        share = max(0.0, -knobs["new"]) * 0.5
        if share > 0.05:
            near = {_lead(t) for t in [*seeds, *found]}
            have = {t.id for t in [*found, *seeds]}
            own = [Track.model_validate(t) for i, t in mine.items() if i not in have and _lead(t) in near]
            random.shuffle(own)
            every = max(2, round(1 / share))
            for k, t in enumerate(self.db().radio_filter(own)[:int(count * share)]):
                out.insert(min(len(out), k * every + 1), t)
        return out[:count]
