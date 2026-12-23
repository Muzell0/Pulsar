"""Lyrics in your language, line by line, from Google's free translator. Only the words of the song are
sent, and each song is asked about once: the answer is kept on this PC."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging

import httpx

log = logging.getLogger("pulsar.translate")

URL = "https://translate.googleapis.com/translate_a/single"
MOST = 1800  # letters in one question

SCHEMA = """
CREATE TABLE IF NOT EXISTS translations (
    key TEXT NOT NULL,          -- the lyrics, hashed
    lang TEXT NOT NULL,
    was TEXT NOT NULL,          -- the language they were in
    lines TEXT NOT NULL,        -- JSON: '' where there's nothing to add
    PRIMARY KEY (key, lang)
);
"""


class NoTranslation(Exception):
    pass


async def _ask(http: httpx.AsyncClient, lines: list[str], to: str) -> tuple[list[str], str]:
    ask = lambda: http.post(URL, params={"client": "gtx", "sl": "auto", "tl": to, "dt": "t"}, data={"q": "\n".join(lines)}, timeout=15)
    try:
        try:
            r = await ask()
            r.raise_for_status()
        except httpx.HTTPError as e:  # now and then it drops one: ask once more
            log.info("The translator dropped a question: %r", e)
            await asyncio.sleep(1.2)
            r = await ask()
            r.raise_for_status()
        got = r.json()
        text, was = "".join(x[0] or "" for x in got[0]), str(got[2] or "")
    except (httpx.HTTPError, ValueError, TypeError, IndexError, KeyError) as e:
        log.warning("No translation: %r", e)
        raise NoTranslation("The translator didn't answer. Try again in a minute.") from e
    out = [x.strip() for x in text.split("\n")]
    if len(out) != len(lines):  # two lines came back as one: ask in halves until they fit
        if len(lines) == 1:
            return [" ".join(out)], was
        half = len(lines) // 2
        a, was = await _ask(http, lines[:half], to)
        b, _ = await _ask(http, lines[half:], to)
        return a + b, was
    return out, was


async def translate(db, http: httpx.AsyncClient, lines: list[str], to: str) -> dict:
    """{"from": "es", "lines": [...]}: one for each line, '' when it would say the same."""
    said = list(dict.fromkeys(x.strip() for x in lines if any(c.isalpha() for c in x)))  # a chorus is asked once
    if not said:
        return {"from": to, "lines": []}
    key = hashlib.sha256("\n".join(lines).encode()).hexdigest()
    with db.conn() as c:
        row = c.execute("SELECT was, lines FROM translations WHERE key = ? AND lang = ?", (key, to)).fetchone()
    if row:
        return {"from": row["was"], "lines": json.loads(row["lines"])}
    parts, size = [[]], 0
    for x in said:
        if parts[-1] and size + len(x) > MOST:
            parts.append([])
            size = 0
        parts[-1].append(x)
        size += len(x) + 1
    new: dict[str, str] = {}
    was = ""
    for p in parts:
        got, lang = await _ask(http, p, to)
        was = was or lang
        new |= dict(zip(p, got))
    out = [new.get(x.strip(), "") for x in lines]
    out = ["" if a.strip().casefold() == b.casefold() else b for a, b in zip(lines, out)]
    if was.split("-")[0] == to.split("-")[0]:
        out = []
    with db.conn() as c:
        c.execute("INSERT OR REPLACE INTO translations VALUES (?, ?, ?, ?)", (key, to, was, json.dumps(out)))
    return {"from": was, "lines": out}
