"""Concerts you've been to: who, when, where, a few words and your photos. They show on your timeline.
Also turns a show that's coming up into a calendar file."""
from __future__ import annotations

import datetime as dt
import json
import re
import time
import uuid

MAX_PHOTOS = 12
SCHEMA = """
CREATE TABLE IF NOT EXISTS gigs (
    id TEXT PRIMARY KEY,
    artist TEXT NOT NULL,
    day TEXT NOT NULL,          -- 2026-12-23
    venue TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    photos TEXT NOT NULL DEFAULT '[]',
    added_at REAL NOT NULL
);
"""
FIELDS = ("artist", "day", "venue", "city", "note")


class Gigs:
    def __init__(self, db, folder):
        self.db, self.folder = db, folder     # db: () -> Database

    def all(self, coming: bool | None = False) -> list[dict]:
        """The ones you've been to. coming=True: the ones you're going to, soonest first. None: both."""
        today = dt.date.today().isoformat()
        with self.db().conn() as c:
            rows = [{**dict(r), "photos": json.loads(r["photos"])} for r in c.execute("SELECT * FROM gigs ORDER BY day DESC, added_at DESC")]
        return rows if coming is None else [g for g in rows[::-1] if g["day"] >= today] if coming else [g for g in rows if g["day"] <= today]

    def get(self, gid: str) -> dict | None:
        return next((g for g in self.all(None) if g["id"] == gid), None)

    def save(self, values: dict, gid: str | None = None) -> dict:
        v = [str(values.get(k) or "").strip() for k in FIELDS]
        with self.db().conn() as c:
            if gid:
                c.execute(f"UPDATE gigs SET {', '.join(f'{k} = ?' for k in FIELDS)} WHERE id = ?", (*v, gid))
            else:
                gid = uuid.uuid4().hex
                c.execute(f"INSERT INTO gigs (id, {', '.join(FIELDS)}, added_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (gid, *v, time.time()))
        return self.get(gid)

    def _photos(self, gid: str, photos: list[str]) -> None:
        with self.db().conn() as c:
            c.execute("UPDATE gigs SET photos = ? WHERE id = ?", (json.dumps(photos), gid))

    def add_photo(self, gid: str, data: bytes) -> dict:
        from .keep import save_cover
        g = self.get(gid)
        if not g:
            raise ValueError("That concert isn't in your list anymore")
        if len(g["photos"]) >= MAX_PHOTOS:
            raise ValueError(f"{MAX_PHOTOS} photos is the most for one concert")
        name = save_cover(self.folder, data).rsplit("/", 1)[1]
        self._photos(gid, [*g["photos"], name])
        return self.get(gid)

    def drop_photo(self, gid: str, name: str) -> dict | None:
        g = self.get(gid)
        if g and name in g["photos"]:
            self._photos(gid, [p for p in g["photos"] if p != name])
            (self.folder / name).unlink(missing_ok=True)
        return self.get(gid)

    def delete(self, gid: str) -> None:
        g = self.get(gid)
        if g:
            for p in g["photos"]:
                (self.folder / p).unlink(missing_ok=True)
            with self.db().conn() as c:
                c.execute("DELETE FROM gigs WHERE id = ?", (gid,))


# ---- shows for your calendar ----
def _line(name: str, value: str) -> str:
    value = re.sub(r"([\\;,])", r"\\\1", value).replace("\r", "").replace("\n", "\\n")
    raw, out = f"{name}:{value}", []
    while len(raw.encode()) > 73:  # a line holds 75 bytes, the rest goes on the next one after a space
        n = 73
        while len(raw[:n].encode()) > 73:
            n -= 1
        out.append(raw[:n])
        raw = " " + raw[n:]
    return "\r\n".join([*out, raw])


def calendar(show: dict, now: dt.datetime | None = None) -> str:
    """One show as an .ics file. Times are the venue's own clock, like on the ticket."""
    now = now or dt.datetime.now(dt.timezone.utc)
    day = dt.date.fromisoformat(show["day"])
    if m := re.match(r"(\d\d):(\d\d)", show.get("time") or ""):
        start = dt.datetime.combine(day, dt.time(int(m[1]), int(m[2])))
        when = [f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{start + dt.timedelta(hours=3):%Y%m%dT%H%M%S}"]
    else:
        when = [f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + dt.timedelta(days=1):%Y%m%d}"]
    about = "\n".join(x for x in (show.get("name"), f"With {', '.join(show['with'])}" if show.get("with") else "", show.get("url")) if x)
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Pulsar//Concerts//EN", "BEGIN:VEVENT", _line("UID", f"{show['id']}@pulsar"),
                        f"DTSTAMP:{now:%Y%m%dT%H%M%SZ}", *when, _line("SUMMARY", show["artist"]),
                        _line("LOCATION", ", ".join(x for x in (show.get("venue"), show.get("city")) if x)), _line("DESCRIPTION", about),
                        "BEGIN:VALARM", "ACTION:DISPLAY", _line("DESCRIPTION", show["artist"]), "TRIGGER:-P1D", "END:VALARM", "END:VEVENT", "END:VCALENDAR", ""])
