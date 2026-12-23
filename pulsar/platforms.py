"""One library out of every music app you've used.

  - which app each playlist came from (its origin), so the library can show all of them or one app's
  - keeping public SoundCloud and Deezer profiles and your YouTube Music library coming in by themselves
  - copying a playlist out to Spotify or YouTube Music and adding new songs to that copy
  - the file any other app's music can come in through (Apple Music, Amazon Music, TIDAL, Pandora...),
    and the same file going out

Coming in, songs are only ever added to a playlist you already have here; going out, Pulsar only adds
songs to the copy it made itself. Neither side removes anything on the other.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import tidal
from .importers import Listed, Wanted, acceptable, score
from .models import Track

log = logging.getLogger("pulsar.platforms")

NAMES = {"spotify": "Spotify", "youtube": "YouTube Music", "soundcloud": "SoundCloud", "applemusic": "Apple Music",
         "amazon": "Amazon Music", "tidal": "TIDAL", "deezer": "Deezer", "pandora": "Pandora", "pulsar": "Pulsar"}
EVERY = 6 * 3600
COPY_TO = ("spotify", "youtube", "tidal")
COPY_URL = {"spotify": "https://open.spotify.com/playlist/", "youtube": "https://music.youtube.com/playlist?list=", "tidal": "https://tidal.com/playlist/"}


class PlatformError(Exception):
    pass


def platform_of(origin: str | None) -> str:
    return "spotify" if origin == "spotify-sync" else origin if origin in NAMES else "pulsar"


# ---- Deezer: its public pages can be read without an account ------------------------------------
DEEZER = "https://api.deezer.com"


def parse_deezer(text: str) -> tuple[str, str] | None:
    """('user' | 'playlist', id) for a deezer.com link, or a bare profile number."""
    text = text.strip()
    if re.fullmatch(r"\d{2,20}", text):
        return "user", text
    m = re.search(r"deezer\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?(profile|user|playlist)/(\d{2,20})", text, re.I)
    return ("playlist" if m[1].lower() == "playlist" else "user", m[2]) if m else None


def _deezer_time(text) -> float | None:
    try:
        when = datetime.strptime(str(text), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return when.timestamp() if when.year > 1990 else None
    except ValueError:
        return None


class Deezer:
    def __init__(self, http):
        self._http = http

    async def _get(self, url: str, params: dict | None = None) -> dict:
        for wait in (0, 2, 6):
            await asyncio.sleep(wait)
            try:
                r = await self._http().get(url, params=params, timeout=20)
                data = r.json()
            except Exception as e:
                raise PlatformError("Couldn't reach Deezer. Check the connection and try again.") from e
            err = data.get("error") if isinstance(data, dict) else {"message": "an answer Pulsar can't read"}
            if not err:
                return data
            if err.get("code") != 4:  # 4: too many requests, worth another go
                break
        raise PlatformError("Deezer says that isn't there, or it's private. Only public profiles and playlists can be read.")

    async def _all(self, url: str) -> list[dict]:
        out, params = [], {"limit": 100}
        while url and url.startswith(DEEZER + "/") and len(out) < 20000:
            page = await self._get(url, params)
            out += page.get("data") or []
            url, params = page.get("next"), None
        return out

    async def playlist(self, pid: str) -> Listed:
        info = await self._get(f"{DEEZER}/playlist/{pid}")
        songs = [Wanted(title=s["title"], artists=[(s.get("artist") or {}).get("name") or ""], album=(s.get("album") or {}).get("title"),
                        duration=s.get("duration"), added_at=s.get("time_add") or None)
                 for s in await self._all(f"{DEEZER}/playlist/{pid}/tracks") if s.get("title")]
        return Listed(info.get("title") or "Deezer playlist", songs, url=f"https://www.deezer.com/playlist/{pid}",
                      made_at=_deezer_time(info.get("creation_date")), liked=bool(info.get("is_loved_track")))

    async def user(self, uid: str) -> tuple[list[Wanted], list[Listed]]:
        liked, lists = [], []
        for p in await self._all(f"{DEEZER}/user/{uid}/playlists"):
            try:
                one = await self.playlist(str(p["id"]))
            except PlatformError as e:
                log.info("Skipping a Deezer playlist: %s", e)
                continue
            if one.liked:
                liked += one.songs
            elif one.songs:
                lists.append(one)
        if not liked and not lists:
            raise PlatformError("There's nothing public on that Deezer profile. Make it public in Deezer's settings first.")
        return liked, lists


# ---- one person's connections --------------------------------------------------------------------
@dataclass
class CopyJob:
    pid: str
    to: str
    total: int = 0
    done: int = 0
    added: int = 0
    missed: list[str] = field(default_factory=list)
    status: str = "running"  # running | done | failed
    error: str | None = None

    def public(self) -> dict:
        return {"playlist": self.pid, "to": self.to, "total": self.total, "done": self.done, "added": self.added,
                "missed": self.missed[:100], "missed_count": len(self.missed), "status": self.status, "error": self.error}


class Platforms:
    def __init__(self, db, folder: Path, importer, spotify, soundcloud, http, signin, ytm_factory=None, settings=None):
        """signin: () -> the saved YouTube sign-in, or ''."""
        self.db, self.importer, self.spotify, self.soundcloud = db, importer, spotify, soundcloud
        self.deezer, self._signin, self._ytm = Deezer(http), signin, ytm_factory
        self.tidal = tidal.Tidal(settings, http, folder)
        self.path = Path(folder) / "platforms.json"
        try:
            data = json.loads(self.path.read_text("utf-8"))
            self.data = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self.data = {}
        for key in ("follow", "copies"):
            if not isinstance(self.data.get(key), dict):
                self.data[key] = {}
        self.jobs: dict[tuple[str, str], CopyJob] = {}
        self._lock = asyncio.Lock()
        spotify.skip = lambda: self.copy_ids("spotify")  # our own copies don't come back in as new playlists

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data), "utf-8")
        tmp.replace(self.path)

    # ---- coming in ----
    def status(self) -> dict:
        return {"follow": {k: {"who": v.get("who"), "at": v.get("at")} for k, v in self.data["follow"].items()},
                "youtube_signed_in": bool(self._signin()), "spotify": self.spotify.status.connected,
                "spotify_can_copy": self.spotify.can_make_playlists, "tidal": self.tidal.status()}

    def follow(self, platform: str, who: str) -> None:
        self.data["follow"][platform] = {"who": who, "at": time.time()}
        self._save()

    def unfollow(self, platform: str) -> None:
        self.data["follow"].pop(platform, None)
        self._save()

    def read(self, platform: str, who: str):
        """A coroutine that reads (liked, playlists) from that app."""
        if platform == "soundcloud":
            return self.soundcloud.profile(who)
        if platform == "deezer":
            return self.deezer.user(who)
        if platform == "youtube":
            return self._read_youtube()
        if platform == "tidal":
            return self.tidal.library(self.copy_ids("tidal"))
        raise PlatformError("Pulsar can't read that app by itself")

    async def _read_youtube(self):
        from . import ytm_library
        text = self._signin()
        if not text:
            raise PlatformError("Sign in to YouTube first (Settings > YouTube sign-in), then Pulsar can read your library.")
        liked, playlists = await ytm_library.read_async(text, self._ytm)
        mine = self.copy_ids("youtube")
        return liked, [(name, f"https://music.youtube.com/playlist?list={pid}", tracks) for name, pid, tracks in playlists if pid not in mine]

    def bring_in(self, platform: str, who: str, merge: bool = False):
        label = {"youtube": "Your YouTube Music library", "tidal": "Your TIDAL library"}.get(platform, f"{NAMES[platform]}: {who}")
        if platform in ("deezer", "tidal"):  # known by name: looked up on YouTube Music
            return self.importer.start(label, [], origin=platform, read=self.read(platform, who), merge=merge)
        return self.importer.start_direct(label, [], [], origin=platform, read=self.read(platform, who), merge=merge)

    async def background(self) -> None:
        await asyncio.sleep(90)
        while True:
            for platform, info in list(self.data["follow"].items()):
                if time.time() - (info.get("at") or 0) > EVERY - 600:
                    info["at"] = time.time()
                    self._save()
                    self.bring_in(platform, info.get("who") or "", merge=True)
            for pid, copies in list(self.data["copies"].items()):
                p = self.db.playlist(pid)
                for to, info in list(copies.items()):
                    if p and p["updated_at"] > (info.get("at") or 0):
                        await self._copy_safely(self._job(pid, to))
            await asyncio.sleep(EVERY / 6)

    # ---- going out ----
    def copy_ids(self, to: str) -> set[str]:
        return {c[to]["id"] for c in self.data["copies"].values() if to in c and c[to].get("id")}

    def copies(self, pid: str) -> dict:
        out = {}
        for to, info in self.data["copies"].get(pid, {}).items():
            if info.get("id"):
                out[to] = {"url": COPY_URL[to] + info["id"], "at": info.get("at")}
        return out

    def stop_copy(self, pid: str, to: str) -> None:
        """Pulsar stops adding to it. The copy itself stays in that app."""
        info = self.data["copies"].get(pid, {}).get(to)
        if info:
            self.data["copies"][pid].pop(to)
            self._save()

    def check(self, to: str) -> None:
        if to == "spotify":
            if not self.spotify.status.connected:
                raise PlatformError("Connect Spotify first (Settings > Spotify).")
            if not self.spotify.can_make_playlists:
                raise PlatformError("Pulsar needs one more permission from Spotify to make playlists. Click Connect Spotify again in Settings, on the PC running Pulsar.")
        elif to == "youtube":
            if not self._signin():
                raise PlatformError("Sign in to YouTube first (Settings > YouTube sign-in).")
        elif to == "tidal":
            if not self.tidal.connected:
                raise PlatformError("Connect TIDAL first (Import music > TIDAL).")
        else:
            raise PlatformError("Pulsar can only make playlists in Spotify, YouTube Music and TIDAL. For other apps, save the playlist as a file.")

    def _job(self, pid: str, to: str) -> CopyJob:
        job = self.jobs[pid, to] = CopyJob(pid, to)
        return job

    def copy(self, pid: str, to: str) -> CopyJob:
        self.check(to)
        running = self.jobs.get((pid, to))
        if running and running.status == "running":
            return running
        job = self._job(pid, to)
        job.task = asyncio.create_task(self._copy_safely(job))
        return job

    async def _copy_safely(self, job: CopyJob) -> None:
        try:
            async with self._lock:
                self.check(job.to)
                p = self.db.playlist(job.pid)
                if not p:
                    raise PlatformError("That playlist doesn't exist anymore")
                started = time.time()
                job.total = len(p["tracks"])
                info = self.data["copies"].get(job.pid, {}).get(job.to, {})
                made = lambda new_id: self._remember(job, new_id, 0)  # noqa: E731  before any songs: a stop halfway never makes a second one
                await {"spotify": self._to_spotify, "youtube": self._to_youtube, "tidal": self._to_tidal}[job.to](job, p, info.get("id"), made)
                self.data["copies"][job.pid][job.to]["at"] = started
                self._save()
            job.status = "done"
        except Exception as e:
            log.warning("Copying a playlist to %s failed: %s", job.to, e)
            job.status, job.error = "failed", str(e) or "Something went wrong"

    def _remember(self, job: CopyJob, new_id: str, at: float) -> None:
        self.data["copies"].setdefault(job.pid, {})[job.to] = {"id": new_id, "at": at}
        self._save()

    async def _to_spotify(self, job: CopyJob, p: dict, there: str | None, made) -> None:
        sp, known = self.spotify, self.db.spotify_track_ids()
        uris = []
        for t in p["tracks"]:
            sid = known.get(t.id) or await self._find_on_spotify(t)
            job.done += 1
            if sid:
                uris.append(f"spotify:track:{sid}")
            else:
                job.missed.append(f"{t.title} by {t.artist_line}")
        have: set[str] = set()
        if there:
            for item in await sp._all(f"/playlists/{there}/items"):
                have.add(((item.get("item") or item.get("track")) or {}).get("uri"))
        else:
            r = await sp.call("POST", "/me/playlists", body={"name": p["name"], "description": "Copied from Pulsar", "public": False})
            there = (r or {}).get("id")
            if not there:
                raise PlatformError("Spotify didn't make the playlist. Try again in a minute.")
            made(there)
        new = [u for u in dict.fromkeys(uris) if u not in have]
        for i in range(0, len(new), 100):
            await sp.call("POST", f"/playlists/{there}/items", body={"uris": new[i:i + 100]})
            job.added += len(new[i:i + 100])

    async def _find_on_spotify(self, t: Track) -> str | None:
        want = Wanted(t.title, t.artists, t.album, t.duration)
        found = await self.spotify.get("/search", {"q": f"{t.title} {' '.join(t.artists[:1])}"[:200], "type": "track", "limit": 5})
        best = None
        for item in (found.get("tracks") or {}).get("items") or []:
            c = Track(id=f"yt:{item['id']}", source="youtube", title=item.get("name") or "", duration=(item.get("duration_ms") or 0) / 1000 or None,
                      artists=[a["name"] for a in item.get("artists") or [] if a.get("name")])
            if acceptable(want, c) and (best is None or score(want, c) > best[0]):
                best = (score(want, c), item["id"])
        if best and not self.db.spotify_match(best[1])[0]:
            self.db.save_spotify_match(best[1], t)  # next time it's known
        return best[1] if best else None

    async def _to_tidal(self, job: CopyJob, p: dict, there: str | None, made) -> None:
        known = self.data.setdefault("tidal_ids", {})
        ids = []
        for t in p["tracks"]:
            tid = known.get(t.id)
            if not tid:
                want = Wanted(t.title, t.artists, t.album, t.duration)
                fits = [(score(want, c), i) for i, c in ((i, Track(id="yt:x", source="youtube", title=w.title, artists=w.artists, album=w.album, duration=w.duration))
                                                         for i, w in await self.tidal.find(f"{t.title} {' '.join(t.artists[:1])}")) if acceptable(want, c)]
                tid = max(fits)[1] if fits else None
            job.done += 1
            if tid:
                known[t.id] = tid
                ids.append(tid)
            else:
                job.missed.append(f"{t.title} by {t.artist_line}")
        self._save()
        have: set[str] = set()
        if there:
            have = {i for i, _ in await self.tidal.items(f"/playlists/{there}/relationships/items")}
        else:
            there = await self.tidal.make(p["name"])
            made(there)
        new = [i for i in dict.fromkeys(ids) if i not in have]
        for i in range(0, len(new), 20):
            await self.tidal.add(there, new[i:i + 20])
            job.added += len(new[i:i + 20])

    async def _to_youtube(self, job: CopyJob, p: dict, there: str | None, made) -> None:
        from . import ytm_library

        ids = []
        for t in p["tracks"]:
            job.done += 1
            if t.id.startswith("yt:"):
                ids.append(t.id[3:])
            else:
                job.missed.append(f"{t.title} by {t.artist_line}")

        def work():
            factory = self._ytm
            if factory is None:
                from ytmusicapi import YTMusic as factory
            ytm, target, have = factory(auth=ytm_library.headers(self._signin())), there, set()
            if target:
                try:
                    have = {t.get("videoId") for t in ytm.get_playlist(target, limit=None).get("tracks") or []}
                except Exception as e:
                    raise PlatformError("Couldn't open the copy on YouTube Music. If you deleted it there, use Stop updating the copy, then copy again.") from e
            else:
                target = ytm.create_playlist(p["name"], "Copied from Pulsar", privacy_status="PRIVATE")
                if not isinstance(target, str):
                    raise PlatformError("YouTube Music didn't make the playlist. Your sign-in may have run out: sign in again under Settings.")
                made(target)
            new = [v for v in dict.fromkeys(ids) if v not in have]
            for i in range(0, len(new), 50):
                r = ytm.add_playlist_items(target, new[i:i + 50], duplicates=True)
                if isinstance(r, dict) and "SUCCEEDED" not in str(r.get("status")):
                    raise PlatformError("YouTube Music stopped taking songs. Try again later and it continues where it left off.")
                job.added += len(new[i:i + 50])
        await asyncio.to_thread(work)


# ---- the file ------------------------------------------------------------------------------------
def to_csv(playlists: list[dict], liked: list[tuple[Track, float | None]] = ()) -> str:
    """The columns TuneMyMusic and others read, plus dates. Comes back in through Import too."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Track name", "Artist name", "Album", "Playlist name", "Type", "Added at", "Duration (ms)", "From"])
    day = lambda at: datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if at else ""  # noqa: E731
    row = lambda t, name, kind, at, app: w.writerow([t.title, ", ".join(t.artists), t.album or "", name, kind, day(at), int((t.duration or 0) * 1000) or "", app])  # noqa: E731
    for t, at in liked:
        row(t, "", "Favorite", at, "Pulsar")
    for p in playlists:
        for t, (at, _) in zip(p["tracks"], p["added"]):
            row(t, p["name"], "Playlist", at, NAMES[platform_of(p["origin"])])
    return out.getvalue()
