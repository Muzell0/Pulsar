"""Going through your library: what you skip, songs to give another try, ones in no playlist, resting
songs, time capsules, splitting and merging playlists, and all of it as a spreadsheet.

Skips aren't written down anywhere: a play is a skip when the next song started right after it.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import random
import re
import threading
import time
import uuid
from collections import Counter, defaultdict
from datetime import datetime

from . import keep
from .db import _fold, song_key
from .models import Track

DAY = 86400
QUICK = 10             # seconds: you didn't give it a chance
REST = 30 * DAY
SOON, LONG = 60 * DAY, 540 * DAY  # a second chance comes this long after the skip


# ---- skips ----
def skips(db) -> dict[str, dict]:
    """{song id: {"track", "plays": times it started, "skips": cut short, "quick": in the first ten seconds,
    "last_quick", "last_full", "row": skips in a row up to now}}"""
    with db.conn() as c:
        rows = c.execute("SELECT id, track, played_at FROM history ORDER BY played_at").fetchall()
    out: dict[str, dict] = {}
    for a, b in zip(rows, [*rows[1:], None]):
        s = out.setdefault(a["id"], {"plays": 0, "skips": 0, "quick": 0, "last_quick": 0, "last_full": 0, "row": 0})
        s["track"] = a["track"]
        s["plays"] += 1
        gap = b["played_at"] - a["played_at"] if b and b["id"] != a["id"] else None
        if gap is not None and gap < 60 and gap < 0.4 * (json.loads(a["track"]).get("duration") or 200):
            s["skips"] += 1
            s["row"] += 1
            if gap < QUICK:
                s["quick"] += 1
                s["last_quick"] = a["played_at"]
        else:
            s["row"] = 0
            s["last_full"] = a["played_at"]
    return out


def second_chances(db, now: float | None = None, limit: int = 50) -> list[dict]:
    """Songs you skipped right away a few months ago and never really heard."""
    now = now or time.time()
    out = [(s["last_quick"], json.loads(s["track"])) for s in skips(db).values()
           if s["quick"] <= 3 and not s["last_full"] and SOON < now - s["last_quick"] < LONG]
    out.sort(key=lambda x: -x[0])
    return [{**t, "skipped_at": at} for at, t in out[:limit]]


def always_skipped(db) -> list[dict]:
    """Songs in your own playlists and likes that never get to play, most skipped first."""
    seen = {i: s for i, s in skips(db).items() if s["row"] >= 3 and s["skips"] / s["plays"] >= 0.7}
    if not seen:
        return []
    names = {p["id"]: p["name"] for p in db.playlists() if p["origin"] != "spotify-sync"}
    where: dict[str, dict] = defaultdict(lambda: {"lists": {}, "liked": False})
    with db.conn() as c:
        for r in c.execute("SELECT playlist_id, track_id FROM playlist_items"):
            if r["track_id"] in seen and r["playlist_id"] in names:
                where[r["track_id"]]["lists"][r["playlist_id"]] = names[r["playlist_id"]]
        for r in c.execute("SELECT id FROM likes"):
            if r["id"] in seen:
                where[r["id"]]["liked"] = True
    out = [{**json.loads(seen[i]["track"]), "skips": seen[i]["skips"], "plays": seen[i]["plays"], "lists": list(w["lists"].values()), "liked_song": w["liked"],
            "where": f"Skipped {seen[i]['skips']} of {seen[i]['plays']} times"} for i, w in where.items()]
    return sorted(out, key=lambda t: -t["skips"])


def clear_out(db, ids: set[str]):
    """Takes songs out of your own playlists. Returns how to put them back."""
    undos = []
    for p in db.playlists():
        if p["origin"] == "spotify-sync":
            continue
        for i, t in reversed(list(enumerate(db.playlist(p["id"])["tracks"]))):
            if t.id in ids:
                undos.append((p["id"], db.remove_from_playlist(p["id"], i)))

    def undo():
        for pid, gone in reversed(undos):
            db.restore_to_playlist(pid, gone)
    return len(undos), undo


def unsorted(db) -> list[dict]:
    """Liked songs that aren't in any playlist, the ones you've had longest first."""
    with db.conn() as c:
        have = {song_key(json.loads(r["track"])) for r in c.execute("SELECT track FROM playlist_items")}
        likes = [(json.loads(r["track"]), r["liked_at"]) for r in c.execute("SELECT track, liked_at FROM likes ORDER BY liked_at")]
    return [{**t, "added_at": at} for t, at in likes if song_key(t) not in have]


# ---- a song that needs a rest ----
class Rest:
    """Overplayed songs stay out of the way for a while. They come back by themselves."""

    def __init__(self, past):
        self.past, self._kept = past, None

    def all(self, now: float | None = None) -> dict[str, dict]:
        now, db = now or time.time(), self.past.db()
        if not self._kept or self._kept[0] is not db:
            self._kept = (db, self.past.get("rest", {}))
        return {i: r for i, r in self._kept[1].items() if r["until"] > now}

    def _save(self, d: dict) -> None:
        self.past.put("rest", d)
        self._kept = None

    def start(self, track: Track, seconds: float = REST) -> float:
        until = time.time() + seconds
        self._save({**self.all(), track.id: {"track": track.model_dump(), "until": until, "key": song_key(track)}})
        return until

    def stop(self, track_id: str, track: Track | None = None) -> None:
        """Back from resting, whichever copy of the song was put to rest."""
        rows = self.all()
        keys = {rows[track_id]["key"]} if track_id in rows else {song_key(track)} if track else set()
        self._save({i: r for i, r in rows.items() if i != track_id and r["key"] not in keys})

    def has(self, t: Track | dict) -> bool:
        r = self.all()
        return bool(r) and ((t["id"] if isinstance(t, dict) else t.id) in r or song_key(t) in {x["key"] for x in r.values()})

    def without(self, tracks: list) -> list:
        return [t for t in tracks if not self.has(t)] if self.all() else tracks


# ---- time capsules ----
class Capsules:
    """A playlist you can't open until a day you pick. It leaves your library and comes back that day."""

    def __init__(self, past):
        self.past = past
        self._lock = threading.Lock()  # the page and the day's check may both find one that's due

    def _all(self) -> dict[str, dict]:
        return self.past.get("capsules", {})

    def public(self) -> list[dict]:
        return sorted(({"id": i, "name": c["name"], "count": len(c["tracks"]), "sealed": c["sealed"], "opens": c["opens"]} for i, c in self._all().items()), key=lambda c: c["opens"])

    def seal(self, pid: str, opens: float):
        db = self.past.db()
        p = db.playlist(pid)
        if not p:
            raise KeyError(pid)
        if not p["tracks"]:
            raise ValueError("Put some songs in it first")
        if opens < time.time() + 60:
            raise ValueError("Pick a day that hasn't come yet")
        with self._lock, db.conn() as c:  # into the capsule and out of your library in one go
            sealed, whole = time.time(), keep.whole(c, pid)
            # "tracks" and "dates" are all an older Pulsar needs to open it. "whole" has the cover, folder and older days too.
            self._put(c, {**self._in(c), pid: {"name": p["name"], "description": p["description"], "tracks": [t.model_dump() for t in p["tracks"]],
                                               "dates": [a for a, _ in p["added"]], "sealed": sealed, "opens": opens, "whole": base64.b64encode(keep.pack(whole)).decode()}})
            c.execute("DELETE FROM library_meta WHERE item = ?", (f"playlist:{pid}",))
            c.execute("DELETE FROM playlists WHERE id = ?", (pid,))  # not into the trash: that would be a way to peek
            c.execute("INSERT OR REPLACE INTO sync_gone (kind, id, at, sealed) VALUES ('playlist', ?, ?, 1)", (pid, sealed))

    @staticmethod
    def _in(c) -> dict[str, dict]:
        r = c.execute("SELECT value FROM keep_kv WHERE key = 'capsules'").fetchone()
        return json.loads(r["value"]) if r else {}

    @staticmethod
    def _put(c, all_: dict[str, dict]) -> None:
        c.execute("INSERT OR REPLACE INTO keep_kv (key, value) VALUES ('capsules', ?)", (json.dumps(all_),))

    def open_due(self, now: float | None = None, only: str | None = None) -> list[dict]:
        """The ones whose day has come are playlists again. only: undo of a seal."""
        now, out = now or time.time(), []
        is_due = lambda i, c: i == only if only else c["opens"] <= now  # noqa: E731
        if not any(is_due(i, c) for i, c in self._all().items()):
            return []
        with self._lock, self.past.db().conn() as c:  # the playlist is there before the capsule is gone, or neither happens
            all_ = self._in(c)
            due = {i: k for i, k in all_.items() if is_due(i, k)}
            for pid, k in due.items():
                at = datetime.fromtimestamp(k["sealed"])
                words = k["description"] if only else f"{k['description']} A time capsule from {at:%B} {at.day}, {at.year}.".strip()
                if k.get("whole"):
                    d = keep.unpack(base64.b64decode(k["whole"]))
                else:  # sealed by an older Pulsar
                    tracks = [Track.model_validate(t) for t in k["tracks"]]
                    d = {"playlist": {"name": k["name"], "created_at": k["sealed"], "songs_at": k["sealed"]},
                         "items": [{"track_id": t.id, "track": t.model_dump_json(), "added_at": a or 0, "added_by": None} for t, a in zip(tracks, k["dates"])]}
                if c.execute("SELECT 1 FROM playlists WHERE id = ?", (pid,)).fetchone():
                    pid = uuid.uuid4().hex[:12]  # it came back some other way: this one is next to it
                d["playlist"] |= {"id": pid, "description": words}
                keep.put_whole(c, d)
                out.append({"id": pid, "name": k["name"], "sealed": k["sealed"]})
            if due:
                self._put(c, {i: k for i, k in all_.items() if i not in due})
        return out


# ---- playlists into one, and one into several ----
def merged(db, pids: list[str]) -> tuple[list[Track], list[float | None], int]:
    """Every song of these playlists once, in order, with the first date it was added. And how many doubles that saved."""
    out: dict[str, tuple[Track, float | None]] = {}
    total = 0
    for pid in pids:
        tracks, dates = (lambda p: (p["tracks"], [a for a, _ in p["added"]]))(db.playlist(pid)) if pid != "liked" else (db.likes(), [None] * len(db.likes()))
        for t, at in zip(tracks, dates):
            total += 1
            k = song_key(t)
            if k in out:
                was = out[k][1]
                out[k] = (out[k][0], min(was, at) if was and at else was or at)
            else:
                out[k] = (t, at)
    return [t for t, _ in out.values()], [a for _, a in out.values()], total - len(out)


TEMPO = ((0, 90, "Slow (under 90 BPM)"), (90, 110, "Easy (90 to 110)"), (110, 128, "Moving (110 to 128)"), (128, 999, "Fast (over 128)"))
MOODS = {(False, False): "Calm and sad", (False, True): "Calm and happy", (True, False): "Loud and dark", (True, True): "Loud and happy"}


def split(tracks: list[Track], by: str, sounds: dict[str, dict], years: dict[str, int]) -> list[dict]:
    """[{"name", "tracks"}], biggest first, what doesn't fit anywhere last."""
    groups: dict[str, list[Track]] = defaultdict(list)
    left = "Everything else"
    if by == "artist":
        names: dict[str, Counter] = defaultdict(Counter)
        for t in tracks:
            names[_fold(t.artists[0]) if t.artists else ""][t.artists[0] if t.artists else ""] += 1
        for t in tracks:
            k = _fold(t.artists[0]) if t.artists else ""
            groups[names[k].most_common(1)[0][0] if k and sum(names[k].values()) >= 4 else left].append(t)
    elif by == "decade":
        for t in tracks:
            y = years.get(t.album_id or "") or years.get(song_key(t))
            groups[f"{y // 10 * 10}s" if y else left].append(t)
    elif by == "tempo":
        for t in tracks:
            b = (sounds.get(t.id) or {}).get("bpm")
            groups[next(n for a, z, n in TEMPO if a <= b < z) if b else left].append(t)
    elif by == "mood":
        known = [sounds[t.id] for t in tracks if t.id in sounds]
        mid = {k: sorted(s[k] for s in known)[len(known) // 2] for k in ("energy", "mood")} if known else {}
        for t in tracks:
            s = sounds.get(t.id)
            groups[MOODS[(s["energy"] >= mid["energy"], s["mood"] >= mid["mood"])] if s else left].append(t)
    else:
        raise ValueError("Split by artist, decade, mood or tempo")
    return [{"name": n, "tracks": ts} for n, ts in sorted(groups.items(), key=lambda g: (g[0] == left, -len(g[1])))]


# ---- a list of songs as text ----
_LEAD = re.compile(r"^\s*(?:[-*•–·>]+\s*|\(?\d{1,4}\s*[.):\]]\s*|\[\s?[xX ]?\]\s*)+")
_TAIL = re.compile(r"\s*(?:[\(\[](?:official|lyrics?|audio|video|hd|hq|4k|mv|visualizer|explicit)[^\)\]]*[\)\]]|[\(\[]?\b\d{1,2}:\d\d\b[\)\]]?)\s*$", re.I)


def read_list(text: str) -> list[tuple[str, str]]:
    """[(one side, the other side)] for each line: "Artist - Title", "Title by Artist", or just a name (other side "")."""
    out = []
    for line in text.splitlines()[:2000]:
        s = _LEAD.sub("", line).replace("**", "").replace("__", "").strip().strip("|").strip()
        while (cut := _TAIL.sub("", s)) != s:
            s = cut
        if len(s) < 2 or s.startswith(("#", "http://", "https://")) or not re.search(r"\w", s):
            continue
        if m := re.match(r'^["“”\'‘](.+?)["“”\'’]\s*(?:[-–—,|]|by\b)\s*(.+)$', s, re.I):  # "Title" by Artist: no doubt which is which
            out.append((f"\0{m[2].strip()}", m[1].strip()))
        elif m := re.match(r"^(.+?)\s+by\s+(.+)$", s) if " - " not in s and " – " not in s else None:
            out.append((f"\0{m[2].strip()}", m[1].strip()))
        elif m := re.match(r"^(.+?)\s*(?:\s[-–—|]+\s|\t|;\s*)\s*(.+)$", s):
            out.append((m[1].strip(' "“”'), m[2].strip(' "“”')))
        else:
            out.append((s.strip(' "“”'), ""))
    return list(dict.fromkeys(out))


async def which_way(rows: list[tuple[str, str]], find) -> list[tuple[str, str]]:
    """[(title, artist)]. A list says "Artist - Title" or "Title - Artist" all the way down, so a few songs tell which."""
    pairs = [r for r in rows if r[1] and not r[0].startswith("\0")]
    first = second = 0
    for a, b in random.Random(len(rows)).sample(pairs, min(3, len(pairs))):
        first += bool(await find(b, a))
        if not first:
            second += bool(await find(a, b))
    flip = second > first
    return [(b, a[1:]) if a.startswith("\0") else (a, "") if not b else (a, b) if flip else (b, a) for a, b in rows]


# ---- a spreadsheet of everything ----
def _safe(v) -> str:
    s = "" if v is None else str(v)
    return f"'{s}" if s[:1] in "=+@\t" or re.match(r"^-[\d(]", s) else s  # a title is never a formula


def spreadsheet(rows: list[dict], names: dict[str, str], notes: dict[str, str]) -> str:
    """CSV of every song in smart.rows' shape. Opens in Excel, Google Sheets and Numbers."""
    day = lambda at: datetime.fromtimestamp(at).strftime("%Y-%m-%d") if at and at > 1 else ""  # noqa: E731
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Title", "Artists", "Album", "Length", "Liked on", "In your library since", "Playlists", "Plays", "First played", "Last played", "Stars", "Tags", "Note", "Downloaded", "From", "Link"])
    for x in sorted(rows, key=lambda x: (_fold((x["track"].get("artists") or [""])[0]), _fold(x["track"].get("title") or ""))):
        t = x["track"]
        s = int(t.get("duration") or 0)
        w.writerow([_safe(v) for v in (t.get("title"), ", ".join(t.get("artists") or []), t.get("album"), f"{s // 60}:{s % 60:02}" if s else "", day(x["liked"]), day(x["got"]),
                    ", ".join(sorted(names[p] for p in x["lists"] if p in names)), x["plays"], day(x["first"]), day(x["last"]), x["stars"], ", ".join(sorted(x["tags"])),
                    notes.get(t["id"]), "yes" if x["saved"] else "", t.get("source"), t.get("url"))])
    return "\ufeff" + out.getvalue()  # the mark tells Excel it's UTF-8


# ---- music that lasts exactly this long ----
def fit(tracks: list[Track], seconds: float, lasts=lambda t: t.duration or 0) -> list[Track]:
    """Songs that together last as close to `seconds` as they can, never longer."""
    pool = [(t, round(lasts(t))) for t in {t.id: t for t in tracks}.values() if 45 <= lasts(t) <= max(600, seconds / 3)]
    random.shuffle(pool)
    picked, left = [], round(seconds)
    while pool and left > 1500 and pool[-1][1] <= left - 900:  # the first stretch can be anything
        t, d = pool.pop()
        picked.append(t)
        left -= d
    pool = [x for x in pool[-80:] if x[1] <= left]
    reach: dict[int, tuple[int, int] | None] = {0: None}  # total -> (total before, song)
    for i, (_, d) in enumerate(pool):
        for total in sorted(reach, reverse=True):
            if (to := total + d) <= left and to not in reach:
                reach[to] = (total, i)
        if left in reach:
            break
    at = max(reach)
    tail = []
    while reach[at]:
        at, i = reach[at]
        tail.append(pool[i][0])
    return picked + tail
