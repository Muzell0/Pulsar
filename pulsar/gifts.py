"""Things friends give each other, on top of friends.py: mixtapes, an album swap, playlist battles and voice notes.

A note on the relay holds under 3 KB, so anything bigger goes as a parcel: packed, cut into pieces, and put together
again on the other side. Every piece is confirmed like a message, so a parcel arrives whole or keeps being sent.

A battle is run by the PC of whoever made the group, because everyone in it is that person's friend. Songs and votes
go only there, and nobody hears whose song is whose before the end. (That PC knows, but doesn't show it.)
"""
from __future__ import annotations

import base64
import json
import random
import subprocess
import time
import uuid
import zlib
from collections import Counter
from pathlib import Path

from .circles import HEX32
from .sources.tools import ffmpeg_path

PIECE = 2200
MOST_PIECES = 16
MAX_TAPE = 30           # songs
MAX_KEPT = 60           # tapes, battles
VOICE_SECONDS = 12
SEND_DAYS, VOTE_DAYS = 3, 2
TELL_EVERY = 30         # seconds for each person in the group: how soon a battle's numbers go out again (the relay counts notes)
DAY = 86400
THEMES = ["Best opening song", "Songs for driving at night", "Guilty pleasures", "Best cover version", "The saddest song you know", "One hit wonders", "Songs with a color in the title",
          "Best song from the year you were born", "Songs that sound like summer", "Best bassline", "Songs to start a party", "A song nobody here knows", "Best last song on an album",
          "Songs for a rainy day", "Best song under two minutes", "Songs from a movie or a game", "Best guitar solo", "Songs you'd fight someone over", "Best comeback", "A song from another language"]


class Gifts:
    def __init__(self, friends):
        self.f = friends
        self.voices: Path = friends.path.parent / "voices"
        self._told: dict[str, float] = {}   # battle -> when its numbers last went to everyone

    # ---- parcels ----
    def _send(self, fid: str, what: dict) -> None:
        raw = base64.b64encode(zlib.compress(json.dumps(what, separators=(",", ":"), ensure_ascii=False).encode(), 9)).decode()
        parts = [raw[i:i + PIECE] for i in range(0, len(raw), PIECE)]
        if len(parts) > MOST_PIECES:
            raise self._no("That's too big to send. Use fewer songs or shorter notes.")
        pid = uuid.uuid4().hex
        for i, d in enumerate(parts):
            self.f._send(fid, {"k": "gift", "p": pid, "i": i, "of": len(parts), "d": d})

    def _no(self, text: str) -> Exception:
        from .friends import FriendError
        return FriendError(text)

    def note(self, f: dict, note: dict) -> bool:
        if note.get("k") != "gift":
            return False
        pid, i, of, d = str(note.get("p")), note.get("i"), note.get("of"), note.get("d")
        if not (HEX32.match(pid) and type(i) is int and type(of) is int and 0 <= i < of <= MOST_PIECES and isinstance(d, str) and len(d) <= PIECE):
            return True
        # pieces that came before Pulsar was closed are kept, because the other side stops sending them once they're confirmed
        kept = self.f.circles.kv("parcels")
        if pid in kept.get("done", []):
            self.f._confirm(f["id"], note)
            return True
        waiting = {k: v for k, v in kept.get("open", {}).items() if time.time() - v["at"] < 15 * DAY}
        if pid not in waiting and len(waiting) >= 40:
            return True
        p = waiting.setdefault(pid, {"from": f["id"], "at": time.time(), "of": of, "parts": {}})
        if p["from"] != f["id"] or p["of"] != of:
            return True
        p["parts"][str(i)] = d
        whole = len(p["parts"]) == of
        if whole:
            waiting.pop(pid)
        self.f.circles._put("parcels", {"open": waiting, "done": [*kept.get("done", []), pid][-300:] if whole else kept.get("done", [])})
        self.f._confirm(f["id"], note)
        if whole:
            try:
                z = zlib.decompressobj()
                what = json.loads(z.decompress(base64.b64decode("".join(p["parts"][str(n)] for n in range(of)), validate=True), 300_000))
                handler = {"tape": self._tape_from, "opened": self._tape_opened, "swap": self._swap_from, "rate": self._rated, "battle": self._battle_from, "enter": self._entered,
                           "vote": self._voted, "voice": self._voice_from}.get(what.get("t"))
                if handler:
                    handler(f, what)
            except (ValueError, KeyError, TypeError, AttributeError, zlib.error, RecursionError):
                pass  # not something this version knows
        return True

    # ---- pieces everything uses ----
    @staticmethod
    def _song(raw) -> dict:
        from .friends import SongIn
        t = SongIn(**raw).track()
        if not t:
            raise ValueError
        return t

    def _tracks(self, tracks) -> list[dict]:
        from .friends import slim
        return [slim(t) for t in tracks]

    def _get(self, key: str) -> dict:
        return self.f.circles.kv(key)

    def _put(self, key: str, all_: dict) -> None:
        self.f.circles._put(key, dict(sorted(all_.items(), key=lambda x: x[1].get("at", 0))[-MAX_KEPT:]))

    # ---- mixtapes ----
    def send_tape(self, fid: str, name: str, note: str, look: int, sides: list[list[tuple]]) -> dict:
        """sides: two lists of (track, what's written next to it)."""
        self.f._on()
        f = self.f._get(fid)
        if f["state"] != "friend":
            raise self._no("You can send it once they've said yes")
        if not name.strip() or not any(sides) or sum(map(len, sides)) > MAX_TAPE:
            raise self._no(f"A tape needs a name and 1 to {MAX_TAPE} songs")
        d = {"t": "tape", "id": uuid.uuid4().hex, "at": time.time(), "name": name.strip()[:60], "note": note.strip()[:600], "look": look,
             "sides": [[{**s, "w": w.strip()[:140]} for s, (_, w) in zip(self._tracks([t for t, _ in side]), side)] for side in sides]}
        self._send(fid, d)
        return self._keep_tape(d, {"to": fid, "who": f["name"]})

    def _keep_tape(self, d: dict, more: dict) -> dict:
        sides = [[{**self._song(s), "w": str(s.get("w") or "")[:140]} for s in side[:MAX_TAPE]] for side in d["sides"][:2]]
        tape = {"id": d["id"], "at": min(float(d["at"]), time.time()), "name": str(d["name"])[:60], "note": str(d["note"])[:600], "look": int(d["look"]) % 6, "sides": [*sides, [], []][:2], "opened": None, **more}
        self._put("tapes", {**self._get("tapes"), d["id"]: tape})
        return tape

    def _tape_from(self, f: dict, d: dict) -> None:
        if not HEX32.match(str(d["id"])) or d["id"] in self._get("tapes"):
            return
        tape = self._keep_tape(d, {"from": f["id"], "who": f["name"]})
        self.f.tell({"type": "friends", "gift": f"{f['name']} made you a mixtape: {tape['name']}", "href": f"#/tape/{tape['id']}", "ok": "Unwrap it"})

    def tapes(self) -> list[dict]:
        return sorted(self._get("tapes").values(), key=lambda t: -t["at"])

    def tape(self, tid: str) -> dict:
        t = self._get("tapes").get(tid)
        if not t:
            raise self._no("That tape isn't here anymore")
        return t

    def open_tape(self, tid: str) -> dict:
        t = self.tape(tid)
        if t.get("from") and not t["opened"]:
            t["opened"] = time.time()
            self._put("tapes", {**self._get("tapes"), tid: t})
            if self.f.me:
                self._send(t["from"], {"t": "opened", "id": tid})
        return t

    def _tape_opened(self, f: dict, d: dict) -> None:
        all_ = self._get("tapes")
        if (t := all_.get(d["id"])) and t.get("to") == f["id"] and not t["opened"]:
            t["opened"] = time.time()
            self._put("tapes", all_)
            self.f.tell({"type": "friends", "gift": f"{f['name']} unwrapped {t['name']}", "href": f"#/tape/{t['id']}", "ok": "Show"})

    def drop_tape(self, tid: str) -> None:
        self.tape(tid)
        self._put("tapes", {k: v for k, v in self._get("tapes").items() if k != tid})

    # ---- an album for an album ----
    def swaps(self, fid: str) -> list[dict]:
        return sorted((s for s in self._get("swaps").values() if s["friend"] == fid), key=lambda s: -s["at"])

    def give(self, fid: str, title: str, artist: str, album_id: str | None, cover: str | None, why: str) -> None:
        self.f._on()
        f = self.f._get(fid)
        if f["state"] != "friend":
            raise self._no("You can swap once they've said yes")
        mine = [s for s in self.swaps(fid) if s["mine"]]
        if mine and time.time() - mine[0]["at"] < 6 * DAY and mine[0]["stars"] is None:
            raise self._no(f"{f['name']} is still listening to {mine[0]['title']}. One album a week.")
        # an album is packed like a song, so it goes through the same checks: its picture and page id
        d = {"t": "swap", "id": uuid.uuid4().hex, "at": time.time(), "album": {"title": title, "artists": [artist], "album_id": album_id, "cover": cover}, "why": why.strip()[:280]}
        self._send(fid, d)
        self._keep_swap(fid, d, True)

    def _keep_swap(self, fid: str, d: dict, mine: bool) -> dict:
        a = self._song({**d["album"], "id": "yt:00000000000"})  # any id: it's only there to pass the checks
        s = {"id": d["id"], "friend": fid, "mine": mine, "at": min(float(d["at"]), time.time()), "title": a["title"], "artist": (a["artists"] or [""])[0], "album_id": a["album_id"], "cover": a["cover"],
             "why": str(d["why"])[:280], "stars": None, "said": ""}
        self._put("swaps", {**self._get("swaps"), d["id"]: s})
        return s

    def _swap_from(self, f: dict, d: dict) -> None:
        if not HEX32.match(str(d["id"])) or d["id"] in self._get("swaps"):
            return
        s = self._keep_swap(f["id"], d, False)
        self.f.tell({"type": "friends", "gift": f"{f['name']} gave you an album: {s['title']}", "href": f"#/swap/{f['id']}", "ok": "Show"})

    def rate(self, sid: str, stars: int, said: str) -> None:
        self.f._on()
        all_ = self._get("swaps")
        s = all_.get(sid)
        if not s or s["mine"]:
            raise self._no("That album isn't here anymore")
        s |= {"stars": max(1, min(5, stars)), "said": said.strip()[:280]}
        self._put("swaps", all_)
        self._send(s["friend"], {"t": "rate", "id": sid, "stars": s["stars"], "said": s["said"]})

    def _rated(self, f: dict, d: dict) -> None:
        all_ = self._get("swaps")
        s = all_.get(d["id"])
        if s and s["mine"] and s["friend"] == f["id"]:
            s |= {"stars": max(1, min(5, int(d["stars"]))), "said": str(d["said"])[:280]}
            self._put("swaps", all_)
            self.f.tell({"type": "friends", "gift": f"{f['name']} gave {s['title']} {s['stars']} of 5", "href": f"#/swap/{f['id']}", "ok": "Show"})

    # ---- battles ----
    def battles(self, gid: str) -> list[dict]:
        me = self.f.keys.public.hex() if self.f.keys else ""
        out = []
        for b in sorted((b for b in self._get("battles").values() if b["gid"] == gid), key=lambda b: -b["at"]):
            host = "in" in b
            v = {k: b[k] for k in ("id", "gid", "theme", "state", "ends", "at", "songs", "result", "sent", "votes", "people")}
            v |= {"host": host, "mine": b["in"].get(me) if host else b.get("mine"), "vote": b["by"].get(me) if host else b.get("vote"), "weekly": b.get("weekly", False)}
            if v["mine"] and v["songs"]:
                v["own"] = next((i for i, s in enumerate(v["songs"]) if s.get("id") == v["mine"].get("id") and s["title"] == v["mine"]["title"]), None)
            out.append(v)
        return out

    def start_battle(self, gid: str, theme: str = "", weekly: bool = False) -> None:
        self.f._on()
        g = self.f.circles.group(gid)
        if g["owner"] != self.f.keys.public.hex():
            raise self._no("Whoever made the group starts the battles, because their PC collects the songs")
        if any(b["state"] != "done" for b in self.battles(gid)):
            raise self._no("One battle at a time. Finish this one first.")
        had = {b["theme"] for b in self.battles(gid)}
        theme = theme.strip()[:80] or random.choice([t for t in THEMES if t not in had] or THEMES)
        now = time.time()
        b = {"id": uuid.uuid4().hex, "gid": gid, "theme": theme, "state": "songs", "at": now, "ends": now + SEND_DAYS * DAY, "songs": [], "result": [], "sent": 0, "votes": 0,
             "people": len(g["members"]), "in": {}, "by": {}, "order": [], "weekly": weekly}
        self._save_battle(b)
        self._announce(b)

    def _save_battle(self, b: dict) -> None:
        self._put("battles", {**self._get("battles"), b["id"]: b})
        self.f.tell({"type": "friends", "battle": b["gid"]})

    def _announce(self, b: dict) -> None:
        """Tell everyone in the group how the battle stands."""
        self._told[b["id"]] = time.time()
        g, me = self.f.circles.group(b["gid"]), self.f.keys.public.hex()
        for m in g["members"]:
            if m["id"] != me:
                self._send(m["id"], {"t": "battle", **{k: b[k] for k in ("id", "gid", "theme", "state", "at", "ends", "songs", "result", "sent", "votes", "people")}, "now": time.time()})

    def _battle_from(self, f: dict, d: dict) -> None:
        g = self.f.circles.group(str(d["gid"]))
        if g["owner"] != f["id"] or not HEX32.match(str(d["id"])) or d["state"] not in ("songs", "votes", "done"):
            return
        all_ = self._get("battles")
        old = all_.get(d["id"]) or {}
        if "in" in old or old.get("now", 0) > float(d["now"]):  # an older piece of news that came late
            return
        songs = [self._song(s) for s in d["songs"][:12]]
        result = [{"at": int(r["at"]), "who": str(r["who"])[:40], "votes": int(r["votes"])} for r in d["result"][:12]]
        if any(not 0 <= r["at"] < len(songs) for r in result):
            return
        all_[d["id"]] = {"id": d["id"], "gid": g["id"], "theme": str(d["theme"])[:80], "state": d["state"], "at": float(d["at"]), "ends": float(d["ends"]), "songs": songs, "result": result,
                         "sent": int(d["sent"]), "votes": int(d["votes"]), "people": int(d["people"]), "now": float(d["now"]), "mine": old.get("mine"), "vote": old.get("vote")}
        self._put("battles", all_)
        won = winners(result)
        ending = f"{d['theme']}: {' and '.join(won)} tied" if len(won) > 1 else f"{d['theme']}: {won[0]} won" if won else f"{d['theme']} is over"
        news = {"songs": f"{g['name']} has a battle: {d['theme']}. Send your song.", "votes": f"Time to vote: {d['theme']}", "done": ending}[d["state"]]
        self.f.tell({"type": "friends", "battle": g["id"], **({"gift": news, "href": f"#/battle/{g['id']}", "ok": "Show"} if old.get("state") != d["state"] else {})})

    def _battle(self, bid: str, state: str) -> dict:
        b = self._get("battles").get(bid)
        if not b:
            raise self._no("That battle isn't here anymore")
        if b["state"] != state:
            raise self._no("Too late, it's closed" if state == "songs" or b["state"] == "done" else "Voting hasn't started yet")
        return b

    def enter(self, bid: str, track) -> None:
        self.f._on()
        b, me = self._battle(bid, "songs"), self.f.keys.public.hex()
        song = self._tracks([track])[0]
        if "in" in b:
            b["in"][me] = self._song(song)
            self._moved(b)
        else:
            b["mine"] = self._song(song)
            self._save_battle(b)
            self._send(self.f.circles.group(b["gid"])["owner"], {"t": "enter", "id": bid, "song": song})

    def vote(self, bid: str, at: int) -> None:
        self.f._on()
        b, me = self._battle(bid, "votes"), self.f.keys.public.hex()
        view = next(v for v in self.battles(b["gid"]) if v["id"] == bid)
        if not 0 <= at < len(b["songs"]) or view.get("own") == at:
            raise self._no("Pick somebody else's song")
        if "in" in b:
            b["by"][me] = at
            self._moved(b)
        else:
            b["vote"] = at
            self._save_battle(b)
            self._send(self.f.circles.group(b["gid"])["owner"], {"t": "vote", "id": bid, "at": at})

    def _theirs(self, f: dict, d: dict, state: str) -> dict | None:
        b = self._get("battles").get(d["id"])
        ok = b and "in" in b and b["state"] == state and any(m["id"] == f["id"] for m in self.f.circles.group(b["gid"])["members"])
        return b if ok else None

    def _entered(self, f: dict, d: dict) -> None:
        if b := self._theirs(f, d, "songs"):
            b["in"][f["id"]] = self._song(d["song"])
            self._moved(b)

    def _voted(self, f: dict, d: dict) -> None:
        if (b := self._theirs(f, d, "votes")) and type(d["at"]) is int and 0 <= d["at"] < len(b["order"]) and b["order"][d["at"]] != f["id"]:
            b["by"][f["id"]] = d["at"]
            self._moved(b)

    def _moved(self, b: dict) -> None:
        """Somebody sent a song or a vote. When everyone has, it goes on by itself. Until then everyone hears the new numbers."""
        people = {m["id"] for m in self.f.circles.group(b["gid"])["members"]}
        b["people"], b["sent"], b["votes"] = len(people), len(people & set(b["in"])), len(people & set(b["by"]))
        b["fresh"] = True
        self._save_battle(b)
        if self._everyone(b):
            return self.next(b["id"])
        self._tell_numbers(b)

    def _everyone(self, b: dict) -> bool:
        """Whether everyone who's in the group now has sent a song, or voted."""
        people = {m["id"] for m in self.f.circles.group(b["gid"])["members"]}
        return len(b["in"]) > 1 and people <= set(b["in"]) if b["state"] == "songs" else people <= set(b["by"])

    def _tell_numbers(self, b: dict) -> None:
        if b.get("fresh") and time.time() - self._told.get(b["id"], 0) >= TELL_EVERY * b["people"]:
            b["fresh"] = False
            self._put("battles", {**self._get("battles"), b["id"]: b})
            self._announce(b)

    def next(self, bid: str) -> None:
        """The host's PC: close the songs and start the vote, or count the votes."""
        b = self._get("battles").get(bid)
        if not b or "in" not in b or b["state"] == "done":
            raise self._no("Only the PC of whoever made the group can do that")
        now = time.time()
        if b["state"] == "songs" and len(b["in"]) >= 2:
            b["order"] = random.sample(list(b["in"]), len(b["in"]))
            b |= {"state": "votes", "songs": [b["in"][w] for w in b["order"]], "ends": now + VOTE_DAYS * DAY}
        elif b["state"] == "songs" and now < b["ends"]:
            raise self._no("It takes at least two songs to vote")
        else:
            names, n = {m["id"]: m["name"] for m in self.f.circles.group(b["gid"])["members"]}, Counter(b["by"].values())
            b |= {"state": "done", "ends": now, "result": sorted(({"at": i, "who": names.get(w, "Someone who left"), "votes": n[i]} for i, w in enumerate(b["order"])), key=lambda r: -r["votes"])}
        b["fresh"] = False
        self._save_battle(b)
        self._announce(b)

    def end_battles(self, bid: str) -> None:
        """No new one every week anymore."""
        all_ = self._get("battles")
        if b := all_.get(bid):
            b["weekly"] = False
            self._put("battles", all_)

    def tick(self) -> None:
        from .friends import FriendError
        if not self.f.me:
            return
        now = time.time()
        for b in [b for b in self._get("battles").values() if "in" in b]:
            try:
                if b["state"] != "done" and (now >= b["ends"] or self._everyone(b)):  # everyone: whoever was missing left the group
                    self.next(b["id"])
                elif b["state"] != "done":
                    self._tell_numbers(b)
                elif b["state"] == "done" and b.get("weekly") and now >= b["at"] + 7 * DAY:
                    self.end_battles(b["id"])
                    self.start_battle(b["gid"], weekly=True)
            except FriendError:  # the group is gone
                pass

    # ---- voice notes ----
    def send_voice(self, fid: str, sound: bytes, text: str, track, start: float | None) -> dict:
        """Your voice, then the song. The voice goes first, so it's there when the message shows up."""
        self.f._on()
        small, seconds = squeeze(sound)
        m = self.f.write(fid, text, track, start=start, voice=seconds, first=lambda mid: self._send(fid, {"t": "voice", "id": mid, "d": base64.b64encode(small).decode()}))
        self._keep_voice(m["id"], small)
        return m

    def _keep_voice(self, mid: str, ogg: bytes) -> None:
        """Kept the way it came. It's turned into an MP3 when it's played, so one that can't be turned into one now isn't lost."""
        self.voices.mkdir(parents=True, exist_ok=True)
        (self.voices / f"{mid}.ogg").write_bytes(ogg)

    def _voice_from(self, f: dict, d: dict) -> None:
        raw = base64.b64decode(d["d"], validate=True)
        if HEX32.match(str(d["id"])) and raw[:4] == b"OggS" and not any((self.voices / f"{d['id']}{x}").exists() for x in (".mp3", ".ogg")):
            self._keep_voice(d["id"], raw)
            self.f.tell({"type": "friends", "chat": f["id"]})

    def voice(self, mid: str) -> Path | None:
        """As an MP3, which every phone can play. Until that works it's the way it came, which most can."""
        if not HEX32.match(mid):
            return None
        mp3, ogg = self.voices / f"{mid}.mp3", self.voices / f"{mid}.ogg"
        if not mp3.is_file() and ogg.is_file():
            try:
                out = _ffmpeg(["-f", "ogg", "-i", "pipe:0", "-t", str(VOICE_SECONDS + 1), "-c:a", "libmp3lame", "-b:a", "48k", "-f", "mp3", "pipe:1"], ogg.read_bytes())
                tmp = mp3.with_suffix(".tmp")
                tmp.write_bytes(out)
                tmp.replace(mp3)
                ogg.unlink(missing_ok=True)
            except (ValueError, OSError, subprocess.TimeoutExpired):
                return ogg if ogg.is_file() else mp3 if mp3.is_file() else None
        return mp3 if mp3.is_file() else None

    # ---- for the Friends page ----
    def status(self) -> dict:
        tapes = self.tapes()
        return {"tapes": [{k: t.get(k) for k in ("id", "name", "who", "look", "at", "opened", "from")} | {"songs": sum(map(len, t["sides"]))} for t in tapes],
                "swaps": [s for s in self._get("swaps").values() if not s["mine"] and s["stars"] is None],
                "given": [s for s in self._get("swaps").values() if s["mine"] and s["stars"] is None],
                "battles": {g["id"]: b[0]["state"] for g in self.f.circles.groups() if (b := self.battles(g["id"]))}}

    def forget_friend(self, fid: str) -> None:
        self._put("swaps", {k: v for k, v in self._get("swaps").items() if v["friend"] != fid})


def winners(result: list[dict]) -> list[str]:
    """Who won a battle: several when it's a tie, nobody when nobody voted."""
    most = max((r["votes"] for r in result), default=0)
    return [r["who"] for r in result if most and r["votes"] == most]


def _ffmpeg(args: list[str], data: bytes) -> bytes:
    if not (exe := ffmpeg_path()):
        raise ValueError("no ffmpeg")
    r = subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "pipe", *args], input=data, capture_output=True, timeout=30,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode or not r.stdout:
        raise ValueError("couldn't read the sound")
    return r.stdout


def squeeze(sound: bytes) -> tuple[bytes, float]:
    """A recording as small as speech gets (about 1 KB a second), and how long it is."""
    from .friends import FriendError
    try:
        pcm = _ffmpeg(["-i", "pipe:0", "-t", str(VOICE_SECONDS), "-ac", "1", "-ar", "16000", "-af", "highpass=f=90,loudnorm=I=-16:TP=-2", "-f", "s16le", "pipe:1"], sound)
        seconds = len(pcm) / 32000
        if seconds < .4:
            raise ValueError
        return _ffmpeg(["-f", "s16le", "-ar", "16000", "-ac", "1", "-i", "pipe:0", "-c:a", "libopus", "-b:a", "9k", "-application", "voip", "-frame_duration", "60", "-f", "ogg", "pipe:1"], pcm), round(seconds, 1)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        raise FriendError("Pulsar couldn't read that recording. Try again, a little longer.")
