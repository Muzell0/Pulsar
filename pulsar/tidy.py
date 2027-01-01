"""Keeping your library healthy: the same song saved twice, songs YouTube took down, a better copy of a
song, and another copy to play when YouTube won't give one up.

Swapping one copy of a song for another keeps its place, its date and what you wrote about it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import defaultdict

from .db import song_key
from .importers import SearchFailed, Wanted, _norm, acceptable, match, score
from .keep import _items, _put_items, remember
from .models import Track

log = logging.getLogger("pulsar.tidy")

GONE = re.compile(r"video (?:is |has been |is no longer )?(?:unavailable|removed|private|not available)|private video|been terminated|no longer available|"
                  r"not (?:made this video )?available in your country|removed by the uploader|account associated with this video|not available$", re.I)
NOT_GONE = re.compile(r"try again|not a bot|sign in|internet|rate|timed? ?out", re.I)
OEMBED = "https://www.youtube.com/oembed"
AT_ONCE = 4


def is_gone(words: str) -> bool:
    """YouTube says this song isn't there anymore, not that something is wrong right now."""
    return bool(GONE.search(words)) and not NOT_GONE.search(words)


def alike(want: Wanted, t: Track) -> bool:
    """The same song, also when an uploader put the artist in the title."""
    if acceptable(want, t):
        return True
    title, artist = _norm(want.title), _norm((want.artists or [""])[0])
    has = f" {_norm(t.title)} "
    return bool(title and artist and f" {title} " in has and f" {artist} " in has and want.duration and t.duration
                and abs(want.duration - t.duration) <= 6 and acceptable(want, Track(**{**t.model_dump(), "title": want.title, "artists": want.artists})))


def wanted(t: Track) -> Wanted:
    return Wanted(t.title, list(t.artists), t.album, t.duration)


# ---- one copy in place of others -----------------------------------------------------------
def swap(db, pairs: list[tuple[set[str], Track]], once: bool = False):
    """Everywhere you have one of the old copies, have the new one. once: a playlist that ends up with the
    song twice keeps the first. Returns (how many places changed, a way to undo it)."""
    before: dict[str, list[dict]] = {}
    after: dict[str, list[dict]] = {}
    new_of = {o: t for old, t in pairs for o in old if o != t.id}
    news = {t.id for _, t in pairs}
    saved: dict[str, list] = {"matches": [], "likes": [], "extras": [], "tags": []}
    places = 0

    def put(c, row: dict) -> None:
        c.execute(f"INSERT OR REPLACE INTO song_extras ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    with db.conn() as c:
        marks, look = ",".join("?" * len(new_of)), [*new_of, *(news if once else ())]
        synced = {r["id"] for r in c.execute("SELECT id FROM playlists WHERE origin = 'spotify-sync'")}
        for (pid,) in c.execute(f"SELECT DISTINCT playlist_id FROM playlist_items WHERE track_id IN ({','.join('?' * len(look))})", look).fetchall():
            rows, out, seen = _items(c, pid), [], set()
            for r in rows:
                if t := new_of.get(r["track_id"]):
                    r = {**r, "track_id": t.id, "track": t.model_dump_json()}
                    places += 1
                if once and pid not in synced and r["track_id"] in news:
                    if r["track_id"] in seen:
                        continue
                    seen.add(r["track_id"])
                out.append(r)
            remember(c, pid)
            before[pid], after[pid] = rows, out
            _put_items(c, pid, out)
            c.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (time.time(), pid))
        for r in c.execute("SELECT spotify_key, track FROM spotify_matches WHERE track IS NOT NULL").fetchall():
            if t := new_of.get(json.loads(r["track"]).get("id")):  # so the next Spotify sync doesn't bring the old copy back
                saved["matches"].append((r["track"], r["spotify_key"]))
                c.execute("UPDATE spotify_matches SET track = ? WHERE spotify_key = ?", (t.model_dump_json(), r["spotify_key"]))
        for r in c.execute(f"SELECT spotify_key, track_id FROM spotify_likes WHERE track_id IN ({marks})", list(new_of)).fetchall():
            saved["likes"].append((r["track_id"], r["spotify_key"]))
            c.execute("UPDATE spotify_likes SET track_id = ? WHERE spotify_key = ?", (new_of[r["track_id"]].id, r["spotify_key"]))
        mine = lambda i: (lambda r: dict(r) if r else None)(c.execute("SELECT * FROM song_extras WHERE track_id = ?", (i,)).fetchone())  # noqa: E731
        for old, new in new_of.items():
            if not (r := mine(old)):
                continue
            has = mine(new.id)
            saved["extras"] += [(old, r, None), (new.id, has, None)]
            e = {**has} if has else {**r, "track_id": new.id, "track": new.model_dump_json(), "start_at": None, "end_at": None, "note": None, "noted_at": None}
            notes = [n for x in (has, r) if x and (n := x["note"])]  # where it starts and ends is about that copy: it doesn't come along
            e |= {"stars": e["stars"] or r["stars"], "note": "\n\n".join(dict.fromkeys(notes)) or None,
                  "noted_at": min((x["noted_at"] for x in (has, r) if x and x["noted_at"]), default=None)}
            c.execute("DELETE FROM song_extras WHERE track_id IN (?, ?)", (old, new.id))
            if e["stars"] or e["note"] or e["start_at"] or e["end_at"]:
                put(c, e)
            saved["extras"][-1] = (new.id, has, mine(new.id))
        for r in c.execute(f"SELECT tag, track_id, track, added_at FROM song_tags WHERE track_id IN ({marks})", list(new_of)).fetchall():
            t = new_of[r["track_id"]]
            fresh = c.execute("INSERT OR IGNORE INTO song_tags (tag, track_id, track, added_at) VALUES (?, ?, ?, ?)", (r["tag"], t.id, t.model_dump_json(), r["added_at"])).rowcount
            c.execute("DELETE FROM song_tags WHERE tag = ? AND track_id = ?", (r["tag"], r["track_id"]))
            saved["tags"].append((tuple(r), t.id if fresh else None))
    unliked, added = [], []
    dates = db.liked_dates()
    for old, t in pairs:
        mine = [o for o in old if o in dates and o != t.id]
        if not mine:
            continue
        for o in mine:
            unliked += db.unlike(o)
        places += len(mine)
        when = min([dates[o] for o in mine] + ([dates[t.id]] if t.id in dates else []))
        added.append((t.id, dates.get(t.id)))
        db.like(t, when)

    def undo() -> None:
        with db.conn() as c:
            for pid, rows in before.items():
                if _items(c, pid) == after[pid]:  # you changed it since: it stays as you have it
                    _put_items(c, pid, rows)
                    c.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (time.time(), pid))
            c.executemany("UPDATE spotify_matches SET track = ? WHERE spotify_key = ?", saved["matches"])
            c.executemany("UPDATE spotify_likes SET track_id = ? WHERE spotify_key = ?", saved["likes"])
            for i, was, left in reversed(saved["extras"]):
                now = c.execute("SELECT * FROM song_extras WHERE track_id = ?", (i,)).fetchone()
                if (dict(now) if now else None) == left:  # you wrote something else since: that stays
                    c.execute("DELETE FROM song_extras WHERE track_id = ?", (i,))
                    if was:
                        put(c, was)
            for row, new in saved["tags"]:
                c.execute("INSERT OR IGNORE INTO song_tags (tag, track_id, track, added_at) VALUES (?, ?, ?, ?)", row)
                if new:
                    c.execute("DELETE FROM song_tags WHERE tag = ? AND track_id = ?", (row[0], new))
        for tid, at in added:
            if at is None:
                db.unlike(tid)
            else:
                with db.conn() as c:
                    c.execute("UPDATE likes SET liked_at = ? WHERE id = ?", (at, tid))
        db.restore_likes(unliked)
    return places, undo


# ---- the same song more than once ----------------------------------------------------------
def duplicates(db, keep: set[str]) -> list[dict]:
    """[{key, copies: [{track, places: [{id, name, synced}], liked}], twice: [playlist name]}], most copies first."""
    found: dict[str, dict[str, dict]] = defaultdict(dict)
    twice: dict[str, list] = defaultdict(list)
    with db.conn() as c:
        rows = c.execute("SELECT i.playlist_id, i.track_id, i.track, p.name, p.origin FROM playlist_items i JOIN playlists p ON p.id = i.playlist_id ORDER BY i.playlist_id, i.pos").fetchall()
        likes = c.execute("SELECT id, track FROM likes").fetchall()
        saved = {r[0] for r in c.execute("SELECT id FROM downloads WHERE pinned = 1")}
    keys: dict[str, str] = {}
    in_list: dict[tuple, int] = defaultdict(int)
    for r in [*rows, *({"playlist_id": None, "track_id": x["id"], "track": x["track"], "name": "Liked Songs", "origin": ""} for x in likes)]:
        tid = r["track_id"]
        t = None
        if tid not in keys:
            t = json.loads(r["track"])
            keys[tid] = song_key(t)
        k = keys[tid]
        copy = found[k].setdefault(tid, {"track": t or json.loads(r["track"]), "places": [], "liked": False, "saved": tid in saved})
        if r["playlist_id"] is None:
            copy["liked"] = True
            continue
        synced = r["origin"] == "spotify-sync"
        if not any(p["id"] == r["playlist_id"] for p in copy["places"]):
            copy["places"].append({"id": r["playlist_id"], "name": r["name"], "synced": synced})
        in_list[(k, r["playlist_id"])] += 1
        if in_list[(k, r["playlist_id"])] == 2 and not synced:
            twice[k].append({"id": r["playlist_id"], "name": r["name"]})
    best = lambda x: (any(p["synced"] for p in x["places"]), x["saved"], x["track"]["source"] == "youtube", len(x["places"]) + x["liked"])  # noqa: E731
    out = [{"key": k, "copies": sorted(v.values(), key=best, reverse=True), "twice": twice.get(k, [])}
           for k, v in found.items() if k.split("|")[0] and k not in keep and (len(v) > 1 or k in twice)]
    out.sort(key=lambda g: (-len(g["copies"]), g["copies"][0]["track"]["title"].casefold()))
    return out


# ---- songs that went away, and other copies --------------------------------------------------
class Tidy:
    def __init__(self, db_getter, youtube, soundcloud, http, past, changed=None):
        self.db, self.youtube, self.soundcloud, self.http, self.past = db_getter, youtube, soundcloud, http, past
        self.changed = changed or (lambda what: None)
        self.job: dict | None = None
        self._task = None
        self.standing: dict[str, Track] = {}   # song -> the copy that plays in its place, until Pulsar closes
        self._no_other: dict[str, float] = {}

    def library(self) -> dict[str, dict]:
        with self.db().conn() as c:
            return {r[0]: json.loads(r[1]) for q in ("SELECT track_id, track FROM playlist_items", "SELECT id, track FROM likes") for r in c.execute(q)}

    def note_dead(self, track_id: str, words: str, track: dict | None = None) -> bool:
        """A song wouldn't play. Remembered when it's yours and YouTube took it down."""
        if not is_gone(words):
            return False
        t = track or self.library().get(track_id)
        if not t:
            return False
        with self.db().conn() as c:
            c.execute("INSERT INTO dead_songs (track_id, track, why, at) VALUES (?, ?, ?, ?) ON CONFLICT(track_id) DO UPDATE SET why = excluded.why",
                      (track_id, json.dumps(t), words[:300], time.time()))
        return True

    def dead(self) -> list[dict]:
        have = self.library()
        with self.db().conn() as c:
            rows = c.execute("SELECT track_id, track, why, at FROM dead_songs WHERE kept = 0 ORDER BY at DESC").fetchall()
        return [{**json.loads(r["track"]), "why": r["why"], "gone_at": r["at"]} for r in rows if r["track_id"] in have]

    def alive(self, track_id: str, keep: bool = False) -> None:
        with self.db().conn() as c:
            c.execute("UPDATE dead_songs SET kept = 1 WHERE track_id = ?" if keep else "DELETE FROM dead_songs WHERE track_id = ?", (track_id,))

    def check(self) -> dict:
        """Asks YouTube about every song you have, in the background."""
        if not (self._task and not self._task.done()):
            songs = {i: t for i, t in self.library().items() if i.startswith("yt:")}
            self.job = {"total": len(songs), "done": 0, "gone": 0, "status": "running", "error": None}
            self._task = asyncio.create_task(self._check(songs, self.job))
        return self.job

    async def _check(self, songs: dict[str, dict], job: dict) -> None:
        gate, slow = asyncio.Semaphore(AT_ONCE), asyncio.Event()

        async def one(tid: str, t: dict) -> None:
            async with gate:
                if slow.is_set():
                    return
                try:
                    r = await self.http().get(OEMBED, params={"format": "json", "url": f"https://www.youtube.com/watch?v={tid[3:]}"}, timeout=15)
                except Exception:
                    slow.set()
                    return
                if r.status_code == 429 or r.status_code >= 500:
                    slow.set()
                    return
                if r.status_code == 200:
                    self.alive(tid)
                else:  # maybe only no embedding: yt-dlp knows for sure
                    try:
                        await self.youtube.resolve(tid, force=True)
                    except Exception as e:
                        job["gone"] += self.note_dead(tid, str(e), t)
                job["done"] += 1
        await asyncio.gather(*(one(i, t) for i, t in songs.items()), return_exceptions=True)
        job.update(status="stopped" if slow.is_set() else "done",
                   error="YouTube stopped answering. What it found so far is below. Try again later for the rest." if slow.is_set() else None)
        if not slow.is_set():
            self.past.put("dead_checked", time.time())

    async def copies(self, t: Track, limit: int = 8) -> list[dict]:
        """Other copies of a song, the most alike first: [{track, where}]."""
        want, q = wanted(t), f"{t.title} {' '.join(t.artists[:1])}".strip()
        asks = [self.youtube.search(q, "songs", 10), self.youtube.search(q, "videos", 10), self.soundcloud.search(q, 10)]
        got = await asyncio.gather(*asks, return_exceptions=True)
        if all(isinstance(g, BaseException) for g in got):
            raise SearchFailed(str(got[0]))
        out, seen = [], {t.id}
        for f in self.files(t):
            out.append((9.0, {"track": f, "where": "Your own file"}))
            seen.add(f.id)
        for where, extra, g in zip(("YouTube Music", "YouTube video", "SoundCloud"), (0.3, 0, 0.1), got):
            for x in [] if isinstance(g, BaseException) else g:
                if x.id not in seen and alike(want, x):
                    seen.add(x.id)
                    out.append((score(want, x) + extra, {"track": x, "where": where}))
        return [x for _, x in sorted(out, key=lambda x: -x[0])[:limit]]

    def files(self, t: Track) -> list[Track]:
        k = song_key(t)
        return [f for f in self.db().local_tracks(t.title, limit=50) if song_key(f) == k]

    async def stand_in(self, t: Track) -> Track | None:
        """Another copy to play when this one won't start. Remembered, so skipping around doesn't look again."""
        if t.id in self.standing:
            return self.standing[t.id]
        if t.title == t.id or time.time() - self._no_other.get(t.id, 0) < 600:
            return None
        found = None
        if files := self.files(t):
            found = files[0]
        if not found:
            want = wanted(t)
            try:
                same = [x for x in await self.youtube.search(f"{t.title} {' '.join(t.artists[:1])}", "songs", 10) if x.id != t.id and alike(want, x)]
                for x in sorted(same, key=lambda x: -score(want, x))[:2]:
                    try:
                        await self.youtube.resolve(x.id)
                        found = x
                        break
                    except Exception:
                        continue
            except Exception as e:
                log.info("No other copy on YouTube: %s", e)
            if not found:
                try:
                    same = [x for x in await self.soundcloud.search(f"{t.title} {' '.join(t.artists[:1])}", 10) if alike(want, x)]
                    found = max(same, key=lambda x: score(want, x), default=None)
                except Exception as e:
                    log.info("No copy on SoundCloud: %s", e)
        if found:
            self.standing[t.id] = found
            self.changed({"type": "stand-in", "title": t.title, "where": {"local": "your own files", "soundcloud": "SoundCloud"}.get(found.source, "another upload")})
        else:
            self._no_other[t.id] = time.time()
        return found


async def replacement(youtube, t: Track) -> Track | None:
    """The best stand-in for a song that's gone."""
    found = await match(youtube, wanted(t))
    return found if found and found.id != t.id else None
