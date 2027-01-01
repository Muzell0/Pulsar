"""Your own files after they moved: a new PC, another folder, a renamed drive.

A file's id comes from where it is, so a file somewhere else is a new song to Pulsar, and your likes,
playlists, stars and plays would all point at one that isn't there. The scan remembers files it can't
find anymore (old_files). When one shows up in another place, its old id becomes the new one everywhere.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import sqlite3
import time
from collections import defaultdict
from pathlib import Path

from . import keep
from .db import Database, _fold

log = logging.getLogger("pulsar.relink")

CLOSE = 2.0  # seconds two readings of one file's length may differ
OLD = re.compile(r"local:[0-9a-f]{16}")
COLUMNS = "id, path, title, artists, album, duration"


def _parts(path: str) -> list[str]:
    return [p.casefold() for p in re.split(r"[\\/]+", path) if p]


def _found(old: list, new: list) -> dict[str, str]:
    """{old id: new id} for the files that are surely the same: the same name or the same tags, as long, and
    the folder or title fits too."""
    names, tags = defaultdict(list), defaultdict(list)
    tag = lambda r: (_fold(r["title"]), _fold((json.loads(r["artists"]) or [""])[0]), _fold(r["album"] or ""))  # noqa: E731
    for r in new:
        names[_parts(r["path"])[-1]].append(r)
        tags[tag(r)].append(r)
    out = {}
    for o in old:
        parts, t = _parts(o["path"]), tag(o)

        def fits(r) -> tuple:
            """How many folders the two paths share from the end, then whether the title is the same."""
            n = 0
            for a, b in zip(reversed(parts), reversed(_parts(r["path"]))):
                if a != b:
                    break
                n += 1
            return n, tag(r) == t
        as_long = lambda r: abs((o["duration"] or 0) - (r["duration"] or 0)) <= CLOSE  # noqa: E731, B023
        by_id = {r["id"]: r for r in names[parts[-1]]}

        def alike(i: str) -> bool:
            """The tags don't say: fine when they were edited a little, or when neither file has any and they're exactly as long.
            CD1/01.mp3 is in every second album."""
            r = by_id[i]
            bare = lambda x: _fold(x["title"]) == _fold(Path(_parts(x["path"])[-1]).stem)  # noqa: E731
            return abs((o["duration"] or 0) - (r["duration"] or 0)) < .05 if bare(o) or bare(r) else tag(r)[0] == t[0]
        same = [(fits(r), r["id"]) for r in names[parts[-1]] if as_long(r)]
        same = [x for x in same if x[0][1] or x[0][0] > 1 and alike(x[1])] or ([(fits(r), r["id"]) for r in tags[t] if as_long(r)] if t[1] else [])
        if same:
            out[o["id"]] = max(same)[1]
    return out


def _rename(c: sqlite3.Connection, ids: dict[str, str]) -> None:
    """One library, with the new ids in place of the old ones, wherever they are."""
    fix = lambda s: OLD.sub(lambda m: ids.get(m[0], m[0]), s)  # noqa: E731
    fix_blob = lambda b: keep.pack(json.loads(fix(json.dumps(keep.unpack(b)))))  # noqa: E731
    now, marks = time.time(), ",".join("?" * len(ids))
    liked = [r[0] for r in c.execute(f"SELECT id FROM likes WHERE id IN ({marks})", list(ids))]
    lists = [r[0] for r in c.execute(f"SELECT DISTINCT playlist_id FROM playlist_items WHERE track_id IN ({marks})", list(ids))]
    for (table,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
        if table in ("local_tracks", "old_files", "sync_gone", "sync_back"):
            continue
        cols = [f'"{r[1]}"' for r in c.execute(f"PRAGMA table_info({table})")]
        rows = c.execute(f"SELECT rowid, {', '.join(cols)} FROM {table} WHERE {' OR '.join(f'{k} LIKE ?' for k in cols)}", ["%local:%"] * len(cols)).fetchall()
        for rowid, *values in rows:
            new = [fix(v) if isinstance(v, str) else v for v in values]
            if new != values and not c.execute(f"UPDATE OR IGNORE {table} SET {', '.join(f'{k} = ?' for k in cols)} WHERE rowid = ?", (*new, rowid)).rowcount:
                c.execute(f"DELETE FROM {table} WHERE rowid = ?", (rowid,))  # the new one has this already
    for table, blob in (("trash", "data"), ("playlist_days", "items")):
        for rowid, data in c.execute(f"SELECT rowid, {blob} FROM {table}").fetchall():
            c.execute(f"UPDATE {table} SET {blob} = ? WHERE rowid = ?", (fix_blob(data), rowid))
    if r := c.execute("SELECT value FROM keep_kv WHERE key = 'capsules'").fetchone():
        capsules = json.loads(r[0])
        for k in capsules.values():
            if k.get("whole"):
                k["whole"] = base64.b64encode(fix_blob(base64.b64decode(k["whole"]))).decode()
        c.execute("UPDATE keep_kv SET value = ? WHERE key = 'capsules'", (json.dumps(capsules),))
    # Your other PC has to hear that the old ones are gone, or it sends them back.
    c.executemany("INSERT OR REPLACE INTO sync_gone (kind, id, at) VALUES ('like', ?, ?)", [(i, now) for i in liked])
    c.executemany("UPDATE playlists SET updated_at = ? WHERE id = ? AND origin != 'spotify-sync'", [(now, i) for i in lists])


def relink(db: Database) -> int:
    """Looks for files that moved and points every profile's library at where they are now. Returns how many it found."""
    with db.conn() as c:
        c.execute("DELETE FROM old_files WHERE id IN (SELECT id FROM local_tracks)")  # back where they were
        old = c.execute(f"SELECT {COLUMNS} FROM old_files").fetchall()
        ids = _found(old, c.execute(f"SELECT {COLUMNS} FROM local_tracks").fetchall()) if old else {}
    if not ids:
        return 0
    owner = db.shared or db.path
    for path in (*(owner.parent / "profiles").glob("*/pulsar.db"), owner):
        c = sqlite3.connect(path, timeout=30)
        try:
            for some in range(0, len(ids), 500):
                _rename(c, dict(list(ids.items())[some:some + 500]))
            if path == owner:  # last: cut off before this, the next scan does all of it again
                c.executemany("DELETE FROM old_files WHERE id = ?", [(i,) for i in ids])
            c.commit()
        finally:
            c.close()
    db.on_moved()
    log.info("Found %d of your files in a new place", len(ids))
    return len(ids)
