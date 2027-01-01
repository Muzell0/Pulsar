"""More with friends (on top of friends.py): group chats, a song of the day, and how alike your taste is.

A group has one address and one key that everyone in it holds, so a message is sent once however many
are in it. Because everyone holds that key, each message is also signed by whoever wrote it (Ed25519),
and one that isn't signed right is thrown away. The person who made the group sends the list of who's in
it to each of them. Taking someone out changes the key.

The relay forgets after 12 hours and nobody confirms group messages, so each one is sent twice, 11 hours
apart. Someone whose PC is off longer than that misses it.
"""
from __future__ import annotations

import base64
import json
import re
import time
import uuid
from collections import Counter
from datetime import date, timedelta

from pydantic import BaseModel, Field, ValidationError


def _fold(s: str) -> str:
    from .db import _fold as fold  # db.py uses this file's SCHEMA
    return fold(s)


MAX_PEOPLE = 12
MAX_GROUPS = 20
REACTIONS = ("🔥", "💀", "❤️", "😭", "😮", "👏")
TASTE = 40              # artists compared
TASTE_AGAIN = 3600      # how often one friend can ask
HEX32 = re.compile(r"^[0-9a-f]{32}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS message_extra (id TEXT PRIMARY KEY, data TEXT NOT NULL);  -- a reaction, or where in the song
CREATE TABLE IF NOT EXISTS friend_more (
    id TEXT PRIMARY KEY,
    sign TEXT,                  -- checks what they wrote in a group
    taste TEXT,                 -- the artists they play most, JSON
    taste_at REAL,
    asked_at REAL               -- when they last asked for ours
);
CREATE TABLE IF NOT EXISTS day_songs (
    day TEXT NOT NULL,
    who TEXT NOT NULL,          -- a friend's id, or '' for you
    track TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    at REAL NOT NULL,
    PRIMARY KEY (day, who)
);
CREATE TABLE IF NOT EXISTS groups (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    owner TEXT NOT NULL,
    key TEXT NOT NULL,
    members TEXT NOT NULL,      -- JSON [{id, name, sign}]
    added_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS group_messages (
    id TEXT PRIMARY KEY,
    group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    who TEXT NOT NULL,          -- '' for you
    name TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    track TEXT,
    extra TEXT,
    at REAL NOT NULL,
    state TEXT NOT NULL DEFAULT 'new'
);
CREATE INDEX IF NOT EXISTS idx_group_messages ON group_messages(group_id, at);
"""
TABLES = ("message_extra", "friend_more", "day_songs", "group_messages", "groups")

b64 = lambda hexed: base64.b64encode(bytes.fromhex(hexed)).decode()  # noqa: E731


def unb64(s) -> str:
    raw = base64.b64decode(str(s), validate=True)
    if len(raw) != 32:
        raise ValueError
    return raw.hex()


# ---- taste ----
def match(mine: list, theirs: list) -> dict:
    """How alike two lists of [artist, how much] are: 0 to 100, and the artists you both love."""
    def shares(rows):
        out: dict[str, float] = {}
        for name, n in rows:
            out[_fold(name)] = out.get(_fold(name), 0) + float(n) ** .5  # one obsession shouldn't be all of it
        total = sum(out.values()) or 1
        return {k: v / total for k, v in out.items()}
    a, b = shares(mine), shares(theirs)
    both = {k: (a[k] * b[k]) ** .5 for k in a.keys() & b.keys()}
    names = {_fold(n): n for n, _ in mine}
    return {"score": min(100, round(100 * sum(both.values()) ** .6)),
            "both": [names[k] for k in sorted(both, key=both.get, reverse=True)][:12],
            "theirs": [n for n, _ in theirs if _fold(n) not in a][:6], "mine": [n for n, _ in mine if _fold(n) not in b][:6]}


class GroupMessageIn(BaseModel):
    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    at: float
    text: str = Field("", max_length=1000)
    song: dict | None = None
    react: bool = False
    start: float | None = Field(None, ge=0, le=86400)


class PickIn(BaseModel):
    day: str = Field(pattern=r"^\d{4}-\d\d-\d\d$")
    song: dict
    note: str = Field("", max_length=140)


class Circles:
    def __init__(self, friends):
        self.f = friends
        self.on = None  # (the song on now, since when), until it's been told

    @property
    def db(self):
        return self.f.db

    # ---- signing ----
    def _key(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        from .friends import _derive
        return Ed25519PrivateKey.from_private_bytes(_derive(self.f.me["key"], "sign"))

    def sign_public(self) -> str:
        return self._key().public_key().public_bytes_raw().hex()

    @staticmethod
    def _plain(note: dict, gid: str) -> bytes:
        """What's signed: everything but the signature, and which group it's for."""
        return (gid + json.dumps({k: note[k] for k in sorted(note) if k not in ("sig", "n")}, separators=(",", ":"), ensure_ascii=False)).encode()

    def _signed(self, note: dict, gid: str) -> dict:
        note = {**note, "by": b64(self.f.keys.public.hex())}
        return {**note, "sig": base64.b64encode(self._key().sign(self._plain(note, gid))).decode()}

    def heard_hello(self, fid: str, note: dict) -> None:
        sign = note.get("sign")
        if isinstance(sign, str) and HEX64.match(sign):
            self._more(fid, sign=sign)

    def _more(self, fid: str, **values) -> None:
        with self.db.conn() as c:
            c.execute("INSERT OR IGNORE INTO friend_more (id) VALUES (?)", (fid,))
            c.execute(f"UPDATE friend_more SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", (*values.values(), fid))

    def _more_of(self, fid: str) -> dict:
        with self.db.conn() as c:
            r = c.execute("SELECT * FROM friend_more WHERE id = ?", (fid,)).fetchone()
        return dict(r) if r else {"sign": None, "taste": None, "taste_at": None, "asked_at": None}

    # ---- groups ----
    def _error(self, text: str):
        from .friends import FriendError
        return FriendError(text)

    def group(self, gid: str) -> dict:
        with self.db.conn() as c:
            r = c.execute("SELECT * FROM groups WHERE id = ?", (gid,)).fetchone()
        if not r:
            raise self._error("That group isn't here anymore")
        return {**dict(r), "members": json.loads(r["members"])}

    def _me(self) -> dict:
        return {"id": self.f.keys.public.hex(), "name": self.f.me["name"], "sign": self.sign_public()}

    def _people(self, fids: list[str]) -> list[dict]:
        out = []
        for fid in dict.fromkeys(fids):
            friend = self.f._get(fid)
            sign = self._more_of(fid)["sign"]
            if friend["state"] != "friend":
                raise self._error(f"{friend['name']} has to say yes to being friends first")
            if not sign:
                raise self._error(f"{friend['name']}'s Pulsar is too old for groups. They need 0.18 or newer, and to open it once.")
            out.append({"id": fid, "name": friend["name"], "sign": sign})
        return out

    def create(self, name: str, fids: list[str]) -> dict:
        self.f._on()
        name = name.strip()[:40]
        if not name:
            raise self._error("Give the group a name")
        if not fids:
            raise self._error("Pick at least one friend")
        if len(set(fids)) >= MAX_PEOPLE:
            raise self._error(f"{MAX_PEOPLE} people is the most a group can have")
        with self.db.conn() as c:
            if c.execute("SELECT COUNT(*) FROM groups").fetchone()[0] >= MAX_GROUPS:
                raise self._error(f"{MAX_GROUPS} groups is the most Pulsar can have")
        import os
        g = {"id": uuid.uuid4().hex, "name": name, "owner": self.f.keys.public.hex(), "key": os.urandom(32).hex(), "members": [self._me(), *self._people(fids)]}
        self._keep(g)
        self._tell_members(g)
        return self.public(g)

    def _keep(self, g: dict) -> None:
        with self.db.conn() as c:
            c.execute("INSERT INTO groups (id, name, owner, key, members, added_at) VALUES (?, ?, ?, ?, ?, ?)"
                      " ON CONFLICT(id) DO UPDATE SET name = excluded.name, key = excluded.key, members = excluded.members",
                      (g["id"], g["name"], g["owner"], g["key"], json.dumps(g["members"]), time.time()))
        self.f._changed.set()

    def _tell_members(self, g: dict) -> None:
        me = self.f.keys.public.hex()
        note = {"k": "group", "id": g["id"], "name": g["name"], "key": g["key"], "at": time.time(),
                "members": [[b64(m["id"]), b64(m["sign"]), m["name"]] for m in g["members"]]}
        for m in g["members"]:
            if m["id"] != me:
                self.f._send(m["id"], note)

    def change(self, gid: str, name: str | None = None, add: list[str] | None = None, remove: list[str] | None = None) -> dict:
        g = self.group(gid)
        if g["owner"] != self.f.keys.public.hex():
            raise self._error("Only the person who made the group can change it")
        if name is not None:
            g["name"] = name.strip()[:40] or g["name"]
        had = {m["id"] for m in g["members"]}
        g["members"] += self._people([f for f in add or [] if f not in had])
        if len(g["members"]) > MAX_PEOPLE:
            raise self._error(f"{MAX_PEOPLE} people is the most a group can have")
        if gone := {m["id"] for m in g["members"]} & set(remove or []) - {g["owner"]}:
            self._take_out(g, gone)
        else:
            self._keep(g)
            self._tell_members(g)
        return self.public(g)

    def forget_friend(self, fid: str, tell: bool = True) -> None:
        """Not friends anymore: they're out of your groups, and you're out of theirs."""
        with self.db.conn() as c:
            groups = [{**dict(r), "members": json.loads(r["members"])} for r in c.execute("SELECT * FROM groups")]
        for g in groups:
            if g["owner"] == fid:
                self._forget(g["id"])
                self.f.tell({"type": "friends", "group_gone": g["name"]})
            elif g["owner"] == self.f.keys.public.hex() and any(m["id"] == fid for m in g["members"]):
                self._take_out(g, {fid}, tell)

    def _take_out(self, g: dict, who: set[str], tell: bool = True) -> None:
        """The others get a new key, so whoever left can't read on."""
        import os
        for m in [m for m in g["members"] if m["id"] in who]:
            g["members"].remove(m)
            if tell:
                self.f._send(m["id"], {"k": "group", "id": g["id"], "gone": True})
        g["key"] = os.urandom(32).hex()
        self._keep(g)
        self._tell_members(g)

    def leave(self, gid: str) -> None:
        """Out of the group. When the person who made it leaves, it ends for everyone."""
        g = self.group(gid)
        me = self.f.keys.public.hex()
        if g["owner"] == me:
            for m in g["members"]:
                if m["id"] != me:
                    self.f._send(m["id"], {"k": "group", "id": gid, "gone": True})
        else:
            try:
                self.f._get(g["owner"])
                self.f._send(g["owner"], {"k": "leave", "id": gid})
            except Exception:
                pass
        self._forget(gid)

    def _forget(self, gid: str) -> None:
        with self.db.conn() as c:
            c.execute("DELETE FROM group_messages WHERE group_id = ?", (gid,))
            c.execute("DELETE FROM groups WHERE id = ?", (gid,))
            c.execute("DELETE FROM outbox WHERE friend_id = ?", (f"g:{gid}",))
        self.f._changed.set()

    def note(self, f: dict, note: dict) -> bool:
        """A note only this file knows about, from a friend. True when it was one of ours."""
        k = note.get("k")
        if k == "group":
            self._invited(f, note)
        elif k == "leave":
            self._left(f, note)
        elif k == "taste":
            self._taste_from(f, note)
        elif k == "heard":
            self._they_heard(f, note)
        elif k == "five":
            self._five_from(f, note)
        elif k == "pick":
            self.picked(f, note)
        else:
            return False
        self.f._confirm(f["id"], note)
        return True

    def _invited(self, f: dict, note: dict) -> None:
        gid = str(note.get("id"))
        if not HEX32.match(gid):
            return
        try:
            had = self.group(gid)
        except Exception:
            had = None
        if had and had["owner"] != f["id"]:
            return
        if note.get("gone"):
            if had:
                self._forget(gid)
                self.f.tell({"type": "friends", "group_gone": had["name"]})
            return
        try:
            members = [{"id": unb64(m[0]), "sign": unb64(m[1]), "name": str(m[2]).strip()[:40] or "Someone"} for m in note["members"][:MAX_PEOPLE]]
            name, key = str(note["name"]).strip()[:40] or "Group", str(note["key"])
        except (KeyError, TypeError, ValueError, IndexError):
            return
        ids = {m["id"] for m in members}
        if not HEX64.match(key) or self.f.keys.public.hex() not in ids or f["id"] not in ids:
            return
        with self.db.conn() as c:
            if not had and c.execute("SELECT COUNT(*) FROM groups").fetchone()[0] >= MAX_GROUPS:
                return
        self._keep({"id": gid, "name": name, "owner": f["id"], "key": key, "members": members})
        self.f.tell({"type": "friends", **({} if had else {"group_new": name, "group": gid, "by": f["name"]})})

    def _left(self, f: dict, note: dict) -> None:
        try:
            g = self.group(str(note.get("id")))
        except Exception:
            return
        if g["owner"] == self.f.keys.public.hex() and any(m["id"] == f["id"] for m in g["members"]):
            self._take_out(g, {f["id"]}, tell=False)
            self.f.tell({"type": "friends"})

    def public(self, g: dict) -> dict:
        me = self.f.keys.public.hex()
        return {"id": g["id"], "name": g["name"], "mine": g["owner"] == me,
                "members": [{"id": m["id"], "name": "You" if m["id"] == me else m["name"], "me": m["id"] == me} for m in g["members"]]}

    def groups(self) -> list[dict]:
        with self.db.conn() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM groups")]
            last = {r["group_id"]: self._message(r) for r in c.execute("SELECT *, MAX(at) FROM group_messages GROUP BY group_id")}
            new = dict(c.execute("SELECT group_id, COUNT(*) FROM group_messages WHERE who != '' AND state = 'new' GROUP BY group_id").fetchall())
        out = [{**self.public({**r, "members": json.loads(r["members"])}), "last": last.get(r["id"]), "unread": new.get(r["id"], 0)} for r in rows]
        return sorted(out, key=lambda g: (g["last"] or {}).get("at") or 0, reverse=True)

    def unread(self) -> int:
        with self.db.conn() as c:
            return c.execute("SELECT COUNT(*) FROM group_messages WHERE who != '' AND state = 'new'").fetchone()[0]

    def read(self, gid: str) -> None:
        with self.db.conn() as c:
            c.execute("UPDATE group_messages SET state = 'read' WHERE group_id = ? AND who != '' AND state = 'new'", (gid,))

    @staticmethod
    def _message(r) -> dict:
        return {"id": r["id"], "mine": not r["who"], "who": r["who"], "name": r["name"], "text": r["text"], "at": r["at"], "state": r["state"],
                "track": json.loads(r["track"]) if r["track"] else None, **(json.loads(r["extra"]) if r["extra"] else {})}

    def messages(self, gid: str, before: float | None = None, limit: int = 50) -> list[dict]:
        self.group(gid)
        with self.db.conn() as c:
            rows = c.execute("SELECT * FROM group_messages WHERE group_id = ? AND at < ? ORDER BY at DESC, rowid DESC LIMIT ?", (gid, before or 1e12, limit)).fetchall()
        return [self._message(r) for r in reversed(rows)]

    def write(self, gid: str, text: str = "", track=None, react: bool = False, start: float | None = None) -> dict:
        from .friends import SongIn, fitted
        self.f._on()
        g = self.group(gid)
        text, song = self.f._checked(text, track)
        mid, now = uuid.uuid4().hex, time.time()
        extra = extras(react, start if track else None)
        with self.db.conn() as c:
            c.execute("INSERT INTO group_messages (id, group_id, who, text, track, extra, at, state) VALUES (?, ?, '', ?, ?, ?, ?, 'sending')",
                      (mid, gid, text, json.dumps(SongIn(**song).track()) if song else None, json.dumps(extra) if extra else None, now))
        note = self._signed(fitted({"k": "msg", "id": mid, "at": now, "text": text, **extra, **({"song": song} if song else {})}), gid)
        self.f._send(f"g:{g['id']}", note, note_id=mid)
        return self.messages(gid, limit=1)[0]

    def receive(self, gid: str, text: str) -> None:
        """Something at a group's address: only kept when someone in the group signed it."""
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        from .friends import SongIn, unlock
        try:
            g = self.group(gid)
        except Exception:
            return
        note = unlock(bytes.fromhex(g["key"]), text)
        try:
            by = unb64(note["by"])
            who = next(m for m in g["members"] if m["id"] == by)
            if by == self.f.keys.public.hex():
                return
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(who["sign"])).verify(base64.b64decode(note["sig"], validate=True), self._plain(note, gid))
            m = GroupMessageIn(**note)
            track = SongIn(**m.song).track() if m.song else None
        except (TypeError, KeyError, ValueError, StopIteration, InvalidSignature, ValidationError):
            return
        body = m.text.strip()
        if not body and not track:
            return
        extra = extras(m.react and body in REACTIONS, m.start if track else None)
        with self.db.conn() as c:
            new = c.execute("INSERT OR IGNORE INTO group_messages (id, group_id, who, name, text, track, extra, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (m.id, gid, by, who["name"], body, json.dumps(track) if track else None, json.dumps(extra) if extra else None, min(m.at, time.time()))).rowcount
        if new:
            self.f.tell({"type": "friends", "group": gid, "from": f"{who['name']} in {g['name']}", "text": said(body, track, extra)})

    def sent(self, mid: str) -> None:
        with self.db.conn() as c:
            r = c.execute("SELECT group_id FROM group_messages WHERE id = ?", (mid,)).fetchone()
            c.execute("UPDATE group_messages SET state = 'sent' WHERE id = ? AND state = 'sending'", (mid,))
        if r:
            self.f.tell({"type": "friends", "group": r["group_id"]})

    def addresses(self) -> dict:
        with self.db.conn() as c:
            return {bytes.fromhex(r["key"]): r["id"] for r in c.execute("SELECT id, key FROM groups")}

    # ---- the song of the day ----
    def pick(self, track, note: str = "", day: str | None = None) -> None:
        from .friends import SongIn, slim
        self.f._on()
        song = SongIn(**slim(track)).track()
        with self.db.conn() as c:
            c.execute("INSERT OR REPLACE INTO day_songs (day, who, track, note, at) VALUES (?, '', ?, ?, ?)",
                      (day or date.today().isoformat(), json.dumps(song), note.strip()[:140], time.time()))
        self.send_pick()
        self.f._feed_due = time.time() + 2  # friends on an older Pulsar only look for it there
        self.f._work.set()

    def send_pick(self, fids: list[str] | None = None) -> None:
        """Today's goes to each friend until they have it. Not when you don't share what you listen to."""
        if not self.f.me["share"]:
            with self.db.conn() as c:
                c.execute("DELETE FROM outbox WHERE json_extract(body, '$.k') = 'pick'")
        elif pick := self.my_pick():
            for fid in [f["id"] for f in self.f._all("friend")] if fids is None else fids:
                self.f._send(fid, {"k": "pick", **pick})

    def my_pick(self) -> dict | None:
        """Today's, to send along with what you're playing. Yesterday's stays for friends whose day is behind."""
        from .friends import slim
        with self.db.conn() as c:
            r = c.execute("SELECT * FROM day_songs WHERE who = '' AND day >= ? ORDER BY day DESC LIMIT 1", ((date.today() - timedelta(days=1)).isoformat(),)).fetchone()
        return {"day": r["day"], "song": slim(json.loads(r["track"])), "note": r["note"]} if r else None

    def picked(self, f: dict, raw) -> None:
        """A friend's pick came with what they're playing."""
        from .friends import SongIn
        try:
            p = PickIn(**raw)
            song = SongIn(**p.song).track()
            if abs((date.fromisoformat(p.day) - date.today()).days) > 2:
                return
        except (ValidationError, ValueError, TypeError):
            return
        with self.db.conn() as c:
            old = c.execute("SELECT track FROM day_songs WHERE day = ? AND who = ?", (p.day, f["id"])).fetchone()
            c.execute("INSERT OR REPLACE INTO day_songs (day, who, track, note, at) VALUES (?, ?, ?, ?, ?)", (p.day, f["id"], json.dumps(song), p.note.strip(), time.time()))
        if not old and p.day == date.today().isoformat():
            self.f.tell({"type": "friends", "picked": f["name"], "text": song["title"]})

    def days(self, limit: int = 14) -> list[dict]:
        names = {x["id"]: x["name"] for x in self.f._all("friend")}
        out: dict[str, list] = {}
        with self.db.conn() as c:
            for r in c.execute("SELECT * FROM day_songs WHERE day > ? ORDER BY day DESC, who != '', at", ((date.today() - timedelta(days=limit)).isoformat(),)):
                if not r["who"] or r["who"] in names:
                    out.setdefault(r["day"], []).append({"who": r["who"], "name": names.get(r["who"], "You"), "song": json.loads(r["track"]), "note": r["note"]})
        return [{"day": d, "picks": p} for d, p in out.items()]

    # ---- taste ----
    def mine(self) -> list:
        """The artists you play and like most: [[name, how much]]."""
        n, names = Counter(), {}
        for a in self.db.listening_stats(time.time() - 365 * 86400, 200)["top_artists"]:
            n[_fold(a["name"])] += a["plays"]
            names.setdefault(_fold(a["name"]), a["name"])
        for t in self.db.likes():
            for a in t.artists[:1]:
                n[_fold(a)] += 3
                names.setdefault(_fold(a), a)
        return [[names[k][:60], v] for k, v in n.most_common(TASTE) if k]

    def ask_taste(self, fid: str) -> dict:
        self.f._on()
        f = self.f._get(fid)
        if f["state"] != "friend":
            raise self._error("You can compare once they've said yes")
        self.f._send(fid, {"k": "taste", "artists": self.mine(), "ask": True})
        return self.taste(fid)

    def taste(self, fid: str) -> dict:
        m = self._more_of(fid)
        return {**(match(self.mine(), json.loads(m["taste"])) if m["taste"] else {"score": None}), "at": m["taste_at"]}

    def _taste_from(self, f: dict, note: dict) -> None:
        try:
            rows = [[str(n).strip()[:60], max(1, min(int(v), 100000))] for n, v in note["artists"][:TASTE] if str(n).strip()]
        except (KeyError, TypeError, ValueError):
            return
        had = self._more_of(f["id"])
        self._more(f["id"], taste=json.dumps(rows), taste_at=time.time())
        if note.get("ask") and self.f.me["share"] and time.time() - (had["asked_at"] or 0) > TASTE_AGAIN:
            self._more(f["id"], asked_at=time.time())
            self.f._send(f["id"], {"k": "taste", "artists": self.mine()})
        self.f.tell({"type": "friends", "taste": f["id"]})


    # ---- "they played it", and the five songs that sum you up ----
    def kv(self, key: str, default=None):
        with self.db.conn() as c:
            r = c.execute("SELECT value FROM keep_kv WHERE key = ?", (key,)).fetchone()
        return json.loads(r["value"]) if r else {} if default is None else default

    def _put(self, key: str, value) -> None:
        with self.db.conn() as c:
            c.execute("INSERT OR REPLACE INTO keep_kv (key, value) VALUES (?, ?)", (key, json.dumps(value)))

    def playing(self, track) -> None:
        self.on = (track, time.time())

    def tick(self) -> None:
        """Now and then: a song that's been on for a while counts as played."""
        if self.on and time.time() - self.on[1] >= 20:
            track, at = self.on
            self.on = None
            self.heard(track, at)

    def heard(self, track, at: float | None = None, liked: bool = False) -> int:
        """Tell whoever sent you this song that you played it, or liked it. Only when you share what you listen to."""
        if not self.f.me or not self.f.me["share"]:
            return 0
        from .db import song_key  # db reads this file while it loads
        told = self.kv("told")
        key, n = song_key(track), 0
        with self.db.conn() as c:
            rows = c.execute("SELECT id, friend_id, track FROM messages WHERE mine = 0 AND track IS NOT NULL AND at > ? ORDER BY at DESC LIMIT 400", (time.time() - 120 * 86400,)).fetchall()
        for r in rows:
            if song_key(json.loads(r["track"])) != key or told.get(r["id"], 0) >= (2 if liked else 1):
                continue
            self.f._send(r["friend_id"], {"k": "heard", "id": r["id"], "at": at or time.time(), "liked": liked})
            told[r["id"]] = 2 if liked else 1
            n += 1
        if n:
            self._put("told", dict(list(told.items())[-500:]))
        return n

    def _they_heard(self, f: dict, note: dict) -> None:
        with self.db.conn() as c:
            m = c.execute("SELECT m.track, x.data FROM messages m LEFT JOIN message_extra x ON x.id = m.id WHERE m.id = ? AND m.friend_id = ? AND m.mine = 1", (str(note.get("id"))[:80], f["id"])).fetchone()
            if not m or not m["track"]:
                return
            data = json.loads(m["data"]) if m["data"] else {}
            before = (data.get("heard"), data.get("liked"))
            try:
                data["heard"] = data.get("heard") or min(float(note["at"]), time.time())
            except (KeyError, TypeError, ValueError):
                return
            data["liked"] = bool(note.get("liked")) or bool(data.get("liked"))
            c.execute("INSERT OR REPLACE INTO message_extra (id, data) VALUES (?, ?)", (note["id"], json.dumps(data)))
        if before != (data["heard"], data["liked"]):
            self.f.tell({"type": "friends", "chat": f["id"], "played": f["name"], "title": json.loads(m["track"])["title"], "liked": data["liked"]})

    def set_five(self, tracks: list) -> list[dict]:
        from .friends import slim
        self.f._on()
        five = [{**slim(t), "id": t.id, "source": t.source, "cover": t.cover} for t in tracks[:5]]  # your own page plays your own files too; friends get slim ones
        self._put("top_five", five)
        self.send_five([f["id"] for f in self.f._all("friend")])
        return five

    def send_five(self, fids: list[str]) -> None:
        from .friends import slim
        if five := self.kv("top_five", []):
            for fid in fids:
                self.f._send(fid, {"k": "five", "songs": [slim(s) for s in five]})

    def _five_from(self, f: dict, note: dict) -> None:
        from .friends import SongIn
        try:
            songs = [SongIn(**s).track() for s in note["songs"][:5]]
        except (KeyError, TypeError, ValidationError):
            return
        self._put("fives", {**self.kv("fives"), f["id"]: songs})
        self.f.tell({"type": "friends"})


def extras(react: bool, start: float | None, voice: float | None = None) -> dict:
    return {**({"voice": round(voice, 1)} if voice else {}), **({"react": True} if react else {}), **({"start": round(start, 1)} if start else {})}


def said(text: str, track: dict | None, extra: dict) -> str:
    """A message in a few words, for the little pop-up."""
    if extra.get("react") and track:
        return f"{text} for {track['title']}"
    if track and extra.get("start"):
        m, s = divmod(int(extra["start"]), 60)
        return text or f"Listen to {track['title']} at {m}:{s:02d}"
    return text or f"Sent {track['title']}"
