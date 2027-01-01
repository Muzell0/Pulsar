"""Finding a song by a line you remember, in the lyrics Pulsar has for the songs you have."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import unicodedata

from .lyrics import LyricsUnavailable, parse_lrc
from .models import Track

log = logging.getLogger("pulsar.words")
GAP = 1.0      # seconds between questions to LRCLIB, which is free and run by volunteers
MOST = 30


def plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).casefold().replace("'", "").replace("’", "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", s))


class Words:
    def __init__(self, db, lyrics):
        self.db, self.lyrics = db, lyrics     # db: () -> Database, for the profile that's on
        self.task: asyncio.Task | None = None
        self.stopped = ""                     # why getting them ended early

    def songs(self) -> dict[str, dict]:
        """{id: song}: everything you liked, put in a playlist or played, and your own files."""
        out: dict[str, dict] = {}
        with self.db().conn() as c:
            for table in ("history", "playlist_items", "likes"):
                for r in c.execute(f"SELECT track FROM {table}"):
                    t = json.loads(r["track"])
                    out[t["id"]] = t
        for t in self.db().local_tracks(limit=-1):  # last, so the songs you know come first when words are looked up
            out.setdefault(t.id, t.model_dump())
        return out

    def _have(self) -> dict[str, dict]:
        with self.db().conn() as c:
            return {r["track_id"]: dict(r) for r in c.execute("SELECT * FROM lyrics")}

    def status(self) -> dict:
        ids, have = self.songs().keys(), self._have()
        return {"songs": len(ids), "have": sum(i in have for i in ids), "getting": bool(self.task and not self.task.done()), "stopped": self.stopped}

    def search(self, q: str) -> list[dict]:
        """Songs with those words together in a line, then ones with all of them close together."""
        q = plain(q)
        words = q.split()
        if not words:
            return []
        songs, best = self.songs(), []
        for sid, row in self._have().items():
            if sid not in songs or not (row["synced"] or row["plain"]):
                continue
            lines = parse_lrc(row["synced"]) if row["synced"] else [{"t": None, "text": x} for x in (row["plain"] or "").splitlines()]
            lines = [x for x in lines if x["text"].strip()]
            flat = [plain(x["text"]) for x in lines]
            hit = next((i for i, x in enumerate(flat) if f" {q} " in f" {x} "), None)
            score = 3
            if hit is None:  # it can run over into the next line
                hit, score = next((i for i in range(len(flat) - 1) if f" {q} " in f" {flat[i]} {flat[i + 1]} "), None), 2
            if hit is None and len(words) > 2:
                hit, score = next((i for i in range(len(flat)) if set(words) <= set(f"{flat[i]} {flat[i + 1] if i + 1 < len(flat) else ''}".split())), None), 1
            if hit is not None:
                best.append((score, {**songs[sid], "line": lines[hit]["text"], "line_at": lines[hit]["t"]}))
        best.sort(key=lambda x: -x[0])
        return [t for _, t in best[:MOST]]

    def get_all(self) -> None:
        """Look up the words of every song you have that Pulsar hasn't looked up yet."""
        if not self.task or self.task.done():
            self.stopped = ""
            self.task = asyncio.create_task(self._get())

    def stop(self) -> None:
        if self.task:
            self.task.cancel()

    async def _get(self) -> None:
        songs, have = await asyncio.to_thread(self.songs), await asyncio.to_thread(self._have)
        failed = 0
        for sid, t in songs.items():
            if sid in have:
                continue
            try:
                await self.lyrics.get(Track(**t))
                failed = 0
            except LyricsUnavailable as e:
                failed += 1
                if failed == 5:
                    self.stopped = str(e)
                    return
            except Exception:
                log.exception("Couldn't look up the words of %s", sid)
            await asyncio.sleep(GAP)
