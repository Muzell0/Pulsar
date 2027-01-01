"""Your listening before Pulsar and in it, as one history: what other apps played for you (Spotify's
extended history, Google Takeout, Last.fm), and looking back over all of it by day, month and song.

Plays from other apps are kept as names, not songs: most of them will never be looked up on YouTube
Music. One is only looked up when you play it from here.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import re
import time
import zipfile
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from .db import COUNTS, _fold, skipped, song_key
from .importers import Wanted, _clean, match, when
from .models import Track
from .platforms import NAMES, platform_of

log = logging.getLogger("pulsar.past")

APPS = {**NAMES, "lastfm": "Last.fm"}
SAME = 600            # the same song this close together in two apps is one play told twice
MILESTONES = (50, 100, 250, 500, 1000, 2500, 5000)
STORY = 20            # plays: a year with fewer has no Wrapped yet
LATE = 14 * 86400     # seconds: how long a phone that was offline can take to tell Last.fm
LASTFM = "https://ws.audioscrobbler.com/2.0/"


class PastError(Exception):
    pass


@dataclass(slots=True)
class Play:
    at: float
    key: str
    title: str
    artist: str
    seconds: float
    app: str
    track: str | None = None   # the song itself as JSON, when Pulsar played it
    yt: str | None = None


# ---- reading other apps' files -----------------------------------------------------------
def _row(app, at, title, artist, album=None, seconds=None, yt=None) -> tuple | None:
    title, artist = _clean(title), _clean(re.sub(r" - Topic$", "", artist or ""))
    if not at or not title or not artist:
        return None
    return (app, int(at), song_key({"title": title, "artists": [artist]}), title, artist, album or None,
            int(seconds) if seconds else None, yt)


def _spotify(rows: list) -> list[tuple]:
    out = []
    for r in rows:
        if "ts" in r:       # extended streaming history: every play since the account was made
            played, end = (r.get("ms_played") or 0) / 1000, when(r["ts"])
            title, artist, album = r.get("master_metadata_track_name"), r.get("master_metadata_album_artist_name"), r.get("master_metadata_album_album_name")
        elif "endTime" in r:  # the short one: a year
            played = (r.get("msPlayed") or 0) / 1000
            end, title, artist, album = when(r["endTime"].replace(" ", "T")), r.get("trackName"), r.get("artistName"), None
        else:
            continue
        if played >= COUNTS and end and (x := _row("spotify", end - played, title or "", artist, album, played)):
            out.append(x)
    return out


def _takeout_json(rows: list) -> list[tuple]:
    out = []
    for r in rows:
        url, title = r.get("titleUrl") or "", r.get("title") or ""
        if "YouTube Music" not in (r.get("header") or "") and "music.youtube.com" not in url:
            continue
        vid = re.search(r"[?&]v=([\w-]{11})", url)
        artist = ((r.get("subtitles") or [{}])[0]).get("name")
        if x := _row("youtube", when(r.get("time")), re.sub(r"^Watched ", "", title), artist, yt=vid and vid.group(1)):
            out.append(x)
    return out


# "Watched" is in your own language, before or after the song
_CELL = re.compile(r'<a href="https://music\.youtube\.com/watch\?v=([\w-]{11})[^"]*">([^<]*)</a>[^<]*<br>'
                   r'<a href="[^"]*">([^<]*)</a><br>([^<]*)<')
_DATES = ("%b %d, %Y, %I:%M:%S %p", "%d %b %Y, %H:%M:%S", "%b %d, %Y, %H:%M:%S", "%d %B %Y, %H:%M:%S", "%d.%m.%Y, %H:%M:%S", "%d/%m/%Y, %H:%M:%S", "%Y/%m/%d %H:%M:%S")


def _takeout_html(text: str) -> tuple[list[tuple], bool]:
    """The plays, and whether there were songs with a day Pulsar can't read (a month in another language)."""
    from html import unescape
    out, odd = [], False
    for vid, title, artist, day in _CELL.findall(text):
        day = re.sub(r"[\u202f\xa0\s]+", " ", unescape(day)).strip()
        day = re.sub(r"\s+(?:[A-Z]{2,5}|GMT[+-][\d:]+)$", "", day).replace("Sept ", "Sep ")
        at = None
        for f in _DATES:
            try:
                at = datetime.strptime(day, f).timestamp()
                break
            except ValueError:
                continue
        odd |= at is None
        if x := _row("youtube", at, unescape(title), unescape(artist), yt=vid):
            out.append(x)
    return out, odd


def _lastfm_csv(text: str) -> list[tuple]:
    """What the Last.fm export sites save: artist, album, song, date, with or without a header."""
    out = []
    for r in csv.reader(io.StringIO(text)):
        if len(r) < 4:
            continue
        at = when(r[0]) if re.fullmatch(r"\d{9,13}", r[0].strip()) else None
        if at:  # uts, utc_time, artist, artist_mbid, album, album_mbid, track, ...
            row = _row("lastfm", at, r[6] if len(r) > 6 else "", r[2], r[4] if len(r) > 6 else None)
        else:
            at = None
            for f in ("%d %b %Y %H:%M", "%d %b %Y, %H:%M"):
                try:
                    at = datetime.strptime(r[3].strip(), f).replace(tzinfo=timezone.utc).timestamp()
                except ValueError:
                    continue
            row = _row("lastfm", at, r[2], r[0], r[1])
        if row:
            out.append(row)
    return out


def read_files(files: dict[str, bytes]) -> dict[str, list[tuple]]:
    """{app: plays} from a history export: the zip as it came, or the files in it."""
    out: dict[str, list[tuple]] = defaultdict(list)
    odd = []

    def one(name: str, data: bytes) -> None:
        low = name.lower()
        try:
            if low.endswith(".json"):
                rows = json.loads(data.decode("utf-8-sig"))
                rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
                if rows and ("ts" in rows[0] or "endTime" in rows[0]):
                    out["spotify"] += _spotify(rows)
                elif rows and "header" in rows[0]:
                    out["youtube"] += _takeout_json(rows)
            elif low.endswith((".html", ".htm")):
                rows, strange = _takeout_html(data.decode("utf-8", "replace"))
                out["youtube"] += rows
                odd.append(strange)
            elif low.endswith(".csv"):
                out["lastfm"] += _lastfm_csv(data.decode("utf-8-sig", "replace"))
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("Skipping %s: %s", name, e)

    for name, data in files.items():
        if name.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    for info in z.infolist():
                        base = info.filename.rsplit("/", 1)[-1].lower()
                        if re.search(r"(stream|endsong|history|scrobble).*\.(json|html|csv)$", base) and "video" not in base and "search" not in base:
                            one(base, z.read(info))
            except zipfile.BadZipFile:
                raise PastError("That zip doesn't open. Download it again and try once more.")
        else:
            one(name, data)
    found = {app: rows for app, rows in out.items() if rows}
    if not found and any(odd):
        raise PastError("That file has its days written in a language Pulsar can't read. Ask Google Takeout for your history once more, and pick JSON instead of HTML as its format.")
    if not found:
        raise PastError("No listening history in there. Pick Spotify's extended streaming history, Google Takeout's YouTube history, or a Last.fm CSV.")
    return found


# ---- keeping it --------------------------------------------------------------------------
class Past:
    def __init__(self, db_getter):
        self.db = db_getter
        self._kept: tuple | None = None
        self._ids: tuple | None = None
        self.job: dict | None = None

    def add(self, rows: list[tuple]) -> int:
        """Plays that weren't here yet. One that another app also counted is left out."""
        if not rows:
            return 0
        mine = [p for p in self.plays() if p.app == "pulsar"]
        with self.db().conn() as c:
            near: dict[str, list] = defaultdict(list)
            for r in c.execute("SELECT key, at, app FROM old_plays"):
                near[r["key"]].append((r["at"], r["app"]))
            for p in mine:
                near[p.key].append((p.at, "pulsar"))
            fresh = [r for r in dict.fromkeys(rows) if not any(app != r[0] and abs(at - r[1]) < SAME for at, app in near.get(r[2], ()))]
            before = c.execute("SELECT COUNT(*) FROM old_plays").fetchone()[0]
            c.executemany("INSERT OR IGNORE INTO old_plays (app, at, key, title, artist, album, seconds, yt) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", fresh)
            return c.execute("SELECT COUNT(*) FROM old_plays").fetchone()[0] - before

    def forget(self, app: str) -> int:
        with self.db().conn() as c:
            if app == "lastfm":
                c.execute("DELETE FROM keep_kv WHERE key = 'lastfm_upto'")  # the next time reads all of it again
            return c.execute("DELETE FROM old_plays WHERE app = ?", (app,)).rowcount

    def sources(self) -> list[dict]:
        with self.db().conn() as c:
            return [{**dict(r), "name": APPS.get(r["app"], r["app"])} for r in c.execute(
                "SELECT app, COUNT(*) AS plays, MIN(at) AS first, MAX(at) AS last FROM old_plays GROUP BY app ORDER BY plays DESC")]

    def get(self, key: str, default=None):
        with self.db().conn() as c:
            r = c.execute("SELECT value FROM keep_kv WHERE key = ?", (key,)).fetchone()
        return json.loads(r["value"]) if r else default

    def put(self, key: str, value) -> None:
        with self.db().conn() as c:
            c.execute("INSERT OR REPLACE INTO keep_kv (key, value) VALUES (?, ?)", (key, json.dumps(value)))

    # ---- Last.fm, straight from the site ----
    def lastfm(self, http, user: str, key: str) -> dict:
        """Starts reading (all of it the first time, what's new after that)."""
        if self.job and self.job["status"] == "running":
            return self.job
        self.job = {"status": "running", "page": 0, "pages": None, "added": 0, "error": None}
        self._task = asyncio.get_running_loop().create_task(self._read_lastfm(http, user, key, self.job))
        return self.job

    async def _read_lastfm(self, http, user: str, key: str, job: dict) -> None:
        try:
            # Pages come newest first, so what's saved says nothing about what's missing below it. Only a
            # run that got to the last page moves the mark the next one starts from.
            upto = self.get("lastfm_upto") or {}
            upto = upto["at"] if upto.get("user") == user else 0
            newest, page = upto, 1
            while True:
                r = await http().get(LASTFM, params={"method": "user.getrecenttracks", "user": user, "api_key": key, "format": "json",
                                                     "limit": 200, "page": page, **({"from": upto - LATE} if upto else {})})
                d = r.json()
                if "error" in d:
                    raise PastError({6: "Last.fm doesn't know that username", 10: "Last.fm says that key isn't right",
                                     17: "That profile hides its recent listening. Turn that off in Last.fm's privacy settings."}
                                    .get(d["error"], str(d.get("message") or "Last.fm said no")))
                tracks = d["recenttracks"]["track"]
                tracks = tracks if isinstance(tracks, list) else [tracks]
                rows = [x for t in tracks if (t.get("date") or {}).get("uts") and
                        (x := _row("lastfm", float(t["date"]["uts"]), t["name"], t["artist"].get("#text") or t["artist"].get("name"), t["album"].get("#text")))]
                job["added"] += await asyncio.to_thread(self.add, rows)
                newest = max([newest, *(r[1] for r in rows)])
                job["page"], job["pages"] = page, int(d["recenttracks"]["@attr"]["totalPages"])
                if page >= job["pages"]:
                    break
                page += 1
                await asyncio.sleep(0.25)
            self.put("lastfm_upto", {"user": user, "at": newest})
            job["status"] = "done"
        except PastError as e:
            job.update(status="failed", error=str(e))
        except Exception as e:
            log.warning("Last.fm: %s", e)
            job.update(status="failed", error="Last.fm didn't answer. What came in so far is kept. Try again to get the rest.")

    # ---- all of it together ----
    def forget_kept(self) -> None:
        """Songs changed in place: read everything again next time."""
        self._kept = self._ids = None

    def _read(self) -> tuple:
        """(mark, every play, every start with the skipped ones too, {song: first time}, {artists}), until something new plays."""
        db, seen, names = self.db(), {}, set()

        def start(r) -> Play:
            got = seen.get(r["track"])
            if not got:
                t = json.loads(r["track"])
                names.update(_fold(a) for a in t.get("artists") or [])
                got = seen[r["track"]] = (song_key(t), t.get("title") or "", ((t.get("artists") or [""])[0]), min(t.get("duration") or 0, 900))
            return Play(r["played_at"], *got, "pulsar", r["track"])

        with db.conn() as c:
            mark = (str(db.path), *c.execute("SELECT COUNT(*), MAX(rowid) FROM old_plays").fetchone(), *c.execute("SELECT COUNT(*), MAX(rowid) FROM history").fetchone())
            kept = self._kept
            if kept and kept[0] == mark:
                return kept
            r = c.execute("SELECT value FROM keep_kv WHERE key = 'renamed'").fetchone()
            renamed = json.loads(r["value"]) if r else {}  # songs whose title or artist you corrected (shape.py)
            if kept and kept[0][:3] == mark[:3] and kept[0][4]:  # only new songs started: a long history isn't read all over for each
                new = [start(r) for r in c.execute("SELECT track, played_at FROM history WHERE rowid > ? ORDER BY rowid", (kept[0][4],))]
                was = next((p for p in reversed(kept[2]) if p.app == "pulsar"), None)
                if was and len(new) == mark[3] - kept[0][3] and all(a.at <= b.at for a, b in zip([was, *new], new)):
                    return self._keep(mark, *([p for p in x if p is not was] for x in kept[1:3]), [was, *new], kept[3], kept[4] | names)
            starts = [start(r) for r in c.execute("SELECT track, played_at FROM history ORDER BY played_at, rowid")]
            old = [Play(r["at"], renamed.get(r["key"], r["key"]), r["title"], r["artist"], r["seconds"] or 200, r["app"], None, r["yt"])
                   for r in c.execute("SELECT app, at, key, title, artist, seconds, yt FROM old_plays")]
        names.update(_fold(a) for a in {p.artist for p in old})
        return self._keep(mark, old, old, starts, {}, names)

    def _keep(self, mark, plays: list[Play], starts: list[Play], new: list[Play], first: dict, names: set) -> tuple:
        """Adds these starts (oldest first, up to the newest one) and keeps it all."""
        count = [p for p, b in zip(new, [*new[1:], None]) if not skipped(p.track, p.at, b and b.at)]
        plays, starts = (sorted([*x, *y], key=lambda p: p.at) for x, y in ((plays, count), (starts, new)))
        first = dict(first)
        for p in new if first else starts:
            first.setdefault(p.key, p.at)
        self._kept = (mark, plays, starts, first, names - {""})
        return self._kept

    def plays(self) -> list[Play]:
        """Every play in every app, oldest first. A song you skipped right away wasn't one (db.py)."""
        return self._read()[1]

    def starts(self) -> list[Play]:
        """The same with every song you skipped, for what's about skipping."""
        return self._read()[2]

    def ever(self) -> dict[str, float]:
        """{song key: the first time it ever played}, in any app. A song in here isn't new to you."""
        return self._read()[3]

    def ever_artists(self) -> set[str]:
        """Everyone you've ever played, in any app, as _fold writes them."""
        return self._read()[4]

    def songs(self) -> dict[str, dict]:
        """{song_key: song} for everything in your library, so an old play can show its cover and play."""
        db = self.db()
        with db.conn() as c:
            mark = (str(db.path), *(c.execute(f"SELECT COUNT(*), MAX(rowid) FROM {t}").fetchone()[i] for t in ("history", "likes", "playlist_items") for i in (0, 1)))
            if self._ids and self._ids[0] == mark:
                return self._ids[1]
            out: dict[str, dict] = {}
            for q in ("SELECT track FROM playlist_items", "SELECT track FROM likes", "SELECT track FROM history GROUP BY id"):
                for r in c.execute(q):
                    t = json.loads(r["track"])
                    out[song_key(t)] = t
        self._ids = (mark, out)
        return out

    def song(self, p: Play, **more) -> dict:
        """A play as a song the app can show. `lookup` means it has to be found before it can play."""
        t = json.loads(p.track) if p.track else self.songs().get(p.key)
        if t:
            return {**t, **more}
        if p.yt:
            return {**Track(id=f"yt:{p.yt}", source="youtube", title=p.title, artists=[p.artist],
                            cover=f"https://i.ytimg.com/vi/{p.yt}/mqdefault.jpg").model_dump(), **more}
        return {"id": f"old:{p.key}", "source": "youtube", "title": p.title, "artists": [p.artist], "lookup": True, **more}

    def new_between(self, a: float, b: float, limit: int = 50) -> list[dict]:
        """Songs you heard for the first time in this stretch, newest first."""
        ever, out = self.ever(), {}
        for p in between(self.plays(), a, b):
            if ever[p.key] >= a:
                out.setdefault(p.key, p)
        return [self.song(p) for p in reversed(out.values())][:limit]

    def reached(self, track: Track) -> int | None:
        """The milestone this song's newest play just reached, if it did."""
        key = song_key(track)
        n = sum(p.key == key for p in self.plays())
        return n if n in MILESTONES else None

    async def find(self, youtube, title: str, artist: str) -> Track | None:
        return await match(youtube, Wanted(title, [artist] if artist else []))


# ---- looking back (all pure: they take plays) -----------------------------------------------
_day = lambda at: datetime.fromtimestamp(at).date()  # noqa: E731


def streaks(plays: list[Play], today: date | None = None) -> dict:
    """Days in a row with music."""
    today = today or date.today()
    days = sorted({_day(p.at) for p in plays})
    best, best_end, run, prev = 0, None, 0, None
    for d in days:
        run = run + 1 if prev and d - prev == timedelta(days=1) else 1
        if run > best:
            best, best_end = run, d
        prev = d
    now = run if prev and (today - prev).days <= 1 else 0
    return {"now": now, "best": best, "best_end": best_end.isoformat() if best_end else None, "days": len(days),
            "played_today": bool(days) and days[-1] == today}


def calendar(plays: list[Play], year: int) -> dict[str, list]:
    """{day: [plays, minutes]} for one year."""
    a, b = datetime(year, 1, 1).timestamp(), datetime(year + 1, 1, 1).timestamp()
    out: dict[str, list] = {}
    for p in plays:
        if a <= p.at < b:
            d = out.setdefault(_day(p.at).isoformat(), [0, 0.0])
            d[0] += 1
            d[1] += p.seconds / 60
    return {k: [n, round(m)] for k, (n, m) in out.items()}


def top(plays: list[Play], n: int = 30) -> tuple[list[tuple[Play, int]], list[tuple[str, int]]]:
    """The most played songs (each with its newest play) and artists."""
    count, last, names = Counter(), {}, Counter()
    for p in plays:
        count[p.key] += 1
        last[p.key] = p if p.track or p.key not in last or not last[p.key].track else last[p.key]
        names[p.artist] += 1
    return [(last[k], c) for k, c in count.most_common(n)], names.most_common(12)


def between(plays: list[Play], a: float, b: float) -> list[Play]:
    return [p for p in plays if a <= p.at < b]


def on_this_day(plays: list[Play], today: date | None = None) -> list[dict]:
    """The same date in earlier years, newest year first: [{"year", "plays", "top": [(Play, n)]}]."""
    today, out = today or date.today(), []
    for y in range(today.year - 1, _day(plays[0].at).year - 1 if plays else today.year, -1):
        try:
            a = datetime(y, today.month, today.day)
        except ValueError:  # February 29
            continue
        i, j = (bisect_left(plays, x.timestamp(), key=lambda p: p.at) for x in (a, a + timedelta(days=1)))
        if i < j:
            out.append({"year": y, "plays": j - i, "top": top(plays[i:j], 5)[0]})
    return out


def milestones(plays: list[Play], limit: int = 60) -> list[dict]:
    """When a song reached 50, 100, 250... plays, newest first."""
    count, out = Counter(), []
    for p in plays:
        count[p.key] += 1
        if count[p.key] in MILESTONES:
            out.append({"play": p, "plays": count[p.key], "at": p.at})
    return out[::-1][:limit]


def firsts(plays: list[Play], n: int = 25) -> list[dict]:
    """Your most played songs with the first and last time you heard each."""
    first, last = {}, {}
    for p in plays:
        first.setdefault(p.key, p.at)
        last[p.key] = p.at
    return [{"play": p, "plays": c, "first": first[p.key], "last": last[p.key]} for p, c in top(plays, n)[0]]


def dropped(plays: list[Play], n: int = 10, now: float | None = None) -> list[dict]:
    """Songs you played ten times or more and then not once in the last twelve months, most played first."""
    count, last, ago = Counter(p.key for p in plays), {p.key: p for p in plays}, (now or time.time()) - 365 * 86400
    gone = [k for k, c in count.most_common() if c >= 10 and last[k].at < ago][:n]
    have = {p.key: p for p in plays if p.track and p.key in gone}  # the newest play that can play right away
    return [{"play": have.get(k, last[k]), "plays": count[k], "last": last[k].at} for k in gone]


def stories(plays: list[Play]) -> list[int]:
    """The years with enough music for a story, newest first."""
    years = Counter(_day(p.at).year for p in plays)
    return sorted((y for y, c in years.items() if c >= STORY), reverse=True)


def by_app(plays: list[Play], costs: dict[str, float], now: float | None = None) -> list[dict]:
    """Each app's plays and hours over the last year Pulsar knows of, next to what it costs."""
    now = now or time.time()
    rows: dict[str, dict] = {}
    for p in plays:
        r = rows.setdefault(p.app, {"app": p.app, "name": APPS.get(p.app, p.app), "plays": 0, "year": 0, "hours": 0.0, "last": 0, "first": p.at})
        r["plays"] += 1
        r["last"] = p.at
        if p.at > now - 365 * 86400:
            r["year"] += 1
            r["hours"] += p.seconds / 3600
    for app in costs:
        rows.setdefault(app, {"app": app, "name": APPS.get(app, app), "plays": 0, "year": 0, "hours": 0.0, "last": None, "first": None})
    for r in rows.values():
        cost = costs.get(r["app"]) or 0
        r["cost"], r["hours"] = cost, round(r["hours"], 1)
        r["per_hour"] = round(cost * 12 / r["hours"], 2) if cost and r["hours"] else None
    return sorted(rows.values(), key=lambda r: -r["year"])


def in_apps(db) -> dict[str, list[Track]]:
    """{app: every song in the playlists that came from it}"""
    by: dict[str, list[Track]] = defaultdict(list)
    with db.conn() as c:
        for r in c.execute("SELECT p.origin, i.track FROM playlist_items i JOIN playlists p ON p.id = i.playlist_id"):
            by[platform_of(r["origin"])].append(Track.model_validate_json(r["track"]))
    return by


def only_on(playlists: list[tuple[str, list[Track]]]) -> dict[str, dict[str, Track]]:
    """{app: {song: Track}}: songs in one app's playlists and in no other's. Pulsar's own don't count
    as another app, because that's where they'd be safe."""
    where, songs = defaultdict(set), {}
    for app, tracks in playlists:
        for t in tracks:
            k = song_key(t)
            where[k].add(app)
            songs[k] = t
    out: dict[str, dict[str, Track]] = defaultdict(dict)
    for k, apps in where.items():
        if len(apps) == 1 and "pulsar" not in apps:
            out[next(iter(apps))][k] = songs[k]
    return dict(out)



# ---- your phases -----------------------------------------------------------------------------
ERA_PLAYS = 40        # fewer plays than this isn't a phase
ERA_ALIKE = 0.4       # how much two months have to share to be the same one


def _alike(a: Counter, b: Counter) -> float:
    dot = sum(n * b[k] for k, n in a.items() if k in b)
    size = (sum(n * n for n in a.values()) * sum(n * n for n in b.values())) ** 0.5
    return dot / size if size else 0.0


def eras(plays: list[Play]) -> list[dict]:
    """Stretches of months where you played the same kind of artists, newest first.
    [{start, end, plays, minutes, artists: [(name, share)], one: bool, list: [Play]}]"""
    months: dict[tuple, list[Play]] = defaultdict(list)
    for p in plays:
        d = datetime.fromtimestamp(p.at)
        months[(d.year, d.month)].append(p)
    groups: list[tuple[Counter, list[Play], tuple]] = []
    for key in sorted(months):
        ps = months[key]
        who = Counter(p.artist for p in ps)
        if groups and (key[0] * 12 + key[1]) - (groups[-1][2][0] * 12 + groups[-1][2][1]) <= 2 and (len(ps) < ERA_PLAYS / 2 or _alike(groups[-1][0], who) >= ERA_ALIKE):
            groups[-1] = (groups[-1][0] + who, groups[-1][1] + ps, key)
        else:
            groups.append((who, ps, key))
    total, overall = len(plays), Counter(p.artist for p in plays)
    out = []
    for who, ps, _ in groups:
        n = len(ps)
        if n < ERA_PLAYS:
            continue
        # the artists that say the most about it: played a lot then, and more than usual
        told = sorted(((a, c / n) for a, c in who.items() if c >= 5), key=lambda x: -(x[1] ** 2) / (overall[x[0]] / total))[:4]
        if not told:
            continue
        told.sort(key=lambda x: -x[1])
        out.append({"start": ps[0].at, "end": ps[-1].at, "plays": n, "minutes": round(sum(p.seconds for p in ps) / 60),
                    "artists": told, "one": told[0][1] >= 0.4, "list": ps})
    return out[::-1]


# ---- the year as a story ---------------------------------------------------------------------
def wrapped(plays: list[Play], year: int) -> dict | None:
    """Everything the story of one year needs."""
    here = between(plays, datetime(year, 1, 1).timestamp(), datetime(year + 1, 1, 1).timestamp())
    if len(here) < STORY:
        return None
    first = {}
    for p in plays:
        first.setdefault(p.key, p.at)
    songs, names = top(here, 5)
    new = [p for p in here if first[p.key] >= here[0].at]
    find = top(new, 1)[0] if new else []
    days: dict[date, float] = defaultdict(float)
    hours, months, minutes = [0] * 24, [0.0] * 12, defaultdict(float)
    for p in here:
        d = datetime.fromtimestamp(p.at)
        days[d.date()] += p.seconds / 60
        hours[d.hour] += 1
        months[d.month - 1] += p.seconds / 60
        minutes[p.artist] += p.seconds / 60
    big = max(days, key=days.get)
    late, early = sum(hours[0:5]) + sum(hours[22:]), sum(hours[5:9])
    n, distinct = len(here), len({p.key for p in here})
    repeat, fresh = songs[0][1] / n, len({p.key for p in new}) / distinct
    if late / n > 0.3:
        kind, why = "The night owl", f"{round(late / n * 100)}% of your music played after 10 at night."
    elif early / n > 0.3:
        kind, why = "The early bird", f"{round(early / n * 100)}% of your music played before 9 in the morning."
    elif repeat > 0.05 and n >= 100:
        kind, why = "The repeater", f"One song was {round(repeat * 100)}% of everything you played."
    elif distinct / n > 0.7:
        kind, why = "The explorer", f"{distinct:,} different songs in {n:,} plays. You rarely press play twice."
    elif fresh < 0.4:
        kind, why = "The loyal one", f"{round((1 - fresh) * 100)}% of your songs were old friends from earlier years."
    else:
        kind, why = "The collector", f"{len({p.artist for p in here}):,} artists, and room for more."
    return {"year": year, "plays": n, "minutes": round(sum(p.seconds for p in here) / 60), "songs": distinct, "artists": len({p.artist for p in here}),
            "top_songs": songs, "top_artists": [(a, c, round(minutes[a])) for a, c in names[:5]], "find": find[0][0] if find else None,
            "new_songs": len({p.key for p in new}), "big_day": [big.isoformat(), round(days[big])], "hours": hours, "months": [round(m) for m in months],
            "streak": streaks(here, date(year, 12, 31))["best"], "days": len(days), "kind": kind, "why": why}
