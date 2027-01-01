"""Friends: what they're playing, their week in music, and messages.

There's no Pulsar server. Notes go through a relay, ntfy.sh (or your own ntfy: friends_relay in
pulsar.toml), which passes them on and forgets them after about 12 hours. Everything is encrypted on
this PC first, so the relay sees that something was sent, when, how big, and from which internet
address, but not what it says or who it's from.

How it fits together
- Turning friends on makes a key pair. Your friend code holds the public half, your name, and the
  address of your inbox. Someone who has it can only ask to be your friend. A new code moves the inbox.
- Two friends' keys give a secret only those two can work out (X25519). It makes one address and one
  key for each direction. Notes are ChaCha20-Poly1305: one that was changed, or that someone else
  made, doesn't open.
- What you're playing goes to one address all your friends can read, so it's sent once, not once per
  friend. Taking a friend out changes that address and key.
- The relay forgets, and PCs get turned off, so notes are sent again until the other side confirms.

Everything that arrives was written by someone else: it's checked before it's stored or shown.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import time
import uuid
from pathlib import Path
from typing import Callable

import httpx
from pydantic import BaseModel, Field, ValidationError

from .circles import REACTIONS, TABLES, Circles, extras, said
from .models import Track
from .together import TABLES as MORE_TABLES
from .together import Together
from .gifts import Gifts

log = logging.getLogger("pulsar.friends")

RELAY = "https://ntfy.sh"
KEPT_FOR = 12 * 3600           # how long the relay keeps a note
AGAIN_AFTER = 11 * 3600        # not confirmed: send it again just before it's forgotten
GIVE_UP_AFTER = 14 * 86400
PICK_FOR = 2 * 86400           # a song of the day is old news after this
FEED_GAP = 5 * 60              # ntfy.sh allows 250 notes a day: what's playing goes out this often at most
FEED_A_DAY = 150
WEEK_EVERY = 3 * 3600
LISTEN_BEFORE_SHARING = 20     # seconds: skipping through songs isn't listening
MAX_FRIENDS = 50
MAX_ASKS = 30                  # people waiting for an answer: more than this and new ones are ignored
MAX_TEXT = 1000
MAX_NOTE = 2900                # bytes, so it fits a 4096 byte note once it's encrypted and encoded
CODE = re.compile(r"pulsar-friend:([A-Za-z0-9_-]{70,200})")
COVER = re.compile(r"^https://([\w-]+\.)*(ytimg\.com|googleusercontent\.com|ggpht\.com|sndcdn\.com)/[^\s\"'<>\\]*$")
SONG_ID = re.compile(r"^(yt:[\w-]{11}|sc:\d{1,20})$")
PAGE_ID = re.compile(r"^[\w-]{1,80}$")


class FriendError(Exception):
    pass


# ---- what a note may hold ------------------------------------------------------------------
class SongIn(BaseModel):
    id: str = Field("", max_length=40)
    title: str = Field(min_length=1, max_length=300)
    artists: list[str] = Field([], max_length=10)
    cover: str | None = Field(None, max_length=600)
    duration: float | None = Field(None, ge=0, le=86400)
    artist_id: str | None = None
    album_id: str | None = None
    explicit: bool | None = None

    def track(self) -> dict | None:
        """A Pulsar track, or just its name when it can't be played here (someone's own file)."""
        d = {"title": self.title, "artists": [a[:200] for a in self.artists]}
        if not SONG_ID.match(self.id):
            return d
        return {**d, "id": self.id, "source": "youtube" if self.id.startswith("yt:") else "soundcloud", "duration": self.duration,
                "cover": self.cover if self.cover and COVER.match(self.cover) else None, "explicit": self.explicit,
                "artist_id": self.artist_id if self.artist_id and PAGE_ID.match(self.artist_id) else None,
                "album_id": self.album_id if self.album_id and PAGE_ID.match(self.album_id) else None}


class PlayedIn(SongIn):
    plays: int = Field(ge=1, le=100000)


class ArtistIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    plays: int = Field(ge=1, le=100000)
    cover: str | None = Field(None, max_length=600)


class WeekIn(BaseModel):
    start: float
    minutes: int = Field(ge=0, le=20000)
    songs: list[PlayedIn] = Field([], max_length=3)
    artists: list[ArtistIn] = Field([], max_length=3)


class FeedIn(BaseModel):
    at: float
    song: SongIn | None = None
    week: WeekIn | None = None
    pick: dict | None = None      # their song of the day (circles.py)


class MessageIn(BaseModel):
    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    at: float
    text: str = Field("", max_length=MAX_TEXT)
    song: SongIn | None = None
    react: bool = False           # text is an emoji for the song
    start: float | None = Field(None, ge=0, le=86400)  # listen from here
    voice: float | None = Field(None, gt=0, le=15)     # seconds of talking before it (gifts.py)


def slim(t: Track | dict) -> dict:
    """A song as it's sent to a friend. Your own files only go by name."""
    d = t if isinstance(t, dict) else t.model_dump()
    out = {"title": (d.get("title") or "Untitled")[:200], "artists": [a[:80] for a in (d.get("artists") or [])[:4]]}
    if SONG_ID.match(d.get("id") or ""):
        out["id"] = d["id"]
        out |= {k: d[k] for k in ("duration", "artist_id", "album_id", "explicit") if d.get(k) is not None}
        if COVER.match(d.get("cover") or "") and len(d["cover"]) <= 250:
            out["cover"] = d["cover"]
    return out


def fitted(note: dict) -> dict:
    """The note, small enough to send: long names get shorter and long lists lose their end. What someone wrote stays whole."""
    def fits() -> bool:
        return len(json.dumps(note, separators=(",", ":"), ensure_ascii=False).encode()) <= MAX_NOTE - 150  # room for its id, or a signature's last bits
    if fits():
        return note
    note = json.loads(json.dumps(note))
    songs = [t for t in (note.get("song"), *(note.get("songs") or [])) if isinstance(t, dict)]
    for most in (80, 40, 24):
        for t in songs:
            t |= {"title": t["title"][:most], "artists": [a[:most] for a in t["artists"][:2]]}
            if most < 80:
                t.pop("cover", None)
        for who in (note.get("members") or note.get("people") or []):
            who[:] = [x[:most // 4 * 3] if i == (2 if "members" in note else 1) else x for i, x in enumerate(who)]
        if fits():
            return note
    while len(note.get("artists") or []) > 5 and not fits():
        note["artists"] = note["artists"][:-3]
    return note


# ---- the locks ------------------------------------------------------------------------------
def _derive(secret: bytes, what: str, size: int = 32) -> bytes:
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(SHA256(), size, None, b"pulsar friends 1 " + what.encode()).derive(secret)


def topic(secret: bytes) -> str:
    return "pl" + _derive(secret, "address", 20).hex()


def lock(secret: bytes, note: dict) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    raw = json.dumps(note, separators=(",", ":"), ensure_ascii=False).encode()
    if len(raw) > MAX_NOTE:
        raise FriendError("That's too long to send")
    raw += b" " * (-len(raw) % 256)  # so the size doesn't say much about what's in it
    nonce = os.urandom(12)
    return base64.b64encode(nonce + ChaCha20Poly1305(_derive(secret, "key")).encrypt(nonce, raw, None)).decode()


def unlock(secret: bytes, text: str) -> dict | None:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    try:
        raw = base64.b64decode(text, validate=True)
        d = json.loads(ChaCha20Poly1305(_derive(secret, "key")).decrypt(raw[:12], raw[12:], None))
        return d if isinstance(d, dict) else None
    except (ValueError, InvalidTag, RecursionError):
        return None


class Keys:
    """One side's key pair, and the secrets it makes with other people's."""

    def __init__(self, private: bytes):
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        self._key = X25519PrivateKey.from_private_bytes(private)
        self.public = self._key.public_key().public_bytes_raw()

    def between(self, other: bytes) -> bytes:
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
        try:
            return self._key.exchange(X25519PublicKey.from_public_bytes(other))
        except ValueError:
            raise FriendError("That friend code isn't right")

    def to(self, other: bytes) -> bytes:
        """The secret for notes from me to them. Theirs to me is another one."""
        return _derive(self.between(other), "to " + other.hex())

    def by(self, other: bytes) -> bytes:
        return _derive(self.between(other), "to " + self.public.hex())


def make_code(public: bytes, inbox: bytes, name: str) -> str:
    raw = public + inbox + name.encode()[:80]
    return "pulsar-friend:" + base64.urlsafe_b64encode(hashlib.sha256(raw).digest()[:4] + raw).decode().rstrip("=")


def read_code(text: str) -> tuple[bytes, bytes, str]:
    m = CODE.search(re.sub(r"\s+", "", text))
    try:
        raw = base64.urlsafe_b64decode(m[1] + "=" * (-len(m[1]) % 4))
        body = raw[4:]
        if len(body) < 48 or hashlib.sha256(body).digest()[:4] != raw[:4]:
            raise ValueError
        return body[:32], body[32:48], body[48:].decode("utf-8", "ignore").strip()[:40] or "A friend"
    except (TypeError, ValueError):
        raise FriendError("That isn't a whole friend code. Copy all of it, it starts with pulsar-friend:")


class Friends:
    def __init__(self, db, folder: Path, relay: str = RELAY, tell: Callable[[dict], None] | None = None,
                 week: Callable[[], dict] | None = None, client: Callable[[], httpx.AsyncClient] | None = None,
                 allowed: Callable[[], bool] = lambda: True):
        self.db = db
        self.path = Path(folder) / "friends.json"
        self.relay = relay.rstrip("/")
        self.tell = tell or (lambda msg: None)      # to the open pages
        self.week = week or (lambda: {})
        self.allowed = allowed                      # the profile's limits
        self._client = client or (lambda: httpx.AsyncClient(timeout=httpx.Timeout(20.0, read=120.0)))
        self.connected = False
        self.error: str | None = None
        self._changed = asyncio.Event()             # who we listen to changed
        self._work = asyncio.Event()                # there may be something to send
        self._wait_until = 0.0                      # the relay asked for a break
        self._song: tuple[dict, float] | None = None
        self._feed_due: float | None = None
        self._feed_at = 0.0
        self._feed_told = 0.0                       # the time in the last one that went out
        self._feed_days: list[float] = []
        self._week_at = 0.0
        self._seen: dict[str, None] = {}            # the relay's ids of notes already read
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.me = {"name": str(raw["name"]), "share": raw["share"] is True, "since": float(raw.get("since") or 0), "signs": raw.get("signs") is True,
                       **{k: bytes.fromhex(raw[k]) for k in ("key", "inbox", "feed")}}
        except (OSError, ValueError, KeyError, TypeError):
            self.me = None
        self.keys = Keys(self.me["key"]) if self.me else None
        self.circles = Circles(self)
        self.together = Together(self)
        self.gifts = Gifts(self)
        if self.me and not self.me.get("signs"):  # from before groups: friends don't have our signature yet
            self.me["signs"] = True
            for f in self._all("friend"):
                self._send(f["id"], self._hello())
            self._save()

    # ---- you ----
    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: v.hex() if isinstance(v, bytes) else v for k, v in self.me.items()}), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(self.path)

    def setup(self, name: str | None = None, share: bool | None = None) -> None:
        """Turn friends on (the first time), or change your name or what you share."""
        if name is not None and not name.strip():
            raise FriendError("Friends need a name to see")
        if not self.me:
            if not name:
                raise FriendError("Friends need a name to see")
            try:
                self.me = {"name": name.strip()[:40], "share": share is not False, "since": time.time(), "signs": True,
                           "key": os.urandom(32), "inbox": os.urandom(16), "feed": os.urandom(32)}
                self.keys = Keys(self.me["key"])
            except ImportError:
                self.me = None
                raise FriendError("Pulsar is missing the piece that locks messages. Update Pulsar and try again.")
        else:
            renamed = name is not None and name.strip()[:40] != self.me["name"]
            if name is not None:
                self.me["name"] = name.strip()[:40]
            if share is not None and share != self.me["share"]:
                self.me["share"] = share
                self._new_feed()  # off: what was sent stops opening for anyone who kept the old key
                self.circles.send_pick()
            if renamed:
                for f in self._all("friend"):
                    self._send(f["id"], self._hello())
        self._save()
        self._changed.set()

    def turn_off(self) -> None:
        """Forget everyone and everything, and stop talking to the relay."""
        with self.db.conn() as c:
            for table in (*TABLES, *MORE_TABLES, "messages", "friends", "outbox"):
                c.execute(f"DELETE FROM {table}")
        self.me = self.keys = None
        self._song = self._feed_due = None
        self.circles.on = None
        self.path.unlink(missing_ok=True)
        self._changed.set()

    def new_code(self) -> None:
        self._on()
        self.me["inbox"] = os.urandom(16)
        self._save()
        self._changed.set()

    def _on(self) -> None:
        if not self.me:
            raise FriendError("Turn on friends first")

    def _hello(self) -> dict:
        return {"k": "hello", "name": self.me["name"], "feed": self.me["feed"].hex(), "sign": self.circles.sign_public()}

    def _new_feed(self) -> None:
        self.me["feed"] = os.urandom(32)
        self._feed_at = self._week_at = 0.0
        for f in self._all("friend"):
            self._send(f["id"], self._hello())
        if self.me["share"] and self._song:
            self._feed_due = time.time() + 5

    # ---- friends ----
    def _all(self, *states: str) -> list[dict]:
        with self.db.conn() as c:
            return [dict(r) for r in c.execute(f"SELECT * FROM friends WHERE state IN ({','.join('?' * len(states))})"
                                               " ORDER BY name COLLATE NOCASE", states)]

    def _get(self, fid: str) -> dict:
        with self.db.conn() as c:
            r = c.execute("SELECT * FROM friends WHERE id = ?", (fid,)).fetchone()
        if not r:
            raise FriendError("That friend isn't in your list anymore")
        return dict(r)

    def _set(self, fid: str, **values) -> None:
        with self.db.conn() as c:
            c.execute(f"UPDATE friends SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", (*values.values(), fid))

    def add(self, code: str) -> dict:
        """Ask someone, with their code. If they already asked you, you're friends right away."""
        self._on()
        public, inbox, name = read_code(code)
        fid = public.hex()
        if public == self.keys.public:
            raise FriendError("That's your own code. Send it to a friend, and paste theirs here.")
        self.keys.between(public)  # raises when it can't be a key
        with self.db.conn() as c:
            r = c.execute("SELECT state FROM friends WHERE id = ?", (fid,)).fetchone()
            count = c.execute("SELECT COUNT(*) FROM friends WHERE state IN ('friend', 'asked')").fetchone()[0]
        if r and r["state"] == "friend":
            raise FriendError("You're already friends")
        if count >= MAX_FRIENDS:
            raise FriendError(f"{MAX_FRIENDS} friends is the most Pulsar can have")
        if r and r["state"] == "wants":
            return self.accept(fid)
        with self.db.conn() as c:
            c.execute("DELETE FROM outbox WHERE friend_id = ?", (fid,))  # a goodbye from before doesn't count anymore
            c.execute("INSERT OR REPLACE INTO friends (id, name, state, inbox, added_at) VALUES (?, ?, 'asked', ?, ?)",
                      (fid, name, inbox.hex(), time.time()))
        self._send(fid, {"k": "ask"}, note_id="ask" + fid)
        self._changed.set()
        return self._get(fid)

    def accept(self, fid: str) -> dict:
        self._on()
        if self._get(fid)["state"] not in ("wants", "friend"):
            raise FriendError("They haven't asked you")
        self._set(fid, state="friend", inbox=None)
        self._send(fid, self._hello())
        self._soon(fid)
        self._changed.set()
        return self._get(fid)

    def remove(self, fid: str) -> None:
        """Unfriend, take back a question, or say no to one. They aren't told, their list just updates. The goodbye is sent
        again until their Pulsar says it got it, and answers whatever else they still send."""
        f = self._get(fid)
        with self.db.conn() as c:
            c.execute("DELETE FROM outbox WHERE friend_id = ?", (fid,))
            c.execute("DELETE FROM messages WHERE friend_id = ?", (fid,))
            if f["state"] == "wants":  # remembered, or their next try would ask you again
                c.execute("UPDATE friends SET state = 'no', name = '', inbox = NULL WHERE id = ?", (fid,))
            else:
                c.execute("DELETE FROM friends WHERE id = ?", (fid,))
        if f["state"] == "friend":
            self.circles.forget_friend(fid)
            self.together.forget_friend(fid)
            self.gifts.forget_friend(fid)
            self._send(fid, {"k": "bye"})
            self._new_feed()
            self._save()
        self._changed.set()

    def _soon(self, fid: str) -> None:
        """A new friend sees your top five, your song of the day, and what's on now, not only the next song."""
        self.circles.send_five([fid])
        self.circles.send_pick([fid])
        self._week_at = 0.0
        if self.me["share"] and self._song:
            self._feed_due = max(time.time() + 5, self._feed_at + 30)
            self._work.set()

    # ---- messages ----
    def _checked(self, text: str, track: Track | None) -> tuple[str, dict | None]:
        text = text.strip()
        if not text and not track:
            raise FriendError("Write something first")
        if len(text) > MAX_TEXT or len(json.dumps(text, ensure_ascii=False).encode()) > 1600:
            raise FriendError("That message is too long. Send it in two parts.")
        return text, slim(track) if track else None

    def write(self, fid: str, text: str = "", track: Track | None = None, react: bool = False, start: float | None = None, voice: float | None = None, first=None) -> dict:
        """voice: seconds of a voice note that comes before it (gifts.py). react: `text` is an emoji for `track`. start: the second of `track` to listen from."""
        self._on()
        if self._get(fid)["state"] != "friend":
            raise FriendError("You can message them once they've said yes")
        if react and (text not in REACTIONS or not track):
            raise FriendError("Pick one of the reactions")
        text, song = self._checked(text or ("Sent a voice note" if voice and not track else ""), track)
        extra = extras(react, start if track else None, voice)
        mid, now = uuid.uuid4().hex, time.time()
        if first:
            first(mid)
        with self.db.conn() as c:
            c.execute("INSERT INTO messages (id, friend_id, mine, text, track, at, state) VALUES (?, ?, 1, ?, ?, ?, 'sending')",
                      (mid, fid, text, json.dumps(SongIn(**song).track()) if song else None, now))
            if extra:
                c.execute("INSERT INTO message_extra (id, data) VALUES (?, ?)", (mid, json.dumps(extra)))
        self._send(fid, {"k": "msg", "id": mid, "at": now, "text": text, **extra, **({"song": song} if song else {})}, note_id=mid)
        return self.messages(fid, limit=1)[0]

    def messages(self, fid: str, before: float | None = None, limit: int = 50) -> list[dict]:
        """Oldest first, the newest `limit` of them."""
        with self.db.conn() as c:
            rows = c.execute("SELECT m.*, x.data AS extra FROM messages m LEFT JOIN message_extra x ON x.id = m.id WHERE friend_id = ? AND at < ?"
                             " ORDER BY at DESC, m.rowid DESC LIMIT ?",
                             (fid, before or 1e12, limit)).fetchall()
        return [self._message(r) for r in reversed(rows)]

    @staticmethod
    def _message(r) -> dict:
        return {"id": r["id"], "mine": bool(r["mine"]), "text": r["text"], "at": r["at"], "state": r["state"],
                "track": json.loads(r["track"]) if r["track"] else None, **(json.loads(r["extra"]) if r["extra"] else {})}

    def read(self, fid: str) -> None:
        with self.db.conn() as c:
            c.execute("UPDATE messages SET state = 'read' WHERE friend_id = ? AND mine = 0 AND state = 'new'", (fid,))

    def unread(self) -> int:
        """Messages you haven't opened, and people waiting for an answer."""
        if not self.me or not self.allowed():
            return 0
        with self.db.conn() as c:
            return (c.execute("SELECT COUNT(*) FROM messages WHERE mine = 0 AND state = 'new'").fetchone()[0]
                    + c.execute("SELECT COUNT(*) FROM friends WHERE state = 'wants'").fetchone()[0]) + self.circles.unread() + self.together.waiting()

    def status(self) -> dict:
        if not self.me:
            return {"on": False, "friends": [], "unread": 0}
        with self.db.conn() as c:
            last = {r["friend_id"]: self._message(r) for r in c.execute("SELECT m.*, MAX(at), x.data AS extra FROM messages m LEFT JOIN message_extra x ON x.id = m.id GROUP BY friend_id")}
            new = dict(c.execute("SELECT friend_id, COUNT(*) FROM messages WHERE mine = 0 AND state = 'new' GROUP BY friend_id").fetchall())
        fives = self.circles.kv("fives")
        out, now = [], time.time()
        for f in self._all("friend", "wants", "asked"):
            feed = json.loads(f["feed"]) if f["feed"] else {}
            song = feed.get("song")
            out.append({"id": f["id"], "name": f["name"], "state": f["state"], "song": song, "at": feed.get("at") if song else None,
                        "live": bool(song and now < feed["at"] + min(song.get("duration") or 240, 7200)),
                        "week": feed.get("week"), "last": last.get(f["id"]), "five": fives.get(f["id"], []), "unread": new.get(f["id"], 0)})
        return {"on": True, "name": self.me["name"], "share": self.me["share"], "connected": self.connected, "error": self.error,
                "code": make_code(self.keys.public, self.me["inbox"], self.me["name"]), "friends": out, "unread": self.unread(),
                "groups": self.circles.groups(), "five": self.circles.kv("top_five", []), **self.together.status(), "reactions": REACTIONS}

    # ---- what you're playing ----
    def playing(self, track: Track) -> None:
        """A song started (not in a private session). Friends see it if you keep listening."""
        if not self.me or not self.me["share"] or not self.allowed():
            return
        self._song = (slim(track), time.time())
        self.circles.playing(track)
        self._feed_due = max(time.time() + LISTEN_BEFORE_SHARING, self._feed_at + FEED_GAP)
        self._work.set()

    def quiet(self) -> None:
        """A private session started: the song on now isn't shared either, nor told to whoever sent it to you."""
        self._song = self._feed_due = self.circles.on = None

    def _feed_note(self) -> dict:
        # a little later than the last one, or friends would skip news that comes with a song they've seen
        note: dict = {"k": "feed", "at": max(self._song[1], self._feed_told + .001), "song": self._song[0]} if self._song else {"k": "feed", "at": time.time()}
        if pick := self.circles.my_pick():
            note["pick"] = pick
        if time.time() - self._week_at > WEEK_EVERY:
            w = self.week()
            if w.get("minutes"):
                note["week"] = {"start": w["start"], "minutes": w["minutes"],
                                "songs": [{**slim(t), "plays": t["plays"]} for t in w["top_tracks"][:3]],
                                "artists": [{"name": a["name"][:100], "plays": a["plays"],
                                             "cover": a["cover"] if COVER.match(a.get("cover") or "") and len(a["cover"]) <= 250 else None}
                                            for a in w["top_artists"][:3]]}
        return note

    # ---- sending ----
    def _send(self, fid: str, note: dict, note_id: str | None = None) -> None:
        note_id = note_id or uuid.uuid4().hex
        now = time.time()
        with self.db.conn() as c:
            if note["k"] in ("hello", "five", "pick"):  # only the newest one counts
                c.execute("DELETE FROM outbox WHERE friend_id = ? AND json_extract(body, '$.k') = ?", (fid, note["k"]))
            c.execute("INSERT OR REPLACE INTO outbox (id, friend_id, body, first_at, next_at) VALUES (?, ?, ?, ?, ?)",
                      (note_id, fid, json.dumps({**note, "n": note_id}), now, now))
        self._work.set()

    def _ask_note(self, inbox: bytes, fid: str) -> str:
        """For someone who doesn't know our key yet: a one-time key pair, with proof we own ours."""
        once = os.urandom(32)
        k = Keys(once)
        theirs = bytes.fromhex(fid)
        proof = hmac.new(_derive(self.keys.between(theirs), "ask"), k.public, "sha256").hexdigest()
        box = lock(_derive(k.between(theirs), "ask"), {"key": self.keys.public.hex(), "name": self.me["name"], "proof": proof})
        return base64.b64encode(k.public).decode() + "." + box

    async def _post(self, http: httpx.AsyncClient, where: str, text: str) -> bool:
        if time.time() < self._wait_until:
            return False
        try:
            # Firebase: no keeps it off Google's push service; nobody reads these on a phone.
            r = await http.post(f"{self.relay}/{where}", content=text.encode(), headers={"Firebase": "no"})
        except httpx.HTTPError as e:
            self.error = "Can't reach the message service. Pulsar keeps trying."
            log.info("Friends: couldn't send (%s)", type(e).__name__)
            self._wait_until = time.time() + 60
            return False
        if r.status_code == 200:
            self.error = None
            return True
        self.error = ("The message service says that's enough for now. Pulsar tries again later." if r.status_code == 429
                      else f"The message service said no ({r.status_code}). Pulsar tries again later.")
        self._wait_until = time.time() + (900 if r.status_code == 429 else 300)
        return False

    def _locked(self, rid: str, fid: str, note: dict) -> tuple[str, str] | None:
        """Where a note goes and how it looks there. None: it can't be sent, so it's out of the way of the others."""
        try:
            if fid.startswith("g:"):
                secret = bytes.fromhex(self.circles.group(fid[2:])["key"])
            else:
                secret, note = self.keys.to(bytes.fromhex(fid)), fitted(note)
            return topic(secret), lock(secret, note)
        except (FriendError, ValueError) as e:
            log.warning("Friends: a %s note couldn't be sent (%s)", note["k"], e)
        with self.db.conn() as c:
            c.execute("DELETE FROM outbox WHERE id = ?", (rid,))
            for table in ("messages", "group_messages"):
                c.execute(f"UPDATE {table} SET state = 'long' WHERE id = ?", (rid,))
        if note["k"] == "msg":
            self.tell({"type": "friends", **({"group": fid[2:]} if fid.startswith("g:") else {"chat": fid})})
        return None

    async def send_waiting(self, http: httpx.AsyncClient) -> None:
        """One round: everything in the outbox that's due, then what you're playing."""
        now = time.time()
        with self.db.conn() as c:
            due = c.execute("SELECT * FROM outbox WHERE next_at <= ? ORDER BY first_at LIMIT 40", (now,)).fetchall()
        for r in due:
            note, fid = json.loads(r["body"]), r["friend_id"]
            if now - r["first_at"] > (PICK_FOR if note["k"] == "pick" else GIVE_UP_AFTER):
                with self.db.conn() as c:
                    c.execute("DELETE FROM outbox WHERE id = ?", (r["id"],))
                    c.execute("UPDATE messages SET state = 'failed' WHERE id = ?", (r["id"],))
                continue
            if note["k"] == "ask":
                with self.db.conn() as c:
                    f = c.execute("SELECT inbox FROM friends WHERE id = ? AND state = 'asked'", (fid,)).fetchone()
                if not f:
                    with self.db.conn() as c:
                        c.execute("DELETE FROM outbox WHERE id = ?", (r["id"],))
                    continue
                where, text = topic(bytes.fromhex(f["inbox"])), self._ask_note(bytes.fromhex(f["inbox"]), fid)
            elif (locked := self._locked(r["id"], fid, note)) is None:
                continue
            else:
                where, text = locked
            if not await self._post(http, where, text):
                return
            with self.db.conn() as c:
                if note["k"] == "ack" or (fid.startswith("g:") and r["next_at"] > r["first_at"]):  # nobody confirms these
                    c.execute("DELETE FROM outbox WHERE id = ?", (r["id"],))
                else:
                    c.execute("UPDATE outbox SET next_at = ? WHERE id = ?", (time.time() + AGAIN_AFTER, r["id"]))
                if note["k"] == "msg":
                    c.execute("UPDATE messages SET state = 'sent' WHERE id = ? AND state = 'sending'", (r["id"],))
            if fid.startswith("g:"):
                self.circles.sent(r["id"])
            elif note["k"] == "msg":
                self.tell({"type": "friends", "chat": fid})
        await self._send_feed(http)

    async def _send_feed(self, http: httpx.AsyncClient) -> None:
        now = time.time()
        if self._feed_due is None or now < self._feed_due:
            return
        self._feed_days = [t for t in self._feed_days if now - t < 86400]
        if not ((self._song or self.circles.my_pick()) and self.me["share"] and self.allowed() and self._all("friend")) or len(self._feed_days) >= FEED_A_DAY:
            self._feed_due = None
            return
        note = await asyncio.to_thread(self._feed_note)
        if self._song is None and "song" in note:  # went private meanwhile
            return
        try:
            text = lock(self.me["feed"], note)
        except FriendError:  # long names: the song alone fits
            note.pop("week", None)
            if len(json.dumps(note, ensure_ascii=False).encode()) > MAX_NOTE:
                note.pop("pick", None)
            text = lock(self.me["feed"], note)
        if await self._post(http, topic(self.me["feed"]), text):
            self._feed_due, self._feed_at, self._feed_told = None, now, note["at"]
            self._feed_days.append(now)
            if "week" in note:
                self._week_at = now

    # ---- receiving ----
    def _listening_to(self) -> dict[str, tuple[str, str]]:
        """Every address to listen at: topic -> (what comes there, from whom)."""
        out = {topic(self.me["inbox"]): ("inbox", "")}
        for f in self._all("friend", "asked"):
            out[topic(self.keys.by(bytes.fromhex(f["id"])))] = ("notes", f["id"])
            if f["feed_key"] and f["state"] == "friend":
                out[topic(bytes.fromhex(f["feed_key"]))] = ("feed", f["id"])
        for key, gid in self.circles.addresses().items():
            out[topic(key)] = ("group", gid)
        with self.db.conn() as c:
            for r in c.execute("SELECT friend_id FROM outbox WHERE json_extract(body, '$.k') = 'bye'"):
                out.setdefault(topic(self.keys.by(bytes.fromhex(r["friend_id"]))), ("gone", r["friend_id"]))
        return out

    def receive(self, where: tuple[str, str], text: str) -> None:
        kind, fid = where
        if kind == "inbox":
            return self._asked(text)
        if kind == "group":
            return self.circles.receive(fid, text)
        if kind == "gone":
            return self._still_writes(fid, text)
        try:
            f = self._get(fid)
        except FriendError:
            return
        if kind == "feed":
            if f["feed_key"] and (note := unlock(bytes.fromhex(f["feed_key"]), text)):
                self._feed(f, note)
            return
        note = unlock(self.keys.by(bytes.fromhex(fid)), text)
        if not note:
            return
        k = note.get("k")
        if k == "hello":
            self._hello_from(f, note)
        elif f["state"] != "friend":
            return
        elif k == "msg":
            self._message_from(f, note)
        elif self.circles.note(f, note) or self.together.note(f, note) or self.gifts.note(f, note):
            pass
        elif k == "ack" and isinstance(note.get("ids"), list):
            ids = [str(i) for i in note["ids"][:50]]
            with self.db.conn() as c:
                c.executemany("DELETE FROM outbox WHERE id = ? AND friend_id = ?", [(i, fid) for i in ids])
                c.executemany("UPDATE messages SET state = 'delivered' WHERE id = ? AND friend_id = ? AND mine = 1", [(i, fid) for i in ids])
            self.tell({"type": "friends", "chat": fid})
        elif k == "bye":
            self.circles.forget_friend(fid, tell=False)
            self.together.forget_friend(fid)
            self.gifts.forget_friend(fid)
            with self.db.conn() as c:
                c.execute("DELETE FROM outbox WHERE friend_id = ?", (fid,))
                c.execute("DELETE FROM friends WHERE id = ?", (fid,))
            self._confirm(fid, note)
            self._new_feed()
            self._save()
            self._changed.set()
            self.tell({"type": "friends"})

    def _still_writes(self, fid: str, text: str) -> None:
        """A note from someone you removed: their Pulsar got the goodbye, or it didn't and hears it again."""
        if not (note := unlock(self.keys.by(bytes.fromhex(fid)), text)):
            return
        with self.db.conn() as c:
            bye = c.execute("SELECT * FROM outbox WHERE friend_id = ? AND json_extract(body, '$.k') = 'bye'", (fid,)).fetchone()
            if not bye:
                return
            if note.get("k") == "ack" and isinstance(note.get("ids"), list):
                if bye["id"] in note["ids"]:
                    c.execute("DELETE FROM outbox WHERE friend_id = ?", (fid,))
                    self._changed.set()
            elif bye["next_at"] - time.time() < AGAIN_AFTER - 600:  # not for each of many notes
                c.execute("UPDATE outbox SET next_at = ? WHERE id = ?", (time.time(), bye["id"]))
                self._work.set()

    def _confirm(self, fid: str, note: dict) -> None:
        if isinstance(note.get("n"), str):
            self._send(fid, {"k": "ack", "ids": [note["n"][:80]]})

    def _asked(self, text: str) -> None:
        once, _, box = text.partition(".")
        try:
            once_key = base64.b64decode(once, validate=True)
            note = unlock(_derive(self.keys.between(once_key), "ask"), box)
            theirs = bytes.fromhex(note["key"])
            proof = hmac.new(_derive(self.keys.between(theirs), "ask"), once_key, "sha256").hexdigest()
            if theirs == self.keys.public or not hmac.compare_digest(proof, str(note["proof"])):
                return
            name = str(note["name"]).strip()[:40] or "Someone"
        except (ValueError, KeyError, TypeError, FriendError):
            return
        fid = theirs.hex()
        with self.db.conn() as c:
            r = c.execute("SELECT state FROM friends WHERE id = ?", (fid,)).fetchone()
            waiting = c.execute("SELECT COUNT(*) FROM friends WHERE state = 'wants'").fetchone()[0]
            if r is None and waiting < MAX_ASKS:
                c.execute("DELETE FROM outbox WHERE friend_id = ?", (fid,))  # they ask again, so they know about a goodbye
                c.execute("INSERT INTO friends (id, name, state, added_at) VALUES (?, ?, 'wants', ?)", (fid, name, time.time()))
        if r is None and waiting < MAX_ASKS:
            self.tell({"type": "friends", "asked": name})
        elif r and r["state"] == "asked":  # you asked each other
            self._set(fid, state="friend", inbox=None, name=name)
            self._now_friends(fid, name)
        elif r and r["state"] == "friend":  # they're still asking: our yes got lost, or they started over
            self._send(fid, self._hello())

    def _now_friends(self, fid: str, name: str) -> None:
        with self.db.conn() as c:
            c.execute("DELETE FROM outbox WHERE id = ?", ("ask" + fid,))
        self._send(fid, self._hello())
        self._soon(fid)
        self._changed.set()
        self.tell({"type": "friends", "joined": name})

    def _hello_from(self, f: dict, note: dict) -> None:
        name, key = str(note.get("name") or "").strip()[:40] or f["name"], note.get("feed")
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
            return
        changed = key != f["feed_key"]
        self.circles.heard_hello(f["id"], note)
        self._set(f["id"], name=name, feed_key=key, state="friend", inbox=None, **({"feed": None, "feed_at": None} if changed else {}))
        if f["state"] == "asked":  # they said yes
            self._now_friends(f["id"], name)
        self._confirm(f["id"], note)
        if changed:
            self._changed.set()
        self.tell({"type": "friends"})

    def _message_from(self, f: dict, note: dict) -> None:
        try:
            m = MessageIn(**note)
        except (ValidationError, TypeError):
            return
        self._confirm(f["id"], note)
        track = m.song.track() if m.song else None
        text = m.text.strip()
        if not text and not track:
            return
        at = min(m.at, time.time())  # their clock may be ahead
        with self.db.conn() as c:
            new = c.execute("INSERT OR IGNORE INTO messages (id, friend_id, mine, text, track, at) VALUES (?, ?, 0, ?, ?, ?)",
                            (m.id, f["id"], text, json.dumps(track) if track else None, at)).rowcount
            extra = extras(m.react and text in REACTIONS and bool(track), m.start if track else None, m.voice)
            if new and extra:
                c.execute("INSERT OR IGNORE INTO message_extra (id, data) VALUES (?, ?)", (m.id, json.dumps(extra)))
        if new:
            self.tell({"type": "friends", "chat": f["id"], "from": f["name"], "text": said(text, track, extra)})

    def _feed(self, f: dict, note: dict) -> None:
        try:
            d = FeedIn(**note)
        except (ValidationError, TypeError):
            return
        if d.at <= (f["feed_at"] or 0) or d.at > time.time() + 3600:
            return
        old = json.loads(f["feed"]) if f["feed"] else {}
        week = None
        if d.week:
            week = {"start": d.week.start, "minutes": d.week.minutes,
                    "songs": [{**s.track(), "plays": s.plays} for s in d.week.songs],
                    "artists": [{**a.model_dump(), "cover": a.cover if a.cover and COVER.match(a.cover) else None} for a in d.week.artists]}
        new = {"at": min(d.at, time.time()) if d.song else old.get("at"), "song": d.song.track() if d.song else old.get("song"), "week": week or old.get("week")}
        if d.pick:
            self.circles.picked(f, d.pick)
        self._set(f["id"], feed=json.dumps(new), feed_at=d.at)
        self.tell({"type": "friends"})

    async def listen(self, http: httpx.AsyncClient) -> None:
        """One connection to the relay, until who we listen to changes or it drops."""
        topics = self._listening_to()
        self._changed.clear()
        since = int(max(self.me["since"] - 60, time.time() - KEPT_FOR))
        url = f"{self.relay}/{','.join(topics)}/json"
        async with http.stream("GET", url, params={"since": since}) as r:
            if r.status_code != 200:
                raise httpx.HTTPError(f"status {r.status_code}")
            self.connected, self.error = True, None
            lines = r.aiter_lines()
            changed = asyncio.create_task(self._changed.wait())
            line = None
            try:
                while True:
                    line = asyncio.ensure_future(anext(lines))
                    await asyncio.wait({line, changed}, return_when=asyncio.FIRST_COMPLETED)
                    if changed.done():
                        return
                    try:
                        d = json.loads(line.result())
                    except StopAsyncIteration:
                        return
                    except ValueError:
                        continue
                    if d.get("event") != "message" or d.get("id") in self._seen or d.get("topic") not in topics:
                        continue
                    self._seen[d["id"]] = None
                    while len(self._seen) > 3000:
                        del self._seen[next(iter(self._seen))]
                    try:
                        self.receive(topics[d["topic"]], str(d.get("message") or ""))
                    except Exception:
                        log.exception("Friends: a note couldn't be read")
                    if self.me and float(d.get("time") or 0) > self.me["since"]:
                        self.me["since"] = min(float(d["time"]), time.time())
                        self._save()
            finally:
                self.connected = False
                changed.cancel()
                if line:
                    line.cancel()
                    await asyncio.gather(line, return_exceptions=True)

    async def _sending(self) -> None:
        async with self._client() as http:
            while True:
                try:
                    if self.me and self.allowed():
                        await asyncio.to_thread(self.circles.tick)
                        await asyncio.to_thread(self.together.tick)
                        await asyncio.to_thread(self.gifts.tick)
                        await self.send_waiting(http)
                except Exception:
                    log.exception("Friends: sending failed")
                self._work.clear()
                try:
                    await asyncio.wait_for(self._work.wait(), 5 if self._feed_due else 30)
                    await asyncio.sleep(.1)
                except asyncio.TimeoutError:
                    pass

    async def _receiving(self) -> None:
        wait = 5
        while True:
            if not self.me or not self.allowed():
                self._changed.clear()
                try:
                    await asyncio.wait_for(self._changed.wait(), 30)
                except asyncio.TimeoutError:
                    pass
                continue
            try:
                async with self._client() as http:
                    await self.listen(http)
                wait = 5
                if not self._changed.is_set():
                    await asyncio.sleep(2)  # the relay hung up
            except httpx.HTTPError as e:
                self.error = "Can't reach the message service. Pulsar keeps trying."
                log.info("Friends: not connected (%s)", type(e).__name__)
                await asyncio.sleep(wait)
                wait = min(wait * 2, 600)
            except Exception:
                log.exception("Friends: listening failed")
                await asyncio.sleep(60)

    async def background(self) -> None:
        await asyncio.gather(self._sending(), self._receiving())
