"""Party guests: people on your Wi-Fi scan a code, add songs, and vote on what's next. No app, no account.

Each party has its own code in the link. It only opens what's here: seeing the queue, searching, adding and
voting. It never lets anyone into the rest of Pulsar, and it stops working when the party ends (or after 12
hours, or when Pulsar restarts).
"""
from __future__ import annotations

import hmac
import secrets
import time
import uuid
from typing import Callable

from .models import Track
from .quiz import Bingo

LASTS = 12 * 3600
MAX_GUESTS = 60
HERE = 120              # seconds without a word from someone's phone before they don't count for skipping
SHOWN = 20              # upcoming songs guests see and vote on


class PartyError(Exception):
    pass


class Party:
    def __init__(self, player, tell: Callable[[dict], None] = lambda msg: None):
        self.player, self.tell = player, tell
        self.on = False
        self._reset()

    def _reset(self) -> None:
        self.code = ""
        self.started = 0.0
        self.guests: dict[str, dict] = {}      # their secret -> {id, name, seen, asked_at}
        self.wanted: dict[str, dict] = {}      # track id -> {by, name, at}: put in by a guest
        self.votes: dict[str, dict[str, int]] = {}
        self.asking: list[dict] = []           # waiting for the host's yes
        self.skips: tuple[str, set] = ("", set())
        self._found: dict[str, Track] = {}
        self.bingo: Bingo | None = None
        self.out: set[str] = set()             # names the host took out

    # ---- the host ----
    def start(self) -> None:
        if not self.running():
            self._reset()
            self.on, self.code, self.started = True, secrets.token_urlsafe(9), time.time()

    def running(self) -> bool:
        if self.on and time.time() - self.started > LASTS:
            self.stop()
        return self.on

    def stop(self) -> None:
        self.on = False
        self._reset()

    rules = {"ask": False, "most": 5, "skip": True}

    def set(self, ask: bool | None = None, most: int | None = None, skip: bool | None = None) -> None:
        self.rules = {**self.rules, **{k: v for k, v in (("ask", ask), ("most", most), ("skip", skip)) if v is not None}}
        if ask is False:
            for a in list(self.asking):
                self.answer(a["id"], True)

    def answer(self, aid: str, yes: bool) -> None:
        a = next((x for x in self.asking if x["id"] == aid), None)
        if not a:
            raise PartyError("That one was already answered")
        self.asking.remove(a)
        if yes:
            self._put(a["track"], a["by"], a["name"])

    def veto(self, tid: str) -> None:
        """The host takes a song out of what's coming."""
        i = next((i for i in range(self.player.index + 1, len(self.player.queue)) if self.player.queue[i].id == tid), None)
        if i is None:
            raise PartyError("That song isn't in the queue anymore")
        self.player.remove(i)
        self.wanted.pop(tid, None)
        self.votes.pop(tid, None)

    def take_out(self, gid: str) -> None:
        for secret, g in list(self.guests.items()):
            if g["id"] == gid:
                self.out.add(g["name"].casefold())
                del self.guests[secret]
                self.asking = [a for a in self.asking if a["by"] != gid]
                for v in self.votes.values():
                    v.pop(gid, None)

    # ---- bingo ----
    def start_bingo(self, tracks: list[Track], source: dict | None = None) -> None:
        """Everyone gets a card, and the songs start playing in a mixed order."""
        try:
            self.bingo = Bingo([t for t in tracks if not self.player.blocked(t)])
        except ValueError as e:
            raise PartyError(str(e))
        self.player.play(self.bingo.songs, start=0, shuffle=False, source=source)

    def heard(self, track: Track) -> None:
        if self.on and self.bingo:
            self.bingo.played.add(track.id)

    def mark(self, g: dict, at: int) -> dict:
        if not self.bingo:
            raise PartyError("The bingo is over")
        try:
            won = self.bingo.mark(g["id"], at)
        except ValueError as e:
            raise PartyError(str(e))
        if won:
            self.bingo.won.append(g["name"])
            self.tell({"type": "guests", "bingo": g["name"], "place": len(self.bingo.won)})
        return {"said": "Bingo!" if won else ""}

    def _card(self, g: dict) -> dict | None:
        b = self.bingo
        if not b:
            return None
        names, marks = {t.id: t for t in b.songs}, b.marks
        return {"size": b.size, "won": b.won, "songs": [{"title": names[x].title, "artist": (names[x].artists or [""])[0], "on": i in marks[g["id"]]} if x else {"title": "Free", "artist": "", "on": True} for i, x in enumerate(b.card(g["id"]))]}

    # ---- guests ----
    def check(self, code: str) -> None:
        if not self.running() or not hmac.compare_digest(code.encode(), self.code.encode()):
            raise PartyError("This party is over, or the link isn't whole. Scan the code again.")

    def join(self, name: str) -> dict:
        name = " ".join(name.split())[:24]
        if not name:
            raise PartyError("Type your name first")
        if name.casefold() in self.out:
            raise PartyError("The host took you out of this party")
        if len(self.guests) >= MAX_GUESTS:
            raise PartyError("The party is full")
        if any(g["name"].casefold() == name.casefold() for g in self.guests.values()):
            raise PartyError("Someone here has that name already. Add a letter or two.")
        secret = secrets.token_urlsafe(16)
        self.guests[secret] = {"id": uuid.uuid4().hex[:10], "name": name, "seen": time.time(), "asked_at": 0.0}
        self.tell({"type": "guests", "joined": name})
        return {"you": secret}

    def guest(self, secret: str) -> dict:
        g = self.guests.get(secret)
        if not g:
            raise PartyError("Join the party first")
        g["seen"] = time.time()
        return g

    def may_search(self, g: dict) -> None:
        if time.time() - g["asked_at"] < .7:
            raise PartyError("One search at a time")
        g["asked_at"] = time.time()

    def _coming(self) -> list[Track]:
        p = self.player
        return p.queue[p.index + 1:p.index + 1 + 200] if p.queue else []

    def found(self, tracks: list[Track]) -> list[dict]:
        """A search's answers. Guests can only add what a search here found: never a file, never a made-up name."""
        tracks = [t for t in tracks if not self.player.blocked(t)][:15]
        for t in tracks:
            self._found.pop(t.id, None)
            self._found[t.id] = t
        while len(self._found) > 2000:
            del self._found[next(iter(self._found))]
        return [self.shown(t) for t in tracks]

    def add(self, g: dict, tid: str) -> dict:
        track = self._found.get(tid)
        if not track:
            raise PartyError("Search for it again, then add it")
        if why := self.player.blocked(track):
            raise PartyError(str(why))
        coming = self._coming()
        if self.player.current and self.player.current.id == track.id:
            raise PartyError("That one is on right now")
        if any(t.id == track.id for t in coming[:SHOWN]):
            self.vote(g, track.id, 1)
            return {"said": "It's already coming up, so that's a vote for it"}
        if any(a["track"].id == track.id for a in self.asking):
            raise PartyError("Someone asked for that one already")
        ids = {t.id for t in coming}
        mine = sum(1 for tid, w in self.wanted.items() if w["by"] == g["id"] and tid in ids) + sum(1 for a in self.asking if a["by"] == g["id"])
        if mine >= self.rules["most"]:
            raise PartyError(f"You have {mine} songs waiting. Let one of them play first.")
        if self.rules["ask"]:
            self.asking.append({"id": uuid.uuid4().hex[:10], "track": track, "by": g["id"], "name": g["name"]})
            self.tell({"type": "guests", "asks": g["name"], "title": track.title})
            return {"said": "Asked the host for it"}
        self._put(track, g["id"], g["name"])
        self.tell({"type": "guests", "added": g["name"], "title": track.title})
        return {"said": "It's in the queue"}

    def _put(self, track: Track, by: str, name: str) -> None:
        self.wanted[track.id] = {"by": by, "name": name, "at": time.time()}
        if not any(t.id == track.id for t in self._coming()):
            self.player.add([track])
        self.arrange()

    def vote(self, g: dict, tid: str, way: int) -> None:
        """way: 1 for, -1 against, 0 takes yours back. When most of the room is against a song, it goes."""
        if not any(t.id == tid for t in self._coming()[:SHOWN]):
            raise PartyError("That song isn't coming up anymore")
        v = self.votes.setdefault(tid, {})
        if way:
            v[g["id"]] = 1 if way > 0 else -1
        else:
            v.pop(g["id"], None)
        if -sum(v.values()) >= self._most():
            self.veto(tid)
        else:
            self.arrange()

    def _most(self) -> int:
        """More than half of who's here, and never one person alone."""
        here = sum(1 for g in self.guests.values() if time.time() - g["seen"] < HERE)
        return max(2, here // 2 + 1)

    def skip(self, g: dict) -> dict:
        now = self.player.current
        if not self.rules["skip"] or not now:
            raise PartyError("Skipping is up to the host")
        if self.skips[0] != now.id:
            self.skips = (now.id, set())
        self.skips[1].add(g["id"])
        if len(self.skips[1]) >= self._most():
            self.skips = ("", set())
            self.player.next()
            return {"said": "Skipped"}
        return {"said": f"{self._most() - len(self.skips[1])} more to skip it"}

    def arrange(self) -> None:
        """Songs guests asked for or voted on go first: most votes, then who asked first. The rest keeps its order."""
        coming = self._coming()
        ids = {t.id for t in coming}
        self.wanted = {k: w for k, w in self.wanted.items() if k in ids}
        self.votes = {k: v for k, v in self.votes.items() if k in ids and v}
        score = {k: sum(v.values()) for k, v in self.votes.items()}
        place = {t.id: i for i, t in enumerate(coming)}
        first = [k for k in dict.fromkeys([*self.wanted, *score]) if score.get(k, 0) > 0 or (k in self.wanted and score.get(k, 0) == 0)]
        first.sort(key=lambda k: (-score.get(k, 0), self.wanted[k]["at"] if k in self.wanted else 0, place[k]))
        last = [k for k in score if score[k] < 0]
        self.player.lead(first, last)

    # ---- what's shown ----
    def songs(self, me: str = "") -> list[dict]:
        out = []
        for t in self._coming()[:SHOWN]:
            v = self.votes.get(t.id, {})
            w = self.wanted.get(t.id)
            out.append({**self.shown(t), "votes": sum(v.values()), "mine": v.get(me, 0), "by": w["name"] if w else ""})
        return out

    @staticmethod
    def shown(t: Track) -> dict:
        """What a guest may know about a song: nothing about your files or library."""
        return {"id": t.id, "source": t.source, "title": t.title, "artists": t.artists, "duration": t.duration,
                "cover": t.cover if (t.cover or "").startswith("https://") else None}

    def for_guest(self, g: dict) -> dict:
        now = self.player.current
        if self.bingo:  # knowing the song is the game, so the phone doesn't say it
            return {"name": g["name"], "bingo": self._card(g), "now": None, "playing": self.player.playing, "next": [], "asking": [], "ask": False, "skip": {"on": False, "votes": 0, "of": 0, "mine": False}, "guests": len(self.guests)}
        return {"name": g["name"], "now": self.shown(now) if now else None, "playing": self.player.playing, "next": self.songs(g["id"]),
                "asking": [self.shown(a["track"]) for a in self.asking if a["by"] == g["id"]], "ask": self.rules["ask"],
                "skip": {"on": self.rules["skip"] and bool(now), "votes": len(self.skips[1]) if now and self.skips[0] == now.id else 0, "of": self._most(),
                         "mine": bool(now) and self.skips[0] == now.id and g["id"] in self.skips[1]},
                "guests": len(self.guests)}

    def for_host(self) -> dict:
        if not self.running():
            return {"on": False, "rules": self.rules}
        now = time.time()
        return {"on": True, "code": self.code, "rules": self.rules, "next": self.songs(), "bingo": self.bingo and {"won": self.bingo.won, "played": len(self.bingo.played), "of": len(self.bingo.songs)},
                "guests": [{"id": g["id"], "name": g["name"], "here": now - g["seen"] < HERE} for g in self.guests.values()],
                "asking": [{"id": a["id"], "name": a["name"], "track": self.shown(a["track"])} for a in self.asking]}
