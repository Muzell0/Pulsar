"""Blend and shared playlists, on top of friends.py.

Blend: two friends each send the other the songs they play and like most, once a day. Both Pulsars mix the
two lists the same way, so they get the same playlist, and it changes every day.

Shared playlists: whoever starts one holds it together. Everyone else sends their changes to them, and they
pass them on, so people in a list don't have to be friends with each other. For each song only the newest
change counts (added or taken out), so it ends up the same everywhere whatever order the notes arrive in.
Everyone keeps their own order. Your own files stay on your PC: friends couldn't play them.

Both go in the same encrypted notes as messages, and are sent again until the other side confirms.
"""
from __future__ import annotations

import hashlib
import json
import random
import time
import uuid
from datetime import datetime, timezone

from pydantic import ValidationError

from .books import add_marks
from .circles import HEX32, b64, match, unb64

BLEND_SENDS = 45         # songs each side sends
BLEND_SONGS = 40         # songs in the mix
BLEND_EVERY = 20 * 3600
MAX_SONGS = 300          # in one shared playlist: ntfy.sh allows 250 notes a day
MAX_SHARED = 20
MAX_PEOPLE = 12
NOTE_BYTES = 2300        # songs in one note
LONG = 20 * 60           # mixes: songs this long bring their flags along
MAX_FLAGS, FLAG_WORDS = 30, 60   # of one mix, in one go

SCHEMA = """
CREATE TABLE IF NOT EXISTS blends (
    friend_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,        -- asked, wants, on
    mine TEXT,                  -- what we sent, JSON {songs, artists}
    mine_at REAL,
    theirs TEXT,
    theirs_at REAL,
    coming TEXT                 -- parts of a new list that isn't all here yet
);
CREATE TABLE IF NOT EXISTS shared (
    id TEXT PRIMARY KEY,
    playlist_id TEXT,           -- none until you say yes
    owner TEXT NOT NULL,        -- a friend's id, or '' for you
    name TEXT NOT NULL,
    members TEXT NOT NULL,      -- JSON [{id, name, state}]
    at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS shared_songs (
    shared_id TEXT NOT NULL REFERENCES shared(id) ON DELETE CASCADE,
    track_id TEXT NOT NULL,
    track TEXT,
    who TEXT NOT NULL DEFAULT '',
    added_at REAL,
    at REAL NOT NULL,           -- when it last changed
    gone INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (shared_id, track_id)
);
CREATE TABLE IF NOT EXISTS shared_people (  -- what everyone was called, for the songs of who left
    shared_id TEXT NOT NULL,
    who TEXT NOT NULL,
    name TEXT NOT NULL,
    PRIMARY KEY (shared_id, who)
);
"""
TABLES = ("blends", "shared_songs", "shared_people", "shared")


def _fold(t: dict) -> str:
    from .db import _fold as fold
    return f"{fold(t.get('title') or '')}|{fold((t.get('artists') or [''])[0])}"


def packed(rows: list) -> list[list]:
    """Rows in piles that each fit a note."""
    out, size = [[]], 0
    for r in rows:
        n = len(json.dumps(r, separators=(",", ":"), ensure_ascii=False).encode()) + 1
        if size + n > NOTE_BYTES and out[-1]:
            out.append([])
            size = 0
        out[-1].append(r)
        size += n
    return out


def blended(a: list[dict], b: list[dict], day: str, seed: str, count: int = BLEND_SONGS) -> list[tuple[dict, str]]:
    """[(song, 'a' | 'b' | 'both')]: what both have first and spread out, then one from each in turn.
    The same on both PCs: it only depends on the lists, the day and the two people."""
    rng = random.Random(hashlib.sha256(f"{day} {seed}".encode()).hexdigest())
    ka, kb = {_fold(t): t for t in a}, {_fold(t): t for t in b}
    both = [ka[k] for k in sorted(ka.keys() & kb.keys())]
    rng.shuffle(both)

    def drawn(rows: dict, other: dict) -> list[dict]:  # the higher up in someone's list, the likelier
        left = [(t, len(rows) - i) for i, (k, t) in enumerate(rows.items()) if k not in other]
        out = []
        while left:
            x = rng.random() * sum(w for _, w in left)
            for i, (_, w) in enumerate(left):
                x -= w
                if x <= 0 or i == len(left) - 1:
                    out.append(left.pop(i)[0])
                    break
        return out
    pa, pb = drawn(ka, kb), drawn(kb, ka)
    both = both[:count // 2]
    turns = []
    for i in range(max(len(pa), len(pb))):
        turns += [(p[i], who) for p, who in ((pa, "a"), (pb, "b")) if i < len(p)]
    turns = turns[:count - len(both)]
    step = max(1, len(turns) // (len(both) or 1))
    out: list[tuple[dict, str]] = []
    for i, t in enumerate(both):
        out += [(t, "both"), *turns[i * step:(i + 1) * step]]
    return out + turns[len(both) * step:]


class Together:
    def __init__(self, friends):
        self.f = friends
        self.changed = lambda: None   # a playlist got new songs (the downloaded ones follow)
        self._left_out: dict[str, set[str]] = {}   # shared playlist -> songs of yours that don't fit anymore, last look
        self._flagged: dict[tuple[str, str], set[float]] = {}   # (shared playlist, mix) -> where its flags were, last look

    @property
    def db(self):
        return self.f.db

    def _error(self, text: str):
        from .friends import FriendError
        return FriendError(text)

    def _friend(self, fid: str) -> dict:
        self.f._on()
        f = self.f._get(fid)
        if f["state"] != "friend":
            raise self._error("They have to say yes to being friends first")
        if not self.f.circles._more_of(fid)["sign"]:
            raise self._error(f"{f['name']}'s Pulsar is too old for this. They need 0.18 or newer, and to open it once.")
        return f

    # ---- Blend ----
    def _blend(self, fid: str) -> dict | None:
        with self.db.conn() as c:
            r = c.execute("SELECT * FROM blends WHERE friend_id = ?", (fid,)).fetchone()
        return dict(r) if r else None

    def _set_blend(self, fid: str, **values) -> None:
        with self.db.conn() as c:
            c.execute("INSERT OR IGNORE INTO blends (friend_id, state) VALUES (?, 'asked')", (fid,))
            c.execute(f"UPDATE blends SET {', '.join(f'{k} = ?' for k in values)} WHERE friend_id = ?", (*values.values(), fid))

    def _forget_blend(self, fid: str) -> None:
        with self.db.conn() as c:
            c.execute("DELETE FROM blends WHERE friend_id = ?", (fid,))
            c.execute("DELETE FROM outbox WHERE friend_id = ? AND json_extract(body, '$.k') = 'blend'", (fid,))

    def _best(self) -> dict:
        """The songs you play and like most, best first, taking turns between the two."""
        from .friends import SONG_ID, slim
        played = [t for since in (60, 365) for t in self.db.listening_stats(time.time() - since * 86400, BLEND_SENDS)["top_tracks"]]
        likes = [t.model_dump() for t in self.db.likes()[:BLEND_SENDS]]
        seen, songs = set(), []
        for i in range(max(len(played), len(likes))):
            for rows in (played, likes):
                if i < len(rows) and SONG_ID.match(rows[i]["id"]) and _fold(rows[i]) not in seen and len(songs) < BLEND_SENDS:
                    seen.add(_fold(rows[i]))
                    songs.append({k: v for k, v in slim(rows[i]).items() if k != "album_id"})
        return {"songs": songs, "artists": self.f.circles.mine()}

    def _send_blend(self, fid: str) -> None:
        best, at = self._best(), time.time()
        with self.db.conn() as c:  # an older list nobody confirmed yet doesn't matter anymore
            c.execute("DELETE FROM outbox WHERE friend_id = ? AND json_extract(body, '$.k') = 'blend' AND json_extract(body, '$.of') IS NOT NULL", (fid,))
        piles = packed(best["songs"])
        self.f._send(fid, {"k": "blend", "at": at, "part": 0, "of": len(piles) + 1, "artists": best["artists"]})
        for i, songs in enumerate(piles):
            self.f._send(fid, {"k": "blend", "at": at, "part": i + 1, "of": len(piles) + 1, "songs": songs})
        self._set_blend(fid, mine=json.dumps(best), mine_at=at)

    def blend(self, fid: str) -> dict:
        """Ask for a Blend, or say yes to one."""
        f, had = self._friend(fid), self._blend(fid)
        if had and had["state"] == "wants":
            self._set_blend(fid, state="on")
            self.f._send(fid, {"k": "blend", "do": "yes"})
            self._send_blend(fid)
        elif not had:
            self._set_blend(fid, state="asked")
            self.f._send(fid, {"k": "blend", "do": "ask"})
        return {"name": f["name"], **self.blend_state(fid)}

    def end_blend(self, fid: str) -> None:
        if self._blend(fid):
            self._forget_blend(fid)
            self.f._send(fid, {"k": "blend", "do": "stop"})

    def blend_state(self, fid: str) -> dict:
        b = self._blend(fid)
        return {"blend": (b["state"] if b["state"] != "on" or (b["theirs"] and b["mine"]) else "waiting") if b else None}

    def _blend_note(self, f: dict, note: dict) -> None:
        from .friends import SongIn
        fid, had, do = f["id"], self._blend(f["id"]), note.get("do")
        if do == "stop":
            self._forget_blend(fid)
            return self.f.tell({"type": "friends"})
        if do == "ask" and not had:
            self._set_blend(fid, state="wants")
            return self.f.tell({"type": "friends", "blend_ask": f["name"]})
        if not had or had["state"] == "wants":
            return
        if had["state"] == "asked":  # a yes, its songs before the yes, or you asked each other
            self._set_blend(fid, state="on")
            if do == "ask":
                self.f._send(fid, {"k": "blend", "do": "yes"})
            self._send_blend(fid)
            had = self._blend(fid)
        if do:
            return self.f.tell({"type": "friends"})
        try:
            at, part, of = float(note["at"]), int(note["part"]), int(note["of"])
            if not 0 <= part < of <= 40 or at <= (had["theirs_at"] or 0) or at > time.time() + 3600:
                return
            coming = json.loads(had["coming"] or "{}")
            if coming.get("at") != at:
                if at < coming.get("at", 0):
                    return
                coming = {"at": at, "parts": {}}
            if part == 0:
                got = [[str(n).strip()[:60], max(1, min(int(v), 100000))] for n, v in note["artists"][:40] if str(n).strip()]
            else:
                got = [t for s in note["songs"][:60] if (t := SongIn(**s).track()).get("id")]
        except (KeyError, TypeError, ValueError, ValidationError):
            return
        coming["parts"][str(part)] = got
        if len(coming["parts"]) < of:
            return self._set_blend(fid, coming=json.dumps(coming))
        songs = [t for i in range(1, of) for t in coming["parts"].get(str(i), [])][:BLEND_SENDS * 2]
        self._set_blend(fid, theirs=json.dumps({"songs": songs, "artists": coming["parts"]["0"]}), theirs_at=at, coming=None)
        self.f.tell({"type": "friends", **({} if had["theirs"] else {"blend_new": f["name"], "blend": fid})})

    def _mixed(self, fid: str, day: str) -> list[tuple[dict, str]]:
        from .friends import SongIn
        b, me = self._blend(fid), self.f.keys.public.hex()
        ours = [SongIn(**s).track() for s in json.loads(b["mine"])["songs"]]
        theirs = json.loads(b["theirs"])["songs"]
        first = me < fid
        got = blended(ours if first else theirs, theirs if first else ours, day, "".join(sorted((me, fid))))
        mine = "a" if first else "b"
        return [(t, "both" if who == "both" else "me" if who == mine else "them") for t, who in got]

    def mix(self, fid: str, day: str | None = None) -> dict | None:
        """Today's Blend, shaped like the mixes in mixes.py."""
        if not self.f.me or not self.f.allowed() or self.blend_state(fid)["blend"] != "on":
            return None
        try:
            name = self.f._get(fid)["name"]
        except Exception:
            return None
        from .models import Track
        b = self._blend(fid)
        score = match(json.loads(b["mine"])["artists"], json.loads(b["theirs"])["artists"])
        rows = self._mixed(fid, day or datetime.now(timezone.utc).date().isoformat())
        tracks = [Track(**t) for t, _ in rows]
        return {"id": f"blend-{fid}", "name": f"{self.f.me['name']} + {name}", "description": f"Your taste and {name}'s in one mix. New every day.",
                "tracks": self.db.radio_filter(tracks), "blend": {"friend": fid, "name": name, "score": score["score"], "both": score["both"][:5],
                                            "who": {t["id"]: who for t, who in rows}}}

    def theirs(self, fid: str) -> list:
        """The songs a friend sent for your Blend (Guess the song plays them)."""
        from .models import Track
        if self.blend_state(fid)["blend"] != "on":
            raise self._error("You need a Blend with them first")
        return [Track(**t) for t in json.loads(self._blend(fid)["theirs"])["songs"]]

    def mixes(self) -> list[dict]:
        if not self.f.me or not self.f.allowed():
            return []
        with self.db.conn() as c:
            ids = [r["friend_id"] for r in c.execute("SELECT friend_id FROM blends WHERE state = 'on' ORDER BY friend_id")]
        return [m for fid in ids if (m := self.mix(fid)) and m["tracks"]]

    # ---- shared playlists ----
    def _shared(self, sid: str) -> dict:
        with self.db.conn() as c:
            r = c.execute("SELECT * FROM shared WHERE id = ?", (sid,)).fetchone()
        if not r:
            raise self._error("That playlist isn't shared anymore")
        return {**dict(r), "members": json.loads(r["members"])}

    def _all(self) -> list[dict]:
        with self.db.conn() as c:
            return [{**dict(r), "members": json.loads(r["members"])} for r in c.execute("SELECT * FROM shared ORDER BY at")]

    def _keep(self, s: dict) -> None:
        with self.db.conn() as c:
            had = c.execute("SELECT members FROM shared WHERE id = ?", (s["id"],)).fetchone()
            c.executemany("INSERT OR REPLACE INTO shared_people (shared_id, who, name) VALUES (?, ?, ?)",
                          [(s["id"], m["id"], m["name"]) for m in [*(json.loads(had["members"]) if had else []), *s["members"]]])
            c.execute("INSERT INTO shared (id, playlist_id, owner, name, members, at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET"
                      " playlist_id = excluded.playlist_id, name = excluded.name, members = excluded.members",
                      (s["id"], s["playlist_id"], s["owner"], s["name"], json.dumps(s["members"]), s.get("at") or time.time()))

    def _drop(self, sid: str) -> None:
        with self.db.conn() as c:
            c.execute("DELETE FROM shared_songs WHERE shared_id = ?", (sid,))
            c.execute("DELETE FROM shared_people WHERE shared_id = ?", (sid,))
            c.execute("DELETE FROM shared WHERE id = ?", (sid,))
            c.execute("DELETE FROM outbox WHERE json_extract(body, '$.k') = 'pl' AND json_extract(body, '$.id') = ?", (sid,))

    def _songs(self, sid: str) -> dict[str, dict]:
        with self.db.conn() as c:
            return {r["track_id"]: dict(r) for r in c.execute("SELECT * FROM shared_songs WHERE shared_id = ?", (sid,))}

    def _tell_who(self, s: dict) -> None:
        me = {"id": self.f.keys.public.hex(), "name": self.f.me["name"], "state": "on"}
        people = [[b64(m["id"]), m["name"], m["state"] == "on"] for m in (me, *s["members"])]
        for m in s["members"]:
            self.f._send(m["id"], {"k": "pl", "id": s["id"], "do": "about", "name": s["name"], "people": people})

    def share(self, pid: str, fids: list[str]) -> dict:
        """Share a playlist with friends, or add more of them to one that's shared."""
        self.f._on()
        p = self.db.playlist(pid)
        if not p:
            raise self._error("That playlist doesn't exist anymore")
        if p["origin"] == "spotify-sync":
            raise self._error("This one follows Spotify. Make an editable copy and share that.")
        s = next((x for x in self._all() if x["playlist_id"] == pid), None)
        if s and s["owner"]:
            raise self._error("Only the person who shared it can add people")
        if not s and len(self._all()) >= MAX_SHARED:
            raise self._error(f"{MAX_SHARED} shared playlists is the most Pulsar can have")
        from .friends import SONG_ID
        if len({t.id for t in p["tracks"] if SONG_ID.match(t.id)}) > MAX_SONGS:
            raise self._error(f"{MAX_SONGS} songs is the most a shared playlist can have")
        s = s or {"id": uuid.uuid4().hex, "playlist_id": pid, "owner": "", "name": p["name"][:80], "members": []}
        new = [self._friend(x) for x in dict.fromkeys(fids) if x not in {m["id"] for m in s["members"]}]
        if not new:
            raise self._error("Pick at least one friend")
        if len(s["members"]) + len(new) >= MAX_PEOPLE:
            raise self._error(f"{MAX_PEOPLE} people is the most a playlist can have")
        s["members"] += [{"id": x["id"], "name": x["name"], "state": "asked"} for x in new]
        self._keep(s)
        self.look()
        self._tell_who(s)
        return self.public(s)

    def join(self, sid: str) -> dict:
        s = self._shared(sid)
        if s["playlist_id"] or not s["owner"]:
            return self.public(s)
        s["playlist_id"] = self.db.create_playlist(s["name"], f"Shared by {self._name(s, s['owner'])}")
        self._keep(s)
        self.f._send(s["owner"], {"k": "pl", "id": sid, "do": "join"})
        self._fill(s)
        return self.public(s)

    def leave(self, sid: str, tell: bool = True) -> None:
        """Stop sharing. The playlist stays, as your own."""
        s = self._shared(sid)
        self._drop(sid)
        for fid in ([s["owner"]] if s["owner"] else [m["id"] for m in s["members"]]):
            try:
                self.f._get(fid)
            except Exception:
                continue
            if tell:
                self.f._send(fid, {"k": "pl", "id": sid, "do": "leave" if s["owner"] else "gone"})

    def take_out(self, sid: str, fid: str) -> dict:
        s = self._shared(sid)
        if s["owner"]:
            raise self._error("Only the person who shared it can take people out")
        gone = [m for m in s["members"] if m["id"] == fid]
        s["members"] = [m for m in s["members"] if m["id"] != fid]
        with self.db.conn() as c:
            c.execute("DELETE FROM outbox WHERE friend_id = ? AND json_extract(body, '$.k') = 'pl' AND json_extract(body, '$.id') = ?", (fid, sid))
        for m in gone:
            self.f._send(m["id"], {"k": "pl", "id": sid, "do": "gone"})
        self._keep(s)
        self._tell_who(s)
        return self.public(s)

    def _name(self, s: dict, who: str) -> str:
        return next((m["name"] for m in s["members"] if m["id"] == who), None) or self._was(s["id"]).get(who, "Someone")

    def _was(self, sid: str) -> dict[str, str]:
        """Everyone who is or was in it, by id."""
        with self.db.conn() as c:
            return dict(c.execute("SELECT who, name FROM shared_people WHERE shared_id = ?", (sid,)).fetchall())

    def public(self, s: dict) -> dict:
        return {"id": s["id"], "playlist": s["playlist_id"], "name": s["name"], "mine": not s["owner"], "by": self._name(s, s["owner"]) if s["owner"] else "You",
                "people": [{"id": m["id"], "name": m["name"], "on": m["state"] == "on"} for m in s["members"]]}

    def of(self, pid: str) -> dict | None:
        """A playlist's sharing, who added which song ('' is you), and how many of yours the others don't get because it's full."""
        s = next((x for x in self._all() if x["playlist_id"] == pid), None) if self.f.me else None
        if not s:
            return None
        names = {**self._was(s["id"]), "": "You"}
        who = {k: names.get(r["who"], "Someone") for k, r in self._songs(s["id"]).items() if not r["gone"]}
        return {**self.public(s), "who": who, "most": MAX_SONGS, "left_out": len(self._extra(self.db.playlist(pid), who)) if len(who) >= MAX_SONGS else 0}

    @staticmethod
    def _extra(p: dict, known) -> set[str]:
        from .friends import SONG_ID
        return {t.id for t in p["tracks"] if SONG_ID.match(t.id) and t.id not in known}

    def status(self) -> dict:
        with self.db.conn() as c:
            b = {r["friend_id"]: r["state"] for r in c.execute("SELECT friend_id, state FROM blends")}
        return {"blends": {fid: self.blend_state(fid)["blend"] for fid in b}, "shared": [self.public(s) for s in self._all()]}

    def waiting(self) -> int:
        with self.db.conn() as c:
            return (c.execute("SELECT COUNT(*) FROM blends WHERE state = 'wants'").fetchone()[0]
                    + c.execute("SELECT COUNT(*) FROM shared WHERE playlist_id IS NULL").fetchone()[0])

    # -- your changes --
    def look(self) -> None:
        """What changed in shared playlists since the last look goes to the others."""
        from .friends import SONG_ID, slim
        for s in self._all():
            if not s["playlist_id"]:
                continue
            p = self.db.playlist(s["playlist_id"])
            if not p:
                self.leave(s["id"])
                continue
            if not s["owner"] and p["name"][:80] != s["name"]:
                s["name"] = p["name"][:80]
                self._keep(s)
                self._tell_who(s)
            known, now, ops = self._songs(s["id"]), time.time(), []
            here = {t.id: (t, a[0]) for t, a in zip(p["tracks"], p["added"]) if SONG_ID.match(t.id)}
            room = MAX_SONGS - sum(1 for r in known.values() if not r["gone"])
            left = set()
            for tid, (t, added) in here.items():
                if tid in known and not known[tid]["gone"]:
                    continue
                if room <= 0:
                    left.add(tid)
                    continue
                room -= 1
                at = max(now, known[tid]["at"] + .001) if tid in known else now
                ops.append({"i": tid, "at": at, "s": slim(t), "d": added or now})
            for tid, r in known.items():
                if not r["gone"] and tid not in here:
                    ops.append({"i": tid, "at": max(now, r["at"] + .001), "x": 1})
            if new := left - self._left_out.get(s["id"], left):  # not for what was already so when Pulsar opened
                self.f.tell({"type": "friends", "playlist": s["playlist_id"], "shared_full": s["name"], "left": len(new)})
            self._left_out[s["id"]] = left
            if ops:
                self._store(s["id"], ops, "")
                self._pass_on(s, ops, "")
            fresh = {o["i"] for o in ops if "s" in o}
            self._pass_on(s, self._flags(s["id"], [t for t, _ in here.values()], fresh), "")

    def _flags(self, sid: str, tracks: list, fresh: set[str] = frozenset()) -> list[dict]:
        """The flags in the long mixes among these, to send: all of them for a fresh one, else what's new since the last look."""
        ops = []
        with self.db.conn() as c:
            for t in tracks:
                if (t.duration or 0) < LONG:
                    continue
                got = {r["position"]: r["note"] for r in c.execute("SELECT position, note FROM bookmarks WHERE track_id = ? ORDER BY position", (t.id,))}
                had = set() if t.id in fresh else self._flagged.get((sid, t.id), got)
                self._flagged[sid, t.id] = set(got)
                if new := [[at, note[:FLAG_WORDS]] for at, note in got.items() if at not in had]:
                    ops.append({"i": t.id, "at": time.time(), "m": new[:MAX_FLAGS]})
        return ops

    def _take_flags(self, s: dict, f: dict, raw: list) -> None:
        """Flags in a mix that's in the playlist. (An older Pulsar skips these: it only knows songs.)"""
        songs, ok = self._songs(s["id"]), []
        for o in raw:
            try:
                r = songs.get(str(o["i"]))
                if "m" not in o or not r or r["gone"]:
                    continue
                long = json.loads(r["track"]).get("duration") or 0
                marks = [(round(float(at), 1), str(note).strip()[:FLAG_WORDS]) for at, note in o["m"][:MAX_FLAGS] if 0 <= float(at) <= long]
            except (KeyError, TypeError, ValueError):
                continue
            if long < LONG or not marks:
                continue
            add_marks(self.db, r["track_id"], marks)
            self._flagged.setdefault((s["id"], r["track_id"]), set()).update(at for at, _ in marks)  # not sent back
            ok.append({"i": r["track_id"], "at": time.time(), "m": [list(m) for m in marks]})
        if ok and not s["owner"]:
            self._pass_on(s, ok, f["id"])

    def _store(self, sid: str, ops: list[dict], who: str) -> None:
        with self.db.conn() as c:
            for o in ops:
                if o.get("x"):
                    c.execute("INSERT INTO shared_songs (shared_id, track_id, who, at, gone) VALUES (?, ?, ?, ?, 1)"
                              " ON CONFLICT(shared_id, track_id) DO UPDATE SET at = excluded.at, gone = 1", (sid, o["i"], o.get("w", who), o["at"]))
                else:
                    c.execute("INSERT OR REPLACE INTO shared_songs (shared_id, track_id, track, who, added_at, at, gone) VALUES (?, ?, ?, ?, ?, ?, 0)",
                              (sid, o["i"], json.dumps(o["s"]), o.get("w", who), o["d"], o["at"]))

    def _pass_on(self, s: dict, ops: list[dict], who: str) -> None:
        """who: whose change it was ('' is yours). It goes to the one who shared it, or from them to everyone else."""
        if s["owner"]:
            to, by = [s["owner"]], None
        else:
            to, by = [m["id"] for m in s["members"] if m["state"] == "on" and m["id"] != who], b64(who or self.f.keys.public.hex())
        self._send_ops(s["id"], to, [{**{k: v for k, v in o.items() if k != "w"}, **({"b": by} if by else {})} for o in ops])

    def _send_ops(self, sid: str, to: list[str], ops: list[dict]) -> None:
        for pile in packed(ops) if ops else []:
            for fid in to:
                self.f._send(fid, {"k": "pl", "id": sid, "ops": pile})

    # -- their changes --
    def note(self, f: dict, note: dict) -> bool:
        k = note.get("k")
        if k not in ("blend", "pl"):
            return False
        (self._blend_note if k == "blend" else self._pl_note)(f, note)
        self.f._confirm(f["id"], note)
        return True

    def _pl_note(self, f: dict, note: dict) -> None:
        sid, do = str(note.get("id")), note.get("do")
        if not HEX32.match(sid):
            return
        s = next((x for x in self._all() if x["id"] == sid), None)
        if do == "about":
            return self._about(s, f, sid, note)
        if not s:
            return
        if s["owner"]:
            if f["id"] != s["owner"]:
                return
            if do == "gone":
                self._drop(sid)
                return self.f.tell({"type": "friends", "shared_gone": s["name"], "playlist": s["playlist_id"]})
        else:
            m = next((m for m in s["members"] if m["id"] == f["id"]), None)
            if not m:
                return
            if do == "join":
                m["state"] = "on"
                self._keep(s)
                self._tell_who(s)
                here, was = {"", *(x["id"] for x in s["members"])}, self._was(sid)
                now = [{"i": r["track_id"], "at": r["at"], "s": json.loads(r["track"]), "d": r["added_at"], "b": b64(r["who"] or self.f.keys.public.hex()),
                        **({} if r["who"] in here else {"bn": was.get(r["who"], "Someone")})} for r in self._songs(sid).values() if not r["gone"]]
                self._send_ops(sid, [f["id"]], now)
                if p := s["playlist_id"] and self.db.playlist(s["playlist_id"]):
                    self._send_ops(sid, [f["id"]], self._flags(sid, p["tracks"], {t.id for t in p["tracks"]}))
                return self.f.tell({"type": "friends", "shared_joined": s["name"], "by": f["name"], "playlist": s["playlist_id"]})
            if do == "leave":
                s["members"].remove(m)
                self._keep(s)
                self._tell_who(s)
                return self.f.tell({"type": "friends", "playlist": s["playlist_id"]})
            if m["state"] != "on":
                return
        if isinstance(note.get("ops"), list):
            self._ops(s, f, note["ops"][:200])
            self._take_flags(s, f, note["ops"][:200])

    def _about(self, s: dict | None, f: dict, sid: str, note: dict) -> None:
        """Who's in a playlist and what it's called, from the one who shares it."""
        if s and s["owner"] != f["id"]:
            return
        try:
            name = str(note["name"]).strip()[:80] or "Playlist"
            people = [{"id": unb64(p[0]), "name": str(p[1]).strip()[:40] or "Someone", "state": "on" if p[2] else "asked"} for p in note["people"][:MAX_PEOPLE]]
        except (KeyError, TypeError, ValueError, IndexError):
            return
        me = self.f.keys.public.hex()
        if not {me, f["id"]} <= {p["id"] for p in people} or (not s and len(self._all()) >= MAX_SHARED):
            return
        members = [p for p in people if p["id"] != me]
        if s and s["playlist_id"] and s["name"] != name and (p := self.db.playlist(s["playlist_id"])) and p["name"] == s["name"]:
            self.db.update_playlist(s["playlist_id"], name=name)  # renamed there, and you didn't give it your own name
        self._keep({**(s or {"id": sid, "playlist_id": None, "owner": f["id"]}), "name": name, "members": members})
        self.f.tell({"type": "friends", **({"playlist": s["playlist_id"]} if s else {"shared_new": name, "by": f["name"]})})

    def _ops(self, s: dict, f: dict, raw: list) -> None:
        from .friends import SONG_ID, SongIn, slim
        known, now, ok = self._songs(s["id"]), time.time(), []
        room = MAX_SONGS - sum(1 for r in known.values() if not r["gone"])
        ids, left = {m["id"] for m in s["members"]}, {}
        for o in raw:
            try:
                tid, at = str(o["i"]), min(float(o["at"]), now + 86400)
                if not SONG_ID.match(tid) or (tid in known and at <= known[tid]["at"]):
                    continue
                who = f["id"]
                if s["owner"] and o.get("b"):
                    who = unb64(o["b"])
                    if who not in ids and isinstance(o.get("bn"), str):  # from someone who left before you came
                        left[who] = o["bn"].strip()[:40] or "Someone"
                    who = "" if who == self.f.keys.public.hex() else who if who in ids or who in left else f["id"]
                if o.get("x"):
                    op = {"i": tid, "at": at, "x": 1, "w": who}
                else:
                    song = SongIn(**o["s"])
                    if song.id != tid or (room <= 0 and (tid not in known or known[tid]["gone"])):
                        continue
                    room -= tid not in known or bool(known[tid]["gone"])
                    op = {"i": tid, "at": at, "s": slim(song.track()), "d": min(float(o.get("d") or at), now), "w": who}
            except (KeyError, TypeError, ValueError, ValidationError):
                continue
            ok.append(op)
        if not ok:
            return
        self.look()  # your own changes first, so filling the playlist doesn't lose them
        try:
            s = self._shared(s["id"])
        except Exception:  # you just deleted it
            return
        known = self._songs(s["id"])
        ok = [o for o in ok if o["i"] not in known or o["at"] > known[o["i"]]["at"]]
        self._store(s["id"], ok, f["id"])
        with self.db.conn() as c:
            c.executemany("INSERT OR IGNORE INTO shared_people (shared_id, who, name) VALUES (?, ?, ?)", [(s["id"], w, n) for w, n in left.items()])
        if not s["owner"]:
            self._pass_on(s, ok, f["id"])
        self._fill(s)
        added = sum(1 for o in ok if "s" in o and o["w"] and o["at"] > now - 3 * 86400)
        self.f.tell({"type": "friends", "playlist": s["playlist_id"], **({"shared_added": added, "by": self._name(s, ok[-1]["w"]), "in": s["name"]} if added and s["playlist_id"] else {})})

    def _fill(self, s: dict) -> None:
        """Your copy of the playlist gets what's new and loses what someone took out. Your order, your own files and songs
        that didn't fit anymore stay."""
        from .friends import SONG_ID, SongIn
        from .models import Track
        p = s["playlist_id"] and self.db.playlist(s["playlist_id"])
        if not p:
            return
        songs = self._songs(s["id"])
        out = lambda t, a: SONG_ID.match(t.id) and t.id in songs and songs[t.id]["gone"] and (a[0] or 0) <= songs[t.id]["at"]  # noqa: E731
        keep = [(t, a) for t, a in zip(p["tracks"], p["added"]) if not out(t, a)]
        have = {t.id for t, _ in keep}
        new = sorted((r for r in songs.values() if not r["gone"] and r["track_id"] not in have), key=lambda r: (r["added_at"], r["track_id"]))
        keep += [(Track(**SongIn(**json.loads(r["track"])).track()), (r["added_at"], None)) for r in new]
        if len(keep) != len(p["tracks"]) or new:
            self.db.replace_playlist_items(s["playlist_id"], [t for t, _ in keep], [tuple(a) for _, a in keep])
            self.changed()

    # ---- running ----
    def tick(self) -> None:
        """Every half minute, and when a playlist changed here."""
        self.look()
        with self.db.conn() as c:
            due = [r["friend_id"] for r in c.execute("SELECT friend_id FROM blends WHERE state = 'on' AND COALESCE(mine_at, 0) < ?", (time.time() - BLEND_EVERY,))]
        for fid in due:
            if self._best() == json.loads(self._blend(fid)["mine"] or "null"):
                self._set_blend(fid, mine_at=time.time())
            else:
                self._send_blend(fid)

    def forget_friend(self, fid: str) -> None:
        """Not friends anymore: the Blend ends, and playlists shared between you become your own."""
        self._forget_blend(fid)
        for s in self._all():
            if s["owner"] == fid:
                self._drop(s["id"])
            elif any(m["id"] == fid for m in s["members"]):
                s["members"] = [m for m in s["members"] if m["id"] != fid]
                self._keep(s)
                self._tell_who(s)
