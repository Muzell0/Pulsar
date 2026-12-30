"""Learning a language from songs: words you kept from the lyrics, as flash cards that come back just before you'd
forget them. A word you know waits longer each time; one you missed comes back in ten minutes."""
from __future__ import annotations

import json
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS vocab (
    id INTEGER PRIMARY KEY,
    word TEXT NOT NULL,
    lang TEXT NOT NULL,          -- the language it's in
    meaning TEXT NOT NULL,
    line TEXT NOT NULL,          -- where you met it
    line_meaning TEXT NOT NULL,
    track TEXT,
    at REAL,                     -- seconds into the song, when the lyrics are timed
    added REAL NOT NULL,
    due REAL NOT NULL,
    step INTEGER NOT NULL DEFAULT 0,
    UNIQUE (word, lang)
);
"""
DAY = 86400
WAITS = (DAY, 3 * DAY, 7 * DAY, 16 * DAY, 35 * DAY, 90 * DAY, 180 * DAY)
SOON = 600


def _row(r) -> dict:
    return {**{k: r[k] for k in ("id", "word", "lang", "meaning", "line", "line_meaning", "at", "due", "step")}, "track": json.loads(r["track"]) if r["track"] else None}


def all_of(db) -> list[dict]:
    with db.conn() as c:
        return [_row(r) for r in c.execute("SELECT * FROM vocab ORDER BY added DESC, id DESC")]


def add(db, word: str, lang: str, meaning: str, line: str, line_meaning: str, track: dict | None, at: float | None, now: float | None = None) -> int:
    now = now or time.time()
    word = word.strip().casefold() if lang != "de" else word.strip()  # German nouns keep their capital
    with db.conn() as c:
        c.execute("INSERT INTO vocab (word, lang, meaning, line, line_meaning, track, at, added, due) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                  "ON CONFLICT (word, lang) DO UPDATE SET meaning = excluded.meaning, line = excluded.line, line_meaning = excluded.line_meaning, track = excluded.track, at = excluded.at",
                  (word, lang, meaning, line, line_meaning, json.dumps(track) if track else None, at, now, now))
        return c.execute("SELECT id FROM vocab WHERE word = ? AND lang = ?", (word, lang)).fetchone()["id"]


def answer(db, wid: int, knew: bool, now: float | None = None) -> dict | None:
    now = now or time.time()
    with db.conn() as c:
        r = c.execute("SELECT step FROM vocab WHERE id = ?", (wid,)).fetchone()
        if not r:
            return None
        due = now + (WAITS[min(r["step"], len(WAITS) - 1)] if knew else SOON)
        c.execute("UPDATE vocab SET step = ?, due = ? WHERE id = ?", (r["step"] + 1 if knew else 0, due, wid))
        return _row(c.execute("SELECT * FROM vocab WHERE id = ?", (wid,)).fetchone())


def drop(db, wid: int):
    """Takes a word out. Returns what puts it back, or None."""
    with db.conn() as c:
        r = c.execute("SELECT * FROM vocab WHERE id = ?", (wid,)).fetchone()
        if not r:
            return None
        was = tuple(r)
        c.execute("DELETE FROM vocab WHERE id = ?", (wid,))

    def back():
        with db.conn() as c:
            c.execute(f"INSERT OR IGNORE INTO vocab VALUES ({', '.join('?' * len(was))})", was)
    return back
