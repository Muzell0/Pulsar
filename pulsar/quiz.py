"""What the games ask: one famous song a day (the same for everyone), a lyric with a word missing, a song to put a year to, and bingo cards."""
from __future__ import annotations

import random
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

from .db import _fold

HITS = Path(__file__).parent / "web" / "hits.txt"    # year|title|artist, in an order that must not change: the day picks a line
FIRST = date(2026, 12, 1)                             # daily song number 1
STEP = 117                                            # shares no factor with the number of songs, so all get a turn


@lru_cache
def hits() -> list[dict]:
    return [{"year": int(y), "title": t, "artist": a} for y, t, a in (x.split("|") for x in HITS.read_text(encoding="utf-8").splitlines() if x)]


def daily(day: date) -> dict:
    n = (day - FIRST).days
    return {"number": n + 1, **hits()[(n * STEP + 40) % len(hits())]}


_SMALL = set("a an and are as at be been but by can cause do for from get got had has have he her his i if in is it its la let me my no not of oh on or our she so that the their them then there they this to uh up us was we were what when where who will with yeah you your na ooh ah hey im ill ive dont cant wont youre its thats".split())


def missing_word(lines: list[str], r: random.Random) -> dict | None:
    """{"at": which line, "line": with ____ in it, "answer", "choices": four words}"""
    said = lambda w: re.sub(r"[^\w'’-]", "", w).strip("'’-")
    plain = lambda w: _fold(said(w)).replace(" ", "")
    good = lambda w: len(plain(w)) > 2 and plain(w).isalpha() and plain(w) not in _SMALL
    pool = {plain(w): said(w).lower() for x in lines for w in x.split() if good(w)}
    seen, can = set(), []
    for i, x in enumerate(lines):
        k = _fold(x)
        if i and k not in seen and 4 <= len(x.split()) <= 12 and not re.search(r"[\[\](){}♪]", x):
            can += [(i, j) for j, w in enumerate(x.split()) if good(w) and sum(plain(v) == plain(w) for v in x.split()) == 1]
        seen.add(k)
    if not can:
        return None
    i, j = r.choice(can)
    words = lines[i].split()
    answer = plain(words[j])
    # words that could stand there: about as long, and with the same ending first
    near = sorted((w for w in pool if w not in {plain(x) for x in words}), key=lambda w: (w[-2:] != answer[-2:], abs(len(w) - len(answer)), r.random()))[:8]
    choices = [answer, *r.sample(near, min(3, len(near)))]
    if len(choices) < 4:
        return None
    r.shuffle(choices)
    words[j] = re.sub(re.escape(said(words[j])), "____", words[j])
    return {"at": i, "before": lines[i - 1], "line": " ".join(words), "whole": lines[i], "answer": pool[answer], "choices": [pool[c] for c in choices]}


class Bingo:
    """Cards of songs. A guest can only mark one that has played."""
    def __init__(self, tracks: list, r: random.Random | None = None):
        self.r = r or random.Random()
        seen: set = set()
        self.songs = [t for t in tracks if (k := (_fold(t.title), _fold((t.artists or [""])[0]))) not in seen and not seen.add(k)]
        self.size = 5 if len(self.songs) >= 32 else 4 if len(self.songs) >= 20 else 3
        if len(self.songs) < 12:
            raise ValueError("Bingo needs a playlist with at least 12 different songs")
        self.r.shuffle(self.songs)
        self.songs = self.songs[:self.size ** 2 * 2]   # few enough that cards fill up
        self.played: set[str] = set()
        self.cards: dict[str, list[str | None]] = {}
        self.marks: dict[str, set[int]] = {}
        self.won: list[str] = []

    def card(self, who: str) -> list[str | None]:
        if who not in self.cards:
            n = self.size ** 2
            picks: list = [t.id for t in self.r.sample(self.songs, n)]
            if n % 2:
                picks[n // 2] = None   # the free one
            self.cards[who], self.marks[who] = picks, ({n // 2} if n % 2 else set())
        return self.cards[who]

    def mark(self, who: str, at: int) -> bool:
        """True when this one makes a full line."""
        card, marks = self.card(who), self.marks[who]
        if not 0 <= at < len(card) or card[at] is None or at in marks:
            return False
        if card[at] not in self.played:
            raise ValueError("That one hasn't played yet")
        before = self.full(marks)
        marks.add(at)
        return self.full(marks) and not before

    def full(self, marks: set[int]) -> bool:
        s = range(self.size)
        rows = [*({r * self.size + c for c in s} for r in s), *({r * self.size + c for r in s} for c in s), {i * (self.size + 1) for i in s}, {(i + 1) * (self.size - 1) for i in s}]
        return any(x <= marks for x in rows)
