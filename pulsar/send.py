"""Send to Pulsar: a link or a page's title from somewhere else (the browser button, a phone's share sheet) becomes
songs, and they go where you asked."""
from __future__ import annotations

import html
import re

from . import webfetch
from .importers import fetch_spotify_embed, match, parse_spotify_url
from .models import Track
from .sources.youtube import parse_youtube_url

WAYS = ("play", "next", "queue", "like")
LINK = re.compile(r"https?://[^\s<>\"]+")
# What sites put around a song's name in the tab's title.
TAILS = re.compile(r"\s*(?:[|·•–—-]\s*)?(?:on )?(?:Apple Music|TIDAL|Bandcamp|Deezer|Amazon Music|YouTube(?: Music)?|Spotify|SoundCloud|Genius(?: Lyrics)?|Last\.fm|Shazam|Qobuz|Discogs|Wikipedia)\s*$", re.I)
HEADS = re.compile(r"^\(\d+\)\s*|^[▶►]\s*|^\u200e")
NOISE = re.compile(r"\s*[\[(](?:official|lyrics?|music|audio|video|visuali[sz]er|hd|4k|hq)[^\])]*[\])]", re.I)


class CantSend(Exception):
    pass


async def title_of(http, url: str) -> str:
    """What a page calls itself, for a link that came without its title."""
    try:
        r = await webfetch.get(http, url, {"Accept": "text/html", "User-Agent": "Mozilla/5.0 (compatible; Pulsar)"})
    except Exception:
        return ""
    page = b""
    try:
        async for part in r.aiter_bytes():
            page += part
            if len(page) > 400_000 or b"</head>" in page:
                break
    except Exception:
        pass
    finally:
        await r.aclose()
    text = page.decode("utf-8", "replace")
    for tag in re.findall(r"<meta\b[^>]*>", text, re.I):
        if re.search(r"(?:property|name)\s*=\s*[\"']og:title[\"']", tag, re.I) and (m := re.search(r"content\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", tag, re.I)):
            return html.unescape(m[1] or m[2] or "").strip()
    m = re.search(r"<title[^>]*>([^<]*)", text, re.I)
    return html.unescape(m[1]).strip() if m else ""


def name_from(title: str) -> str:
    """A tab's title as something to search for."""
    t = HEADS.sub("", title or "").strip()
    for _ in range(3):
        t = TAILS.sub("", t).strip(" -|·•–—")
    t = NOISE.sub("", t)
    t = re.sub(r"\s+(?:-\s+)?(?:song|single|album|EP)(?: and lyrics)?\s+by\s+", " ", t, flags=re.I)
    t = re.sub(r"\s+lyrics$|\blyrics\b\s*$", "", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip()[:150]


async def songs(st, url: str = "", title: str = "", artist: str = "") -> tuple[str, list[Track]]:
    """(what it is, its songs). A title and artist the site gave beat the tab's title."""
    found = LINK.search(url or "") or LINK.search(title or "")
    link = found.group(0).rstrip(").,") if found else ""
    if sp := parse_spotify_url(link):
        kind, sid = sp
        name, wanted = await fetch_spotify_embed(st.http, kind, sid)
        got = [t for t in [await match(st.youtube, w) for w in wanted[:60]] if t]
        if got:
            return (got[0].title if kind == "track" else name), got
        raise CantSend("Those songs aren't on YouTube Music")
    if yt := parse_youtube_url(link):
        kind, yid = yt
        if kind == "video":
            t = await st.youtube.song(yid)
            return t.title, [t]
        if kind == "album":
            a = await st.youtube.album(yid)
        elif kind == "playlist":
            a = await st.youtube.playlist(yid, limit=200)
        else:
            raise CantSend("Open one of their songs or albums and send that")
        return a.get("name") or "that list", [t if isinstance(t, Track) else Track(**t) for t in a["tracks"]]
    if re.search(r"(^|//|\.)soundcloud\.com/\S+/\S+|on\.soundcloud\.com/", link):
        name, got = await st.soundcloud.from_url(link)
        if got:
            return name or got[0].title, got
    if link and not LINK.sub("", title).strip() and not artist:
        title = await title_of(st.http, link)
    ask = f"{artist} {title}".strip() if artist else name_from(LINK.sub("", title))
    if len(ask) < 2:
        raise CantSend("There's no song on that page that Pulsar can find")
    got = await st.youtube.search(ask, limit=3)
    if not got:
        raise CantSend(f"Couldn't find {ask}")
    return got[0].title, got[:1]


async def send(st, way: str, requester: str | None = None, **what) -> str:
    """Does it, and returns what to tell the person."""
    name, got = await songs(st, **what)
    many = f"{name} ({len(got)} songs)" if len(got) > 1 else f"{got[0].title} by {got[0].artist_line}"
    p = st.player
    if way == "play":
        p.play(got, 0, requester)
        return f"Playing {many}"
    if way == "next":
        p.play_next(got, requester)
        return f"Up next: {many}"
    if way == "like":
        if len(got) > 1:
            st.db.create_playlist(name, origin="link", origin_url=what.get("url") or None, tracks=got)
            p._broadcast({"type": "synced"})
            return f"Saved {many} as a playlist"
        st.db.like(got[0])
        p._changed()
        p._broadcast({"type": "synced"})
        return f"Added {many} to Liked Songs"
    p.add(got, requester)
    return f"In your queue: {many}"
