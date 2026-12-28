"""YouTube Music: search with ytmusicapi, resolve playable audio with yt-dlp.

yt-dlp is used as a Python library (no spawning binaries), so a fix for a
YouTube change is just `pip install -U yt-dlp`.

Stream URLs from YouTube expire after a few hours and are tied to the IP that
asked for them, so they're cached in memory until shortly before they expire
and always proxied through Pulsar (the browser never talks to googlevideo).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlparse

from ..models import Track
from .tools import ydl_base_options

log = logging.getLogger("pulsar.youtube")

FORMATS = {
    # AAC first: plays in every browser, including iPhone Safari.
    "compat": "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio",
    "best": "bestaudio/best",
}
# Data saver: about a third of the data. Apple devices only play AAC, whose small version not every song has.
SMALL = {"aac": "bestaudio[ext=m4a][abr<=70]/worstaudio[ext=m4a]/" + FORMATS["compat"], "opus": "bestaudio[acodec=opus][abr<=72]/bestaudio[acodec=opus][abr<=55]/worstaudio[abr>=45]/bestaudio"}
EXPIRY_MARGIN = 10 * 60  # re-resolve 10 minutes before YouTube's own expiry
DEFAULT_TTL = 5 * 60 * 60


class SourceError(Exception):
    pass


def _short(e: Exception) -> str:
    """yt-dlp and requests errors can be paragraphs long; keep the useful bit for the UI."""
    text = str(e).replace("ERROR: ", "").strip().splitlines()[0] if str(e).strip() else type(e).__name__
    if "Max retries exceeded" in text or "NameResolution" in text or "ConnectError" in text:
        return "can't reach YouTube. Check your internet connection"
    if "not a bot" in text or "Sign in to confirm" in text:
        from .tools import signin_name

        if signin_name() == "Pulsar":
            return ("YouTube wants to check you're not a bot, even with your sign-in. "
                    "Sign in again in Settings > YouTube sign-in, or wait a while and try again")
        if signin_name():
            return (f"YouTube wants to check you're not a bot, even with your {signin_name()} sign-in. "
                    "Open youtube.com in that browser, play any video, close the browser, then try again")
        return "YouTube wants to check you're not a bot. Turn on Settings > YouTube sign-in to fix it"
    return text if len(text) <= 300 else text[:297] + "..."


@dataclass
class ResolvedStream:
    url: str
    headers: dict[str, str]
    mime: str
    expires_at: float
    format: dict = field(default_factory=dict)  # {"codec", "kbps", "hz"}, as far as YouTube says
    warnings: list[str] = field(default_factory=list)  # what yt-dlp complained about, for troubleshooting


class _Collect:
    """yt-dlp logger that keeps its warnings instead of printing them."""

    def __init__(self):
        self.warnings: list[str] = []

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        self.warnings.append(str(msg).removeprefix("WARNING: "))

    def error(self, msg):
        self.warnings.append(str(msg).removeprefix("ERROR: "))


def _yt_id(track_id: str) -> str:
    if not track_id.startswith("yt:"):
        raise SourceError(f"Not a YouTube track: {track_id}")
    vid = track_id[3:]
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
        raise SourceError(f"Bad YouTube id: {vid!r}")
    return vid


def _big_thumb(thumbs: list[dict] | None, video_id: str) -> str:
    if thumbs:
        url = max(thumbs, key=lambda t: t.get("width", 0)).get("url", "")
        # googleusercontent thumbnails can be requested at any size
        url = re.sub(r"=w\d+-h\d+", "=w544-h544", url)
        if url:
            return url
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def _seconds(item: dict) -> float | None:
    if item.get("duration_seconds"):
        return float(item["duration_seconds"])
    text = item.get("duration") or item.get("length")
    if not text or not isinstance(text, str):
        return None
    total = 0
    for part in text.split(":"):
        if not part.isdigit():
            return None
        total = total * 60 + int(part)
    return float(total)


def view_count(text) -> int | None:
    """"1.6B views" as a number."""
    m = re.match(r"\s*([\d.,]+)\s*([KMB]?)", str(text or ""), re.I)
    try:
        return int(float(m.group(1).replace(",", "")) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2).upper()]) if m else None
    except ValueError:
        return None


def to_track(item: dict, fallback_cover: list | None = None) -> Track | None:
    vid = item.get("videoId")
    if not vid:
        return None
    album = item.get("album")
    artists = [a for a in (item.get("artists") or []) if isinstance(a, dict) and a.get("name")]
    return Track(
        id=f"yt:{vid}",
        source="youtube",
        title=item.get("title") or "Untitled",
        artists=[a["name"] for a in artists],
        album=album.get("name") if isinstance(album, dict) else None,
        duration=_seconds(item),
        cover=_big_thumb(item.get("thumbnails") or item.get("thumbnail") or fallback_cover, vid),
        artist_id=next((a["id"] for a in artists if a.get("id")), None),
        album_id=album.get("id") if isinstance(album, dict) else None,
        explicit=item.get("isExplicit"),
        url=f"https://music.youtube.com/watch?v={vid}",
    )


def _big_image(thumbs: list[dict] | None) -> str | None:
    if not thumbs:
        return None
    url = max(thumbs, key=lambda t: t.get("width", 0)).get("url")
    return re.sub(r"=w\d+-h\d+", "=w544-h544", url) if url else None


def card(item: dict, hint: str | None = None) -> dict | None:
    """Turn a Home/artist shelf item into something the UI can show and open."""
    thumbs = item.get("thumbnails") or item.get("thumbnail")
    title = item.get("title") or item.get("name") or ""
    artists = item.get("artists") if isinstance(item.get("artists"), list) else []
    subtitle = ", ".join(a.get("name", "") for a in artists if isinstance(a, dict)) or item.get("year") or item.get("subscribers") or ""
    if item.get("videoId"):
        t = to_track(item)
        return {"type": "song", "title": title, "subtitle": t.artist_line if t else "", "cover": t.cover if t else None,
                "track": t.model_dump() if t else None}
    browse = item.get("browseId") or ""
    if hint == "artist" or browse.startswith("UC"):
        return {"type": "artist", "id": browse, "title": title, "subtitle": "Artist", "cover": _big_image(thumbs)} if browse else None
    if hint == "album" or browse.startswith("MPRE"):
        return {"type": "album", "id": browse, "title": title, "subtitle": str(subtitle), "cover": _big_image(thumbs),
                "year": str(item["year"]) if item.get("year") else None} if browse else None
    if item.get("playlistId"):
        author = item.get("author")
        if isinstance(author, list):
            author = ", ".join(a.get("name", "") for a in author if isinstance(a, dict))
        desc = item.get("description") or author or "Playlist"
        return {"type": "playlist", "id": item["playlistId"], "title": title, "subtitle": str(desc), "cover": _big_image(thumbs)}
    return None


def genre_cards(page) -> list[dict]:
    """Every playlist and album on a moods and genres page, in order, once each."""
    out: dict[str, dict] = {}

    def text(d) -> str:
        return "".join(r.get("text", "") for r in (d or {}).get("runs") or [])

    def walk(node) -> None:
        if isinstance(node, list):
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            item = node.get("musicTwoRowItemRenderer")
            if not isinstance(item, dict):
                for x in node.values():
                    walk(x)
                return
            browse = ((item.get("navigationEndpoint") or {}).get("browseEndpoint") or {}).get("browseId") or ""
            thumbs = (((item.get("thumbnailRenderer") or {}).get("musicThumbnailRenderer") or {}).get("thumbnail") or {}).get("thumbnails")
            entry = {"title": text(item.get("title")), "thumbnails": thumbs}
            if browse.startswith("VL"):
                c = card({**entry, "playlistId": browse[2:], "description": text(item.get("subtitle"))})
            elif browse.startswith("MPRE"):
                c = card({**entry, "browseId": browse, "year": text(item.get("subtitle"))}, "album")
                if c:
                    c["year"] = None  # the subtitle says more than a year here
            else:
                return
            if c and c["title"]:
                out.setdefault(c["id"], c)

    walk(page)
    return list(out.values())


def parse_youtube_url(url: str) -> tuple[str, str] | None:
    """('video', id) or ('playlist', id) for any YouTube / YouTube Music link."""
    from urllib.parse import parse_qs, urlparse

    u = urlparse(url.strip())
    host = (u.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    q = parse_qs(u.query)
    if host == "youtu.be":
        vid = u.path.strip("/").split("/")[0]
        return ("video", vid) if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) else None
    if host not in ("youtube.com", "music.youtube.com"):
        return None
    if u.path.startswith("/playlist") and q.get("list"):
        return ("playlist", q["list"][0])
    if q.get("v") and re.fullmatch(r"[A-Za-z0-9_-]{11}", q["v"][0]):
        return ("video", q["v"][0])
    m = re.match(r"^/(?:shorts|live|embed)/([A-Za-z0-9_-]{11})", u.path)
    if m:
        return ("video", m.group(1))
    if u.path.startswith("/browse/MPRE"):
        return ("album", u.path.split("/")[2])
    if u.path.startswith("/channel/UC"):
        return ("artist", u.path.split("/")[2])
    return None


class YouTubeSource:
    def __init__(self, quality: str = "compat"):
        self.views: dict[str, int] = {}  # song id -> how often it was played on YouTube, as radio found it
        self._videos: dict[str, str | None] = {}  # song id -> music video id (None = has none)
        self.format = FORMATS.get(quality, FORMATS["compat"])
        self._ytm = None
        self._cache: dict[str, ResolvedStream] = {}
        self._inflight: dict[str, asyncio.Task] = {}
        # Set when YouTube refuses Pulsar's own audio requests: songs then go
        # through yt-dlp's downloader (into the cache) instead, for this session.
        self.download_mode = False
        self.health = None  # told how each song went (health.py)
        self.about: dict[str, dict] = {}  # {track id: the text under the video, its chapters}

    # ---- search ----------------------------------------------------------
    @property
    def ytm(self):
        if self._ytm is None:
            from ytmusicapi import YTMusic

            self._ytm = YTMusic()
        return self._ytm

    async def search(self, query: str, kind: str = "songs", limit: int = 20) -> list[Track]:
        kind = kind if kind in ("songs", "videos") else "songs"
        try:
            items = await asyncio.to_thread(self.ytm.search, query, filter=kind, limit=limit)
        except Exception as e:
            log.warning("Search failed: %s", e)
            raise SourceError(f"Search failed: {_short(e)}.") from e
        return [t for t in (to_track(i) for i in items) if t][:limit]

    async def find_album(self, title: str, artist: str) -> str | None:
        """The browse id of an album or single, by name."""
        from ..importers import _norm
        items = await self._call("Looking for that album", lambda: self.ytm.search(f"{title} {artist}".strip(), filter="albums", limit=10))
        for i in items:
            by = " ".join(_norm(a.get("name") or "") for a in i.get("artists") or [])
            lead = _norm(artist).split(" ")[0] if artist else ""
            if i.get("browseId") and _norm(i.get("title") or "") == _norm(title) and lead in by:
                return i["browseId"]
        return None

    async def radio(self, track_id: str, limit: int = 25) -> list[Track]:
        """Endless-radio style 'up next' list seeded from one song."""
        vid = _yt_id(track_id)
        try:
            data = await asyncio.to_thread(self.ytm.get_watch_playlist, videoId=vid, limit=limit, radio=True)
        except Exception as e:
            log.warning("Radio failed: %s", e)
            raise SourceError(f"Couldn't start a radio from that song: {_short(e)}.") from e
        for i in data.get("tracks", []):  # how popular each one is, for Tune the radio
            if (n := view_count(i.get("views"))) and i.get("videoId"):
                self.views[f"yt:{i['videoId']}"] = n
        tracks = [t for t in (to_track(i) for i in data.get("tracks", [])) if t]
        return [t for t in tracks if t.id != track_id]

    async def video_for(self, track_id: str) -> str | None:
        """The music video to show behind a song (like Spotify's video/Canvas), if there is one.
        A video upload is its own video; a YouTube Music song points to its video counterpart."""
        if not track_id.startswith("yt:"):
            return None
        if track_id in self._videos:
            return self._videos[track_id]
        vid = _yt_id(track_id)
        found = None
        try:
            data = await asyncio.to_thread(self.ytm.get_watch_playlist, videoId=vid, limit=1)
            first = next((t for t in data.get("tracks", []) if t.get("videoId") == vid), None) or (data.get("tracks") or [{}])[0]
            kind = first.get("videoType") or ""
            if kind in ("MUSIC_VIDEO_TYPE_OMV", "MUSIC_VIDEO_TYPE_UGC", "MUSIC_VIDEO_TYPE_OFFICIAL_SOURCE_MUSIC"):
                found = vid
            elif (first.get("counterpart") or {}).get("videoId"):
                found = first["counterpart"]["videoId"]
        except Exception as e:
            log.info("No video lookup for %s: %s", vid, e)
            return None  # don't remember failures; try again next time
        self._videos[track_id] = found
        return found

    # ---- browsing (Home, artist, album, playlist pages) ----------------------
    async def _call(self, what: str, fn, *args, **kwargs):
        try:
            return await asyncio.to_thread(fn, *args, **kwargs)
        except Exception as e:
            log.warning("%s failed: %s", what, e)
            raise SourceError(f"{what} failed: {_short(e)}.") from e

    async def home(self, limit: int = 8) -> list[dict]:
        sections = await self._call("Loading Home", self.ytm.get_home, limit=limit)
        out = []
        for sec in sections or []:
            items = [c for c in (card(i) for i in sec.get("contents") or []) if c]
            if items:
                out.append({"title": sec.get("title") or "", "items": items})
        return out

    async def genres(self) -> list[dict]:
        """Moods and genres, in YouTube Music's groups: [{"title", "items": [{"title", "id"}]}]."""
        data = await self._call("Loading genres", self.ytm.get_mood_categories)
        return [{"title": name, "items": [{"title": i["title"], "id": i["params"]} for i in items]}
                for name, items in (data or {}).items() if items]

    async def genre(self, params: str) -> list[dict]:
        # Not ytmusicapi's get_mood_playlists: it gives up on the whole page when one item
        # isn't a playlist (a song or an album can be on there too).
        page = await self._call("Loading that genre", lambda: self.ytm._send_request(
            "browse", {"browseId": "FEmusic_moods_and_genres_category", "params": params}))
        return genre_cards(page)

    async def artist(self, channel_id: str) -> dict:
        a = await self._call("Loading that artist", self.ytm.get_artist, channel_id)
        songs = [t for t in (to_track(i) for i in (a.get("songs") or {}).get("results") or []) if t]
        return {
            "id": channel_id,
            "name": a.get("name") or "",
            "description": a.get("description") or "",
            "cover": _big_image(a.get("thumbnails")),
            "songs": [t.model_dump() for t in songs],
            "albums": [c for c in (card(i, "album") for i in (a.get("albums") or {}).get("results") or []) if c],
            "singles": [c for c in (card(i, "album") for i in (a.get("singles") or {}).get("results") or []) if c],
            "related": [c for c in (card(i, "artist") for i in (a.get("related") or {}).get("results") or []) if c],
        }

    async def discography(self, channel_id: str) -> dict:
        """The artist with every album, not only the ones on their page."""
        a = await self._call("Loading that artist", self.ytm.get_artist, channel_id)
        part = a.get("albums") or {}
        rows = part.get("results") or []
        if part.get("browseId") and part.get("params"):
            rows = await self._call("Loading their albums", self.ytm.get_artist_albums, part["browseId"], part["params"], limit=None) or rows
        return {"name": a.get("name") or "", "cover": _big_image(a.get("thumbnails")), "albums": [c for c in (card(i, "album") for i in rows) if c]}

    async def album(self, browse_id: str) -> dict:
        a = await self._call("Loading that album", self.ytm.get_album, browse_id)
        thumbs = a.get("thumbnails")
        album_ref = {"name": a.get("title"), "id": browse_id}
        tracks = []
        for i in a.get("tracks") or []:
            i = {**i, "album": i.get("album") if isinstance(i.get("album"), dict) else album_ref}
            if not i.get("artists"):
                i["artists"] = a.get("artists")
            t = to_track(i, fallback_cover=thumbs)
            if t:
                tracks.append(t)
        artists = [x for x in a.get("artists") or [] if isinstance(x, dict)]
        return {
            "id": browse_id,
            "name": a.get("title") or "",
            "kind": a.get("type") or "Album",
            "year": a.get("year"),
            "artists": [x.get("name") for x in artists if x.get("name")],
            "artist_id": next((x["id"] for x in artists if x.get("id")), None),
            "cover": _big_image(thumbs),
            "description": a.get("description") or "",
            "tracks": [t.model_dump() for t in tracks],
        }

    async def playlist(self, playlist_id: str, limit: int | None = 300) -> dict:
        p = await self._call("Loading that playlist", self.ytm.get_playlist, playlist_id, limit=limit)
        tracks = [t for t in (to_track(i) for i in p.get("tracks") or []) if t]
        author = p.get("author")
        return {
            "id": playlist_id,
            "name": p.get("title") or "",
            "author": author.get("name") if isinstance(author, dict) else (author or ""),
            "description": p.get("description") or "",
            "cover": _big_image(p.get("thumbnails")),
            "tracks": [t.model_dump() for t in tracks],
        }

    async def song(self, video_id: str) -> Track:
        """One video or song by id (for pasted links)."""
        data = await self._call("Loading that video", self.ytm.get_song, video_id)
        d = data.get("videoDetails") or {}
        if not d.get("videoId"):
            raise SourceError("That video isn't available.")
        return Track(
            id=f"yt:{d['videoId']}",
            source="youtube",
            title=d.get("title") or "Untitled",
            artists=[d["author"].removesuffix(" - Topic")] if d.get("author") else [],
            duration=float(d["lengthSeconds"]) if str(d.get("lengthSeconds", "")).isdigit() else None,
            cover=_big_thumb((d.get("thumbnail") or {}).get("thumbnails"), d["videoId"]),
            artist_id=d.get("channelId"),
            url=f"https://www.youtube.com/watch?v={d['videoId']}",
        )

    async def details(self, track_id: str) -> dict:
        """The text under a video and its chapters. Playing it already brought them along."""
        if track_id not in self.about:
            await asyncio.to_thread(self._resolve_blocking, track_id)
        return self.about.get(track_id) or {"description": "", "chapters": []}

    async def charts(self, country: str, name: str = "") -> dict:
        """What a country listens to: {"tracks", "artists", "about": the playlist's name}. A country without its own chart gets the best playlist about it."""
        def look() -> tuple[dict, list[dict]]:
            c = self.ytm.get_charts(country)
            own = country in ((c.get("countries") or {}).get("options") or [])
            lists = [x for k in ("daily", "weekly", "videos") for x in c.get(k) or []] if own else []
            if not lists and name:
                lists = self.ytm.search(f"Top songs {name}", filter="featured_playlists", limit=5) or self.ytm.search(f"{name} top hits", filter="community_playlists", limit=5)
            return {"artists": c.get("artists") or [] if own else []}, lists
        c, lists = await self._call("Asking what they play there", look)
        ids = [(x.get("playlistId") or x.get("browseId") or "").removeprefix("VL") for x in lists]
        p = await self.playlist(ids[0], limit=100) if ids and ids[0] else {"name": "", "tracks": []}
        return {"about": p["name"], "tracks": p["tracks"], "artists": [{"type": "artist", "id": a["browseId"], "title": a.get("title") or "", "subtitle": "Artist", "cover": _big_image(a.get("thumbnails"))} for a in c["artists"][:20] if a.get("browseId")]}

    async def hits(self, year: int) -> list[Track]:
        """What was big in a year, from YouTube Music's own playlists about it."""
        def look() -> list[str]:
            ids = []
            for kind in ("featured_playlists", "community_playlists"):
                rows = self.ytm.search(f"{year} hits", filter=kind, limit=10)
                ids += [(r.get("browseId") or "").removeprefix("VL") for r in rows if str(year) in (r.get("title") or "")]
                if ids:
                    break
            return [i for i in ids if i]
        ids = await self._call(f"Looking for {year}", look)
        lists = await asyncio.gather(*(self.playlist(i, limit=100) for i in ids[:3]), return_exceptions=True)
        return [Track(**t) for x in lists if not isinstance(x, BaseException) for t in x["tracks"]]

    # ---- streams ---------------------------------------------------------
    async def resolve(self, track_id: str, force: bool = False, small: str = "") -> ResolvedStream:
        """small: "aac" or "opus" for a smaller stream (data saver)."""
        song, track_id = track_id, f"{track_id}|{small}" if small else track_id
        cached = self._cache.get(track_id)
        if cached and not force and cached.expires_at > time.time():
            return cached
        # Browsers often fire two range requests at once; resolve only once.
        task = self._inflight.get(track_id)
        if task is None:
            task = asyncio.create_task(asyncio.to_thread(self._resolve_blocking, song, *([SMALL[small]] if small else [])))
            self._inflight[track_id] = task
        try:
            stream = await task
        except SourceError as e:
            if self.health:
                self.health.note("bad", str(e.__cause__ or e))
            raise
        finally:
            self._inflight.pop(track_id, None)
        self._cache[track_id] = stream
        if self.health:
            self.health.heard(stream.warnings)
        return stream

    def prefetch(self, track_id: str) -> None:
        """Warm the cache for a track we expect to play soon. Fire and forget."""
        if not track_id.startswith("yt:"):
            return
        cached = self._cache.get(track_id)
        if cached and cached.expires_at > time.time():
            return

        async def _go():
            try:
                await self.resolve(track_id)
            except Exception as e:
                log.debug("Prefetch failed for %s: %s", track_id, e)

        asyncio.create_task(_go())

    def forget(self, track_id: str) -> None:
        for k in (track_id, f"{track_id}|aac", f"{track_id}|opus"):
            self._cache.pop(k, None)

    def _resolve_blocking(self, track_id: str, wanted: str | None = None) -> ResolvedStream:
        import yt_dlp

        vid = _yt_id(track_id)
        collect = _Collect()
        opts = {**ydl_base_options(), "format": wanted or self.format, "skip_download": True,
                "logger": collect, "no_warnings": False}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
        except Exception as e:
            log.warning("Resolve failed for %s: %s | yt-dlp said: %s", vid, e, " / ".join(collect.warnings))
            raise SourceError(f"Couldn't get audio for that song: {_short(e)}.") from e
        if collect.warnings:
            log.info("yt-dlp warnings for %s: %s", vid, " / ".join(collect.warnings))

        self.about[track_id] = {"description": (info.get("description") or "")[:20_000],
                                "chapters": [{"start": float(c.get("start_time") or 0), "title": str(c.get("title") or "")[:200]} for c in info.get("chapters") or []]}
        while len(self.about) > 200:
            self.about.pop(next(iter(self.about)), None)
        url = info.get("url")
        if not url:
            raise SourceError(f"No playable audio stream found for {vid}")
        ext = info.get("ext") or ""
        mime = {"m4a": "audio/mp4", "mp4": "audio/mp4", "webm": "audio/webm", "opus": "audio/ogg"}.get(ext, "audio/mp4")

        expires_at = time.time() + DEFAULT_TTL
        exp = parse_qs(urlparse(url).query).get("expire")
        if exp and exp[0].isdigit():
            expires_at = min(expires_at, int(exp[0]) - EXPIRY_MARGIN)

        return ResolvedStream(url=url, headers=dict(info.get("http_headers") or {}), mime=mime,
                              expires_at=expires_at, warnings=collect.warnings,
                              format={"codec": info.get("acodec"), "kbps": info.get("abr"), "hz": info.get("asr")})
