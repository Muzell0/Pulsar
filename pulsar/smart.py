"""Smart playlists: rules that fill themselves. What's in one is worked out each time you open it."""
from __future__ import annotations

import json
import random
import time
import uuid
from datetime import datetime

from .db import _fold, song_key
from .models import Track
from .shape import genre_of, own_genres

DAY = 86400
# field: (what it's called, its choices [(op, words)], what you fill in). The page draws itself from this.
FIELDS = {
    "liked": ("Liked Songs", [("is", "is in"), ("not", "isn't in")], None),
    "liked_year": ("Year you liked it", [("is", "is"), ("before", "is before"), ("after", "is after")], "year"),
    "got": ("You got it", [("in", "in the last"), ("out", "more than")], "days"),
    "plays": ("Times played", [("over", "is more than"), ("under", "is less than")], "number"),
    "played": ("Last played", [("in", "in the last"), ("out", "not in the last")], "days"),
    "first": ("First played", [("in", "in the last"), ("out", "more than")], "days"),
    "stars": ("Stars", [("over", "at least"), ("under", "at most")], "stars"),
    "tag": ("Tag", [("is", "is"), ("not", "isn't")], "tag"),
    "artist": ("Artist", [("is", "is"), ("not", "isn't"), ("has", "has the words")], "text"),
    "title": ("Title", [("has", "has the words"), ("not", "doesn't have the words")], "text"),
    "genre": ("Genre", [("is", "is"), ("not", "isn't")], "genre"),
    "list": ("Playlist", [("is", "is in"), ("not", "isn't in")], "playlist"),
    "minutes": ("Length", [("over", "is more than"), ("under", "is less than")], "minutes"),
    "source": ("From", [("is", "is"), ("not", "isn't")], "source"),
    "saved": ("Downloaded", [("is", "is"), ("not", "isn't")], None),
}
SORTS = {"plays": "Most played", "least": "Least played", "newest": "Newest first", "oldest": "Longest not played", "title": "Title", "random": "Shuffled each day"}


class BadRules(ValueError):
    pass


def check(d: dict) -> dict:
    """The same rules, cleaned. BadRules says what's wrong."""
    rules = []
    for r in d.get("rules") or []:
        if not (isinstance(r, list) and len(r) == 3 and r[0] in FIELDS and r[1] in dict(FIELDS[r[0]][1])):
            raise BadRules("One of the rules isn't something Pulsar knows")
        field, op, v = r
        name, _, kind = FIELDS[field]
        if kind in ("days", "number", "minutes", "stars", "year"):
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise BadRules(f"{name} needs a number")
            if not 0 <= v <= 100000:
                raise BadRules(f"{name}: that number is too big")
            v = int(v) if v == int(v) else v
        elif kind:
            v = str(v or "").strip()[:200]
            if not v:
                raise BadRules(f"{name} is empty")
        else:
            v = None
        rules.append([field, op, v])
    if not rules:
        raise BadRules("Add at least one rule")
    limit = d.get("limit")
    return {"all": bool(d.get("all", True)), "rules": rules[:20], "sort": d.get("sort") if d.get("sort") in SORTS else "plays",
            "limit": max(1, min(2000, int(limit))) if limit else None}


def rows(db, past, songs) -> list[dict]:
    """Every song you have or ever played in Pulsar, also the ones in your music folders you never touched,
    with everything the rules can ask."""
    out: dict[str, dict] = {}

    def row(track: dict, k: str = "") -> dict:
        k = k or song_key(track)
        if k not in out:
            out[k] = {"track": track, "liked": None, "got": None, "lists": set(), "plays": 0, "first": None, "last": None, "stars": None, "tags": set(), "genres": set(), "saved": False}
        return out[k]
    with db.conn() as c:
        for r in c.execute("SELECT playlist_id, track, added_at FROM playlist_items"):
            x = row(json.loads(r["track"]))
            x["lists"].add(r["playlist_id"])
            if r["added_at"]:
                x["got"] = min(r["added_at"], x["got"] or r["added_at"])
        for r in c.execute("SELECT track, liked_at FROM likes"):
            x = row(json.loads(r["track"]))
            x["track"] = json.loads(r["track"])  # the copy you liked
            x["liked"] = r["liked_at"] or 1
            x["got"] = min(x["liked"], x["got"] or x["liked"])
        for r in c.execute("SELECT track FROM history GROUP BY id"):
            row(json.loads(r["track"]))
    for t in db.local_tracks(limit=-1):
        same = out.get(song_key(t))  # files without tags may share a name, like "Track 01"
        row(t.model_dump(), t.id if same and not t.artists and same["track"]["id"] != t.id else "")
    for p in past.plays():
        if x := out.get(p.key):
            x["plays"] += 1
            x["first"] = x["first"] or p.at
            x["last"] = p.at
    marks, saved = songs.all(), db.downloaded_ids()
    known, fixes = past.get("artist_genres", {}), past.get("fixes", {})
    own = own_genres(db)
    for x in out.values():
        x["genres"] = {g.casefold() for g in genre_of(x["track"], known, fixes, own)}
        m = marks.get(x["track"]["id"]) or {}
        x["stars"], x["tags"], x["saved"] = m.get("stars"), {t.casefold() for t in m.get("tags") or []}, x["track"]["id"] in saved
    return list(out.values())


def fits(x: dict, rule: list, now: float) -> bool:
    f, op, v = rule
    t = x["track"]
    if f in ("liked", "saved"):
        return bool(x[f]) == (op == "is")
    if f == "liked_year":
        y = datetime.fromtimestamp(x["liked"]).year if x["liked"] else None
        return y is not None and {"is": y == v, "before": y < v, "after": y > v}[op]
    if f in ("got", "first", "played"):
        at = x["last" if f == "played" else f]
        if at is None:
            return f == "played" and op == "out"  # never played isn't played this month either
        return (now - at <= v * DAY) == (op == "in")
    if f in ("plays", "stars", "minutes"):
        n = (t.get("duration") or 0) / 60 if f == "minutes" else x[f]
        if n is None or (f == "minutes" and not n):
            return False
        same = f == "stars"
        return n > v or (same and n == v) if op == "over" else n < v or (same and n == v)
    if f == "tag":
        return (v.casefold() in x["tags"]) == (op == "is")
    if f == "genre":
        return (v.casefold() in x["genres"]) == (op == "is")
    if f == "list":
        return (v in x["lists"]) == (op == "is")
    if f == "source":
        return (t.get("source") == v) == (op == "is")
    if f == "artist" and op != "has":
        return (_fold(v) in {_fold(a) for a in t.get("artists") or []}) == (op == "is")
    text = _fold(t.get("title") or "" if f == "title" else " ".join(t.get("artists") or []))
    return all(w in text for w in _fold(v).split()) == (op == "has")


def fill(all_rows: list[dict], d: dict, now: float | None = None) -> list[dict]:
    now = now or time.time()
    how = all if d["all"] else any
    got = [x for x in all_rows if how(fits(x, r, now) for r in d["rules"])]
    if d["sort"] == "random":
        random.Random(int(now // DAY)).shuffle(got)
    else:
        got.sort(key={"plays": lambda x: (-x["plays"], -(x["last"] or 0)), "least": lambda x: (x["plays"], x["last"] or 0),
                      "newest": lambda x: -(x["got"] or x["first"] or 0), "oldest": lambda x: x["last"] or 0,
                      "title": lambda x: _fold(x["track"].get("title") or "")}[d["sort"]])
    return got[:d["limit"]] if d["limit"] else got


class Smart:
    def __init__(self, db_getter, past, songs):
        self.db, self.past, self.songs = db_getter, past, songs

    def all(self) -> list[dict]:
        with self.db().conn() as c:
            return [{"id": r["id"], "name": r["name"], "made_at": r["made_at"]} for r in c.execute("SELECT * FROM smart_lists ORDER BY made_at")]

    def get(self, sid: str) -> dict:
        with self.db().conn() as c:
            r = c.execute("SELECT * FROM smart_lists WHERE id = ?", (sid,)).fetchone()
        if not r:
            raise KeyError(sid)
        return {"id": r["id"], "name": r["name"], "rules": json.loads(r["rules"])}

    def tracks(self, rules: dict) -> list[dict]:
        return [{**x["track"], "plays": x["plays"]} for x in fill(rows(self.db(), self.past, self.songs), rules)]

    def save(self, sid: str | None, name: str, rules: dict) -> str:
        rules = check(rules)
        with self.db().conn() as c:
            if sid:
                if not c.execute("UPDATE smart_lists SET name = ?, rules = ? WHERE id = ?", (name, json.dumps(rules), sid)).rowcount:
                    raise KeyError(sid)
            else:
                sid = uuid.uuid4().hex[:12]
                c.execute("INSERT INTO smart_lists VALUES (?, ?, ?, ?)", (sid, name, json.dumps(rules), time.time()))
        return sid

    def delete(self, sid: str):
        x = self.get(sid)
        with self.db().conn() as c:
            r = tuple(c.execute("SELECT * FROM smart_lists WHERE id = ?", (sid,)).fetchone())
            c.execute("DELETE FROM smart_lists WHERE id = ?", (sid,))
            c.execute("DELETE FROM library_meta WHERE item = ?", (f"smart:{sid}",))

        def undo():
            with self.db().conn() as c:
                c.execute("INSERT OR IGNORE INTO smart_lists VALUES (?, ?, ?, ?)", r)
        return x["name"], undo


def compare(a: list[Track], b: list[Track]) -> dict:
    """What two playlists share, and what's only in one."""
    ka, kb = {song_key(t): t for t in reversed(a)}, {song_key(t): t for t in reversed(b)}
    one = lambda src, other, want: list({song_key(t): t for t in reversed(src) if (song_key(t) in other) == want}.values())[::-1]  # noqa: E731
    return {"both": one(a, kb, True), "only_a": one(a, kb, False), "only_b": one(b, ka, False)}
