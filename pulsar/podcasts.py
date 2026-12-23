"""Podcasts: search, follow by feed, and new episodes. Free, with no account.

Search is Apple's podcast directory (it only gets the words you type). Everything after that comes straight
from each show's own feed, which is also where the audio is. An episode is a Track called "pod:<hash>", so
it can be queued, downloaded and put in a playlist like a song. It isn't counted in your music stats.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import logging
import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable

import httpx

from . import webfetch
from .models import Track

log = logging.getLogger("pulsar.podcasts")

DIRECTORY = "https://itunes.apple.com/search"
MAX_FEED = 25 * 1024 * 1024
KEEP = 500               # episodes of one show
CHECK_EVERY = 3600
MAX_FILE = 1024 * 1024 * 1024
IT, CONTENT = "{http://www.itunes.com/dtds/podcast-1.0.dtd}", "{http://purl.org/rss/1.0/modules/content/}"

SCHEMA = """
CREATE TABLE IF NOT EXISTS podcasts (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    about TEXT NOT NULL DEFAULT '',
    cover TEXT,
    site TEXT,
    explicit INTEGER,
    followed REAL,              -- since when, or NULL: only looked at
    checked_at REAL NOT NULL,
    etag TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS episodes (
    id TEXT PRIMARY KEY,
    podcast_id TEXT NOT NULL REFERENCES podcasts(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    about TEXT NOT NULL DEFAULT '',
    audio TEXT NOT NULL,
    duration REAL,
    cover TEXT,
    explicit INTEGER,
    at REAL NOT NULL,
    heard REAL
);
CREATE INDEX IF NOT EXISTS idx_episodes ON episodes(podcast_id, at);
CREATE INDEX IF NOT EXISTS idx_episodes_at ON episodes(at);
"""


class PodcastError(Exception):
    pass


def _hash(*parts: str) -> str:
    return hashlib.sha1("\n".join(parts).encode()).hexdigest()[:16]


def plain(text: str | None, most: int = 4000) -> str:
    """Show notes come as HTML. Only the words and line breaks stay."""
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", text or "")
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d)>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\r", "")
    return re.sub(r"\n\s*\n\s*(\n\s*)+", "\n\n", re.sub(r"[ \t\u00a0]+", " ", s)).strip()[:most]


def seconds(text: str | None) -> float | None:
    """45, 12:30 and 1:02:03 are all used."""
    try:
        parts = [float(p) for p in (text or "").strip().split(":")]
    except ValueError:
        return None
    n = 0.0
    for p in parts[-3:]:
        n = n * 60 + p
    return n if 0 < n < 48 * 3600 else None


def _said(node, *names: str) -> str:
    for n in names:
        if (v := node.findtext(n)) and v.strip():
            return v.strip()
    return ""


def _explicit(node) -> bool | None:
    v = _said(node, f"{IT}explicit").lower()
    return True if v in ("yes", "true", "explicit") else False if v in ("no", "false", "clean") else None


def _https(url: str | None) -> str | None:
    url = (url or "").strip()
    return url[:1000] if re.match(r"https?://[^\s\"'<>]+$", url) else None


def _picture(node) -> str | None:
    el = node.find(f"{IT}image")
    return _https(el.get("href") if el is not None else None) or _https(node.findtext("image/url"))


def read_feed(raw: bytes, url: str) -> tuple[dict, list[dict]]:
    if re.search(rb"<!ENTITY", raw[:20000], re.I):
        raise PodcastError("That feed can't be read")
    try:
        channel = ET.fromstring(raw.lstrip()).find("channel")
    except ET.ParseError:
        channel = None
    if channel is None:
        raise PodcastError("There's no podcast at that address. Paste the show's RSS link, or search for its name.")
    pid = _hash(url)
    show = {"id": pid, "url": url, "title": plain(_said(channel, "title"), 200) or "Untitled podcast", "author": plain(_said(channel, f"{IT}author", "managingEditor"), 200),
            "about": plain(_said(channel, "description", f"{IT}summary")), "cover": _picture(channel), "site": _https(channel.findtext("link")),
            "explicit": _explicit(channel)}
    out, seen, now = [], set(), time.time()
    for item in channel.iter("item"):
        enc = next((e for e in item.findall("enclosure") if _https(e.get("url")) and not (e.get("type") or "audio").startswith(("video", "image", "application/pdf"))), None)
        if enc is None:
            continue
        audio = _https(enc.get("url"))
        eid = "pod:" + _hash(pid, _said(item, "guid") or audio)
        if eid in seen:
            continue
        seen.add(eid)
        try:
            at = min(parsedate_to_datetime(_said(item, "pubDate")).timestamp(), now)
        except (TypeError, ValueError, OverflowError, OSError):
            at = 0.0
        ex = _explicit(item)
        out.append({"id": eid, "podcast_id": pid, "title": plain(_said(item, "title", f"{IT}title"), 300) or "Untitled episode",
                    "about": plain(_said(item, f"{CONTENT}encoded", "description", f"{IT}summary")), "audio": audio,
                    "duration": seconds(_said(item, f"{IT}duration")), "cover": _picture(item), "explicit": show["explicit"] if ex is None else ex, "at": at})
    out.sort(key=lambda e: -e["at"])
    return show, out[:KEEP]


def opml(raw: bytes) -> list[str]:
    """The feeds in an OPML file, which every podcast app can export."""
    if re.search(rb"<!ENTITY", raw[:20000], re.I):
        raise PodcastError("That file can't be read")
    try:
        root = ET.fromstring(raw.lstrip())
    except ET.ParseError:
        raise PodcastError("That isn't an OPML file. Podcast apps call it Export or OPML in their settings.")
    return list(dict.fromkeys(u for o in root.iter("outline") if (u := _https(o.get("xmlUrl")))))[:300]


def chapters(text: str, duration: float | None) -> list[dict]:
    """Many shows put chapters in the notes: lines that start with a time."""
    found = [(seconds(m[1]) or 0.0, m[2].strip(" -\u2013\u2014|:.\t")) for m in re.finditer(r"(?m)^\s*[\[(]?((?:\d{1,2}:)?\d{1,2}:\d{2})[\])]?\s*(\S.*)$", text)]
    if len(found) < 3 or any(b[0] <= a[0] for a, b in zip(found, found[1:])) or (duration and found[-1][0] >= duration):
        return []
    ends = [s for s, _ in found[1:]] + [duration or found[-1][0] + 600]
    return [{"start": s, "end": e, "title": t[:200] or f"Chapter {i + 1}"} for i, ((s, t), e) in enumerate(zip(found, ends))]


class Podcasts:
    def __init__(self, db, http: Callable[[], httpx.AsyncClient], on_new: Callable[[list[dict]], None] = lambda found: None):
        self.db, self.http, self.on_new = db, http, on_new

    # ---- finding ----
    async def search(self, q: str) -> list[dict]:
        try:
            r = await self.http().get(DIRECTORY, params={"media": "podcast", "term": q, "limit": 24})
            rows = r.json()["results"] if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError, KeyError):
            rows = None
        if rows is None:
            raise PodcastError("The podcast directory isn't answering right now. A show's RSS link works too.")
        known = {x["url"]: x for x in self._shows()}
        return [{"url": u, "title": x.get("collectionName") or "", "author": x.get("artistName") or "", "cover": _https(x.get("artworkUrl600")),
                 "id": known[u]["id"] if u in known else None, "followed": bool(u in known and known[u]["followed"])}
                for x in rows if (u := _https(x.get("feedUrl")))]

    async def _fetch(self, url: str, etag: str | None = None) -> tuple[bytes | None, str | None]:
        """(the feed, its version), or (None, …) when it hasn't changed."""
        r = None
        try:
            async with asyncio.timeout(60):
                r = await webfetch.get(self.http(), url, {"If-None-Match": etag} if etag else {})
                if r.status_code == 304:
                    return None, etag
                if r.status_code != 200:
                    raise PodcastError(f"The show's feed isn't there right now ({r.status_code})")
                raw = b""
                async for part in r.aiter_bytes():
                    raw += part
                    if len(raw) > MAX_FEED:
                        raise PodcastError("That feed is too big")
                return raw, r.headers.get("etag")
        except (httpx.HTTPError, TimeoutError):
            raise PodcastError("The show's feed isn't answering right now")
        except webfetch.NotPublic as e:
            raise PodcastError(str(e))
        finally:
            if r is not None:
                await r.aclose()

    async def open(self, url: str) -> str:
        """A show by its feed's address: looks at it, without following. Returns its id."""
        url = re.sub(r"^(feed|itpc|pcast):(//)?", "https://", url.strip())
        url = url if re.match(r"https?://", url) else f"https://{url}"
        raw, etag = await self._fetch(url)
        show, eps = await asyncio.to_thread(read_feed, raw, url)
        if not eps:
            raise PodcastError("That show has no episodes to play")
        self._save(show, eps, etag)
        return show["id"]

    def _save(self, show: dict, eps: list[dict], etag: str | None) -> list[dict]:
        """Keep a show and its episodes. Returns the episodes that weren't known yet."""
        with self.db.conn() as c:
            had = {r["id"] for r in c.execute("SELECT id FROM episodes WHERE podcast_id = ?", (show["id"],))}
            c.execute("INSERT INTO podcasts (id, url, title, author, about, cover, site, explicit, checked_at, etag) VALUES (:id, :url, :title, :author, :about, :cover, :site, :explicit, :now, :etag)"
                      " ON CONFLICT(id) DO UPDATE SET title = excluded.title, author = excluded.author, about = excluded.about, cover = excluded.cover, site = excluded.site,"
                      " explicit = excluded.explicit, checked_at = excluded.checked_at, etag = excluded.etag, error = NULL", {**show, "now": time.time(), "etag": etag})
            c.executemany("INSERT INTO episodes (id, podcast_id, title, about, audio, duration, cover, explicit, at) VALUES (:id, :podcast_id, :title, :about, :audio, :duration, :cover, :explicit, :at)"
                          " ON CONFLICT(id) DO UPDATE SET title = excluded.title, about = excluded.about, audio = excluded.audio, duration = COALESCE(excluded.duration, duration), cover = excluded.cover, explicit = excluded.explicit", eps)
        return [e for e in eps if e["id"] not in had] if had else []

    # ---- your shows ----
    def _shows(self) -> list[dict]:
        with self.db.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM podcasts")]

    def show(self, pid: str) -> dict | None:
        with self.db.conn() as c:
            r = c.execute("SELECT * FROM podcasts WHERE id = ?", (pid,)).fetchone()
        return dict(r) if r else None

    def count(self) -> int:
        with self.db.conn() as c:
            return c.execute("SELECT COUNT(*) FROM podcasts WHERE followed IS NOT NULL").fetchone()[0]

    def follow(self, pid: str, on: bool) -> None:
        with self.db.conn() as c:
            c.execute("UPDATE podcasts SET followed = ? WHERE id = ?", (time.time() if on else None, pid))

    _ROWS = ("SELECT e.*, p.title AS show, p.author, p.cover AS show_cover, r.position, r.updated_at AS left_at FROM episodes e JOIN podcasts p ON p.id = e.podcast_id"
             " LEFT JOIN resume_points r ON r.track_id = e.id ")

    def _episodes(self, where: str, args=()) -> list[dict]:
        with self.db.conn() as c:
            return [{"track": self._track(r), "id": r["id"], "podcast": r["podcast_id"], "show": r["show"], "about": r["about"], "at": r["at"] or None,
                     "position": r["position"], "left_at": r["left_at"], "heard": bool(r["heard"])} for r in c.execute(self._ROWS + where, args)]

    @staticmethod
    def _track(r) -> Track:
        return Track(id=r["id"], source="podcast", title=r["title"], artists=[r["show"]], duration=r["duration"], cover=r["cover"] or r["show_cover"],
                     explicit=None if r["explicit"] is None else bool(r["explicit"]), spoken=True)

    def episodes(self, pid: str) -> list[dict]:
        return self._episodes("WHERE e.podcast_id = ? ORDER BY e.at DESC", (pid,))

    def home(self) -> dict:
        with self.db.conn() as c:
            shows = [dict(r) for r in c.execute("SELECT p.id, p.title, p.author, p.cover, p.error, p.followed, MAX(e.at) AS last FROM podcasts p LEFT JOIN episodes e ON e.podcast_id = p.id"
                                                " WHERE p.followed IS NOT NULL GROUP BY p.id ORDER BY last DESC")]
        return {"shows": shows, "going": self._episodes("WHERE r.position IS NOT NULL AND e.heard IS NULL ORDER BY r.updated_at DESC LIMIT 12"),
                "new": self._episodes("WHERE p.followed IS NOT NULL AND e.heard IS NULL AND r.position IS NULL AND e.at > ? ORDER BY e.at DESC LIMIT 40", (time.time() - 21 * 86400,))}

    def episode(self, eid: str) -> dict | None:
        return next(iter(self._episodes("WHERE e.id = ?", (eid,))), None)

    def set_heard(self, eid: str, on: bool = True) -> None:
        with self.db.conn() as c:
            c.execute("UPDATE episodes SET heard = ? WHERE id = ?", (time.time() if on else None, eid))
            c.execute("DELETE FROM resume_points WHERE track_id = ?", (eid,))

    def audio(self, eid: str) -> str | None:
        with self.db.conn() as c:
            r = c.execute("SELECT audio FROM episodes WHERE id = ?", (eid,)).fetchone()
        return r["audio"] if r else None

    async def add_file(self, raw: bytes) -> dict:
        """Follow every show in another app's export."""
        urls, known = await asyncio.to_thread(opml, raw), {x["url"]: x["id"] for x in self._shows()}
        if not urls:
            raise PodcastError("There are no podcasts in that file")
        gate, added, missed = asyncio.Semaphore(6), 0, []

        async def one(u: str):
            nonlocal added
            async with gate:
                try:
                    self.follow(known.get(u) or await self.open(u), True)
                    added += 1
                except PodcastError:
                    missed.append(u)
        await asyncio.gather(*(one(u) for u in urls))
        return {"added": added, "missed": missed}

    # ---- running ----
    async def refresh(self, pid: str) -> list[dict]:
        show = self.show(pid)
        if not show:
            raise PodcastError("That show isn't here anymore")
        try:
            raw, etag = await self._fetch(show["url"], show["etag"])
            if raw is None:
                with self.db.conn() as c:
                    c.execute("UPDATE podcasts SET checked_at = ?, error = NULL WHERE id = ?", (time.time(), pid))
                return []
            fresh, eps = await asyncio.to_thread(read_feed, raw, show["url"])
            new = self._save(fresh, eps, etag)
            return [{**e, "show": show["title"]} for e in new if e["at"] > (show["followed"] or 0) - 2 * 86400]
        except PodcastError as e:
            with self.db.conn() as c:
                c.execute("UPDATE podcasts SET checked_at = ?, error = ? WHERE id = ?", (time.time(), str(e), pid))
            raise

    async def check(self) -> None:
        found = []
        for s in self._shows():
            if s["followed"] and time.time() - s["checked_at"] > CHECK_EVERY:
                try:
                    found += await self.refresh(s["id"])
                except PodcastError as e:
                    log.info("Podcast %s: %s", s["id"], e)
        if found:
            self.on_new(found)

    async def background(self) -> None:
        await asyncio.sleep(20)
        while True:
            try:
                await self.check()
            except Exception:
                log.exception("Checking podcasts failed")
            await asyncio.sleep(600)

    async def download(self, eid: str, folder: Path, progress: Callable[[float], None] = lambda x: None) -> Path:
        url = self.audio(eid)
        if not url:
            raise PodcastError("That episode isn't in its show's feed anymore")
        r = part = None
        try:
            r = await webfetch.get(self.http(), url)
            if r.status_code != 200:
                raise PodcastError(f"The show's site answered {r.status_code}")
            kind = (r.headers.get("content-type") or "").split(";")[0].strip()
            ext = {"audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/aac": ".aac", "audio/ogg": ".ogg", "audio/opus": ".opus"}.get(kind, ".mp3")
            path = folder / f"{eid.replace(':', '_')}{ext}"
            part, total, n = path.with_suffix(".part"), int(r.headers.get("content-length") or 0), 0
            with part.open("wb") as f:
                async for x in r.aiter_bytes(256 * 1024):
                    n += len(x)
                    if n > MAX_FILE:
                        raise PodcastError("That episode is too big to download")
                    f.write(x)
                    if total:
                        progress(min(1.0, n / total))
            part.replace(path)
            return path
        except (httpx.HTTPError, OSError):
            raise PodcastError("The download stopped halfway. Try again.")
        except webfetch.NotPublic as e:
            raise PodcastError(str(e))
        finally:
            if r is not None:
                await r.aclose()
            if part is not None:
                part.unlink(missing_ok=True)
