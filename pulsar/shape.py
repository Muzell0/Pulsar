"""How your library is put together: headings inside a playlist, playlists inside playlists, songs whose details you
corrected, the genre of everything, and which playlist a song belongs in."""
from __future__ import annotations

import json
import re
import uuid
from collections import Counter, defaultdict

from .db import _fold, song_key
from .keep import picture_kind
from .models import Track


# ---- playlists inside playlists ----
def children(db, pid: str) -> list[str]:
    with db.conn() as c:
        return [r[0] for r in c.execute("SELECT n.child FROM playlist_inside n JOIN playlists p ON p.id = n.child WHERE n.parent = ? ORDER BY n.pos", (pid,))]


def set_children(db, pid: str, ids: list[str]) -> list[str]:
    """Puts these inside it. Returns what was inside before."""
    before, ids = children(db, pid), [i for i in dict.fromkeys(ids) if i != pid]
    with db.conn() as c:
        for i in ids:
            if not c.execute("SELECT 1 FROM playlists WHERE id = ?", (i,)).fetchone():
                raise KeyError(i)
            if c.execute("SELECT 1 FROM playlist_tree WHERE root = ? AND id = ?", (i, pid)).fetchone():
                raise ValueError("That playlist already has this one inside it")
        c.execute("DELETE FROM playlist_inside WHERE parent = ?", (pid,))
        c.executemany("INSERT INTO playlist_inside VALUES (?, ?, ?)", [(pid, i, n) for n, i in enumerate(ids)])
    return before


def inside(db, pid: str) -> list[dict]:
    """Each playlist inside this one, with all of its songs. A song that already came by isn't repeated."""
    seen_lists, out = {pid}, []

    def songs(i: str) -> list[dict]:
        if i in seen_lists or not (p := db.playlist(i)):
            return []
        seen_lists.add(i)
        got = [{"track": t, "list": i, "index": n} for n, t in enumerate(p["tracks"])]
        for c in children(db, i):
            got += songs(c)
        return got
    have = {t.id for t in (db.playlist(pid) or {"tracks": []})["tracks"]}
    for i in children(db, pid):
        p = db.playlist(i)
        rows = []
        for r in songs(i):
            if r["track"].id not in have:
                have.add(r["track"].id)
                rows.append(r)
        out.append({"id": i, "name": p["name"], "songs": rows})
    return out


def whole(db, pid: str) -> dict | None:
    """A playlist with everything inside it, for playing."""
    p = db.playlist(pid)
    if p:
        p["tracks"] = p["tracks"] + [r["track"] for x in inside(db, pid) for r in x["songs"]]
    return p


# ---- headings in a playlist ----
class Sections:
    """{playlist: {"list": [{"id", "name", "folded"}], "of": {track id: section id}}}. A song without one is in the section above it."""

    def __init__(self, past):
        self.past = past

    def _all(self) -> dict:
        return self.past.get("sections", {})

    def raw(self, pid: str) -> dict:
        return self._all().get(pid) or {"list": [], "of": {}}

    def put(self, pid: str, s: dict) -> None:
        d = self._all()
        used = set(s["of"].values())
        s = {"list": [x for x in s["list"] if x["id"] in used], "of": s["of"]}
        d.pop(pid, None)
        if s["list"]:
            d[pid] = s
        self.past.put("sections", d)

    @staticmethod
    def runs(ids: list[str], s: dict) -> list[dict]:
        """[{"id", "name", "folded", "start", "count"}], and one without an id for songs before the first heading."""
        by, out, now = {x["id"]: x for x in s["list"]}, [], None
        for i, tid in enumerate(ids):
            sid = s["of"].get(tid, now)
            sid = sid if sid in by else now
            if not out or sid != now:
                out.append({"id": sid, "name": by[sid]["name"] if sid else "", "folded": bool(sid and by[sid].get("folded")), "start": i, "count": 0})
            out[-1]["count"] += 1
            now = sid
        return out

    def _spelled(self, pid: str, ids: list[str]) -> tuple[dict, list[dict]]:
        """The same sections with every song named in one."""
        s = self.raw(pid)
        runs = self.runs(ids, s)
        return {"list": s["list"], "of": {tid: r["id"] for r in runs if r["id"] for tid in ids[r["start"]:r["start"] + r["count"]]}}, runs

    def add(self, pid: str, ids: list[str], index: int, name: str) -> str:
        s, runs = self._spelled(pid, ids)
        run = next(r for r in runs if r["start"] <= index < r["start"] + r["count"])
        sid = uuid.uuid4().hex[:8]
        for tid in ids[index:run["start"] + run["count"]]:
            s["of"][tid] = sid
        self.put(pid, {"list": [*s["list"], {"id": sid, "name": name, "folded": False}], "of": s["of"]})
        return sid

    def change(self, pid: str, sid: str, **new) -> None:
        s = self.raw(pid)
        for x in s["list"]:
            if x["id"] == sid:
                x.update(new)
        self.put(pid, s)

    def drop(self, pid: str, ids: list[str], sid: str) -> dict:
        """Takes the heading away; its songs join the ones above. Returns how it was."""
        before = json.loads(json.dumps(self.raw(pid)))
        s, runs = self._spelled(pid, ids)
        above = None
        for r in runs:
            if r["id"] == sid:
                for tid in ids[r["start"]:r["start"] + r["count"]]:
                    s["of"].pop(tid, None)
                    if above:
                        s["of"][tid] = above
            else:
                above = r["id"]
        self.put(pid, s)
        return before

    def order(self, pid: str, ids: list[str], sid: str, by: int) -> list[int] | None:
        """The songs in their new order (as places in the old one) when a section moves up or down."""
        s, runs = self._spelled(pid, ids)
        at = next((i for i, r in enumerate(runs) if r["id"] == sid), None)
        to = at + by if at is not None else None
        if to is None or not 0 <= to < len(runs) or runs[to]["id"] is None:
            return None
        self.put(pid, s)
        runs[at], runs[to] = runs[to], runs[at]
        return [i for r in runs for i in range(r["start"], r["start"] + r["count"])]

    def moved(self, pid: str, ids: list[str], dst: int) -> None:
        """A song landed at dst: it joins the song it was dropped in front of, or the last one."""
        s = self.raw(pid)
        if not s["list"]:
            return
        rest = [t for i, t in enumerate(ids) if i != dst]
        runs = self.runs(rest, s)
        near = min(dst, len(rest) - 1)
        sid = next((r["id"] for r in runs if r["start"] <= near < r["start"] + r["count"]), None)
        s["of"].pop(ids[dst], None)
        if sid:
            s["of"][ids[dst]] = sid
        elif dst == 0 and runs and runs[0]["id"]:
            s["of"][ids[dst]] = runs[0]["id"]
        self.put(pid, s)


# ---- details you corrected ----
TABLES = (("likes", "id"), ("playlist_items", "track_id"), ("history", "id"), ("downloads", "id"), ("offline_picks", "id"), ("song_extras", "track_id"), ("song_tags", "track_id"))
PARTS = ("title", "artists", "album", "cover")


class Fixes:
    """{track id: {"title", "artists", "album", "cover", "year", "genre": what you typed, "was": how it came}}"""

    def __init__(self, past, player):
        self.past, self.player = past, player
        self._kept: tuple | None = None

    def all(self) -> dict:
        db = self.past.db()
        if not self._kept or self._kept[0] is not db:
            self._kept = (db, self.past.get("fixes", {}))
        return self._kept[1]

    def apply(self, d: dict) -> dict:
        if f := self.all().get(d.get("id")):
            d.update({k: f[k] for k in PARTS if k in f})
            d["fixed"] = True
        return d

    def years(self) -> dict[str, int]:
        return {k: f["year"] for k, f in self.all().items() if f.get("year")}

    def set(self, track: Track, new: dict | None) -> dict | None:
        """new: the details as they should be. None: how the song came. Returns the fix from before."""
        fixes = dict(self.all())
        before = fixes.get(track.id)
        was = (before or {}).get("was") or {k: getattr(track, k) for k in PARTS}
        new = {k: v for k, v in (new or {}).items() if v not in (None, "", []) and (k not in PARTS or v != was[k])}
        if new:
            fixes[track.id] = {**new, "was": was}
        else:
            fixes.pop(track.id, None)
        self.past.put("fixes", fixes)
        self._kept = None
        shown = {**was, **{k: v for k, v in new.items() if k in PARTS}}
        old, now = song_key({**was, **{k: (before or {}).get(k, was[k]) for k in PARTS}}), song_key(shown)
        with self.past.db().conn() as c:
            for table, col in TABLES:
                for r in c.execute(f"SELECT DISTINCT track FROM {table} WHERE {col} = ?", (track.id,)).fetchall():
                    c.execute(f"UPDATE {table} SET track = ? WHERE {col} = ? AND track = ?", (json.dumps({**json.loads(r["track"]), **shown}), track.id, r["track"]))
            for r in c.execute("SELECT spotify_key, track FROM spotify_matches WHERE json_extract(track, '$.id') = ?", (track.id,)).fetchall():
                c.execute("UPDATE spotify_matches SET track = ? WHERE spotify_key = ?", (json.dumps({**json.loads(r["track"]), **shown}), r["spotify_key"]))
        if old != now:  # what you heard of it in other apps comes along
            names = {k: v for k, v in self.past.get("renamed", {}).items() if v != old and k != now}
            first = song_key(was)
            self.past.put("renamed", {**names, first: now} if first != now else names)
        self.past.forget_kept()
        for t in self.player.queue:
            if t.id == track.id:
                for k, v in shown.items():
                    setattr(t, k, v)
        return before


def write_file(path: str, d: dict, cover: bytes | None = None) -> list[str]:
    """The same details, inside your own file. Returns which ones are in it now."""
    from mutagen import File
    f = File(path, easy=True)
    if f is None:
        raise ValueError("Pulsar can't write details into that kind of file")
    if f.tags is None:
        f.add_tags()
    wrote = []
    for key, v in (("title", d.get("title")), ("artist", d.get("artists")), ("album", d.get("album")), ("date", d.get("year") and str(d["year"])), ("genre", d.get("genre"))):
        if v:
            f[key] = v
            wrote.append({"date": "year"}.get(key, key))
    f.save()
    if cover and _write_cover(path, cover):
        wrote.append("cover")
    return wrote


def _write_cover(path: str, data: bytes) -> bool:
    """The picture, where players look for it. Only JPG and PNG: the others don't show up everywhere."""
    from mutagen.flac import FLAC, Picture
    from mutagen.id3 import APIC, ID3
    from mutagen.mp4 import MP4, MP4Cover
    kind, ext = picture_kind(data), path.rsplit(".", 1)[-1].lower()
    if kind in ("webp", "gif"):
        try:
            import io

            from PIL import Image
            out = io.BytesIO()
            Image.open(io.BytesIO(data)).convert("RGB").save(out, "JPEG", quality=92)
            data, kind = out.getvalue(), "jpg"
        except Exception:
            return False
    if not kind or ext not in ("mp3", "flac", "m4a", "m4b"):
        return False
    mime = "image/png" if kind == "png" else "image/jpeg"
    if ext == "mp3":
        tags = ID3(path)
        tags.delall("APIC")
        tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=data))
        tags.save(path)
    elif ext == "flac":
        f = FLAC(path)
        f.clear_pictures()
        pic = Picture()
        pic.data, pic.mime, pic.type = data, mime, 3
        f.add_picture(pic)
        f.save()
    else:
        f = MP4(path)
        f["covr"] = [MP4Cover(data, MP4Cover.FORMAT_PNG if kind == "png" else MP4Cover.FORMAT_JPEG)]
        f.save()
    return True


# ---- genres ----
# What MusicBrainz's many tags come down to. The first match wins, so narrow ones go first.
FAMILIES = [
    ("K-Pop", r"k-?pop|korean"), ("J-Pop", r"j-?pop|j-?rock|anime|city pop|vocaloid"), ("Drill and Trap", r"\btrap\b|drill|phonk"), ("Lo-fi", r"lo-?fi|chillhop"),
    ("Hip-Hop", r"hip[ -]?hop|\brap\b|boom bap|grime"), ("R&B", r"r&b|r ?and ?b|rnb"), ("Soul and Funk", r"soul|funk|motown|disco"),
    ("Drum and Bass", r"drum (?:and|&|n) bass|jungle|breakbeat|dubstep|bass music"), ("House and Techno", r"house|techno|trance|garage(?! rock)|edm|rave|hardstyle"),
    ("Electronic", r"electro|synth|idm|downtempo|trip[ -]?hop|chillout|chillwave|vaporwave|dance"), ("Ambient", r"ambient|drone|new age|meditation"),
    ("Metal", r"metal|djent|grindcore|deathcore"), ("Punk", r"punk|emo\b|hardcore|ska"), ("Shoegaze and Dream Pop", r"shoegaze|dream pop|slowcore"),
    ("Indie", r"indie|bedroom"), ("Alternative", r"alternative|grunge|post-rock|art rock|britpop|new wave"), ("Folk", r"folk|singer[ -]?songwriter|acoustic|americana|bluegrass"),
    ("Country", r"country|honky"), ("Reggae", r"reggae|dancehall|\bdub\b"), ("Latin", r"latin|reggaeton|salsa|bachata|cumbia|bossa|samba|corrido|sertanejo|mpb"),
    ("Afrobeats", r"afro|amapiano|highlife"), ("Blues", r"blues"), ("Jazz", r"jazz|swing|bebop"), ("Classical", r"classical|baroque|orchestr|opera|romantic era|piano"),
    ("Soundtrack", r"soundtrack|score|musical|video game"), ("Gospel", r"gospel|christian|worship"), ("Rock", r"rock"), ("Pop", r"pop|ballad"),
]
_FAMILIES = [(name, re.compile(rx, re.I)) for name, rx in FAMILIES]


NO_GENRE = {"other", "unknown", "none", "misc", "miscellaneous", "genre", "music", "unclassifiable"}


def family(tag: str) -> str | None:
    return next((name for name, rx in _FAMILIES if rx.search(tag)), None)


def genres_from(tags: list[dict]) -> list[str]:
    """An artist's genres, most agreed on first, from MusicBrainz's tags."""
    votes: Counter = Counter()
    for t in tags or []:
        n = int(t.get("count") or 0)
        if n > 0 and (g := family(str(t.get("name") or ""))):
            votes[g] += n
    top = votes.most_common(3)
    return [g for g, n in top if n * 3 >= top[0][1]]


def own_genres(db) -> dict[str, list[str]]:
    """{song: its genres}, from the tags in your own files. They count for every copy of that song."""
    out = {}
    for t, words in db.local_genres():
        names = [w for x in re.split(r"[;,\0]|\s/\s", words) if (w := x.strip()) and w.casefold() not in NO_GENRE]
        if got := list(dict.fromkeys(family(w) or w[:60] for w in names))[:3]:
            out[song_key(t)] = got
    return out


def genre_of(track: dict, artists: dict[str, list[str]], fixes: dict, own: dict[str, list[str]] | None = None) -> list[str]:
    """What you typed, else what your own file says, else what its artist plays (MusicBrainz)."""
    if g := (fixes.get(track.get("id")) or {}).get("genre"):
        return [g]
    if own and (got := own.get(song_key(track))):
        return got
    for a in (track.get("artists") or [])[:2]:
        if got := artists.get(_fold(a)):
            return got
    return []


def by_genre(songs: list[dict], artists: dict, fixes: dict, plays: Counter, own: dict | None = None) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for t in songs:
        for g in genre_of(t, artists, fixes, own)[:2]:
            out[g].append(t)
    for g in out:
        out[g].sort(key=lambda t: -plays[song_key(t)])
    return dict(sorted(out.items(), key=lambda x: -len(x[1])))


# ---- which playlist a song belongs in ----
def fits(track: dict, lists: list[dict], sounds: dict, artists: dict, fixes: dict, count: int = 3, own: dict | None = None) -> list[dict]:
    """The playlists this song is most at home in. lists: [{"id", "name", "tracks": [dict]}]"""
    lead = {_fold(a) for a in track.get("artists") or []}
    mine, heard, out = set(genre_of(track, artists, fixes, own)), sounds.get(track["id"]), []
    for p in lists:
        n = len(p["tracks"])
        if n < 4 or any(t["id"] == track["id"] or song_key(t) == song_key(track) for t in p["tracks"]):
            continue
        by = sum(1 for t in p["tracks"] if lead & {_fold(a) for a in t.get("artists") or []})
        score = 2.2 * min(1, by / n * 5) + (0.4 if by else 0)
        same = Counter(g for t in p["tracks"] for g in genre_of(t, artists, fixes, own))
        if mine and same:
            score += 1.4 * max(same[g] for g in mine) / n
        near = [s for t in p["tracks"] if (s := sounds.get(t["id"]))]
        if heard and len(near) >= 4:
            mid = {k: sum(s[k] for s in near) / len(near) for k in ("energy", "mood")}
            wide = {k: (sum((s[k] - mid[k]) ** 2 for s in near) / len(near)) ** 0.5 for k in mid}
            off = sum(abs(heard[k] - mid[k]) / max(0.08, wide[k]) for k in mid) / 2
            score += 1.2 * max(0.0, 1 - off / 2) * min(1.0, 0.18 / max(0.05, sum(wide.values()) / 2))  # a playlist with one mood says more
        if score >= 0.7:
            out.append({"id": p["id"], "name": p["name"], "score": round(score, 2), "why": f"{by} by {track['artists'][0]}" if by and track.get("artists") else next((g for g in mine if same[g] * 3 >= n), "Sounds alike")})
    return sorted(out, key=lambda x: -x["score"])[:count]
