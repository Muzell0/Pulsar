"""Playlists, downloads, imports and browse pages (Home, artist, album)."""
from __future__ import annotations

import asyncio
import functools
import re
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

from .. import shape
from ..cache import DownloadError
from ..offline import KEY, LIMITS
from ..importers import ImportError_, fetch_spotify_embed, match, parse_export, parse_spotify_url
from ..models import Track
from ..platforms import NAMES, PlatformError, parse_deezer, platform_of
from ..sources.soundcloud import SoundCloudError
from ..sources.youtube import SourceError, parse_youtube_url

from .platforms import since

router = APIRouter(prefix="/api")
MAX_UPLOAD = 200 * 1024 * 1024


def _st(request: Request):
    return request.app.state


def _decorate(request: Request, tracks: list[Track] | list[dict]) -> list[dict]:
    st = _st(request)
    saved, marks, sounds, tired = st.db.downloaded_ids(), st.songs.all(), st.ear.all(), st.rest.all()
    out = []
    for t in tracks:
        d = t.model_dump() if isinstance(t, Track) else dict(t)
        st.fixes.apply(d)
        d["liked"] = st.db.is_liked(d)  # this copy, or another copy of the same song
        d["downloaded"] = d["id"] in saved
        d.update(marks.get(d["id"], {}))
        if heard := sounds.get(d["id"]):
            d["sound"] = heard
        if d["id"] in tired:
            d["resting"] = tired[d["id"]]["until"]
        if why := st.player.blocked(d):
            d["blocked"] = why
        out.append(d)
    return out


@router.get("/percents")
def percents(request: Request):
    """How much you like each song, in percent: the column you can turn on in Settings > Customize."""
    return _st(request).db.percents()


def _source_errors(fn):
    """Turn 'YouTube/SoundCloud/Spotify said no' into a readable 502 for the UI."""
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except (SourceError, SoundCloudError, ImportError_, DownloadError, PlatformError) as e:
            raise HTTPException(502, str(e))
    return wrapper


# ---- playlists -------------------------------------------------------------------
class NewPlaylist(BaseModel):
    name: str = Field(default="New playlist", max_length=120)
    description: str = Field(default="", max_length=2000)
    tracks: list[Track] = Field(default=[], max_length=10000)


class PlaylistEdit(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=2000)


class TracksIn(BaseModel):
    tracks: list[Track] = Field(min_length=1, max_length=10000)


class AddIn(TracksIn):
    # Songs the playlist already has: add them again, leave them out, or change nothing
    # and say how many there are so the app can ask you.
    duplicates: str = Field(default="add", pattern=r"^(add|skip|ask)$")


class IndexIn(BaseModel):
    index: int


class MoveIn(BaseModel):
    src: int
    dst: int


@router.get("/playlists")
def list_playlists(request: Request):
    return {"playlists": _st(request).db.playlists()}


@router.get("/library/summary")
def summary(request: Request):
    """Everything the 'Your Library' sidebar needs in one call."""
    db = _st(request).db
    playlists = db.playlists()
    for p in playlists:
        # Someone else's playlist you saved on Spotify: lives in the "Saved playlists" group.
        p["since"], p["since_kind"] = since(p)
        p["platforms"] = [platform_of(p["origin"]), *(k for k in _st(request).platforms.data["copies"].get(p["id"], {}))]
        p["saved"] = p["origin"] == "spotify-sync" and p["owner"] is not None and not p["collaborative"]
    return {
        "playlists": playlists,
        "folders": db.folders(),
        "meta": db.library_meta(),
        "liked": len(db.liked_ids()),
        "downloads": len(db.downloaded_ids()),
        "offline": _st(request).offline.status(),
        "local": db.local_count(),
        "podcasts": _st(request).podcasts.count(),
        "books": _st(request).books.count(),
        "tidal": _st(request).platforms.tidal.connected,
        "artists": db.followed_artists(),
        "tags": _st(request).songs.tags(),
        "smart": _st(request).smart.all(),
        "marked": len(_st(request).songs.all()),
    }


# ---------- folders, pins, recents ----------
class FolderIn(BaseModel):
    name: str = Field(default="New folder", max_length=200)
    parent_id: str | None = None


class FolderEdit(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    parent_id: str | None = None
    move: bool = False  # True: also set parent_id (None = top level)


class PlaylistFolderIn(BaseModel):
    folder_id: str | None = None


PIN_ITEM = re.compile(r"(liked|downloads|local|saved|marks|smart:[\w-]+|playlist:[\w-]+|folder:[\w-]+)")


class LibraryItemIn(BaseModel):
    item: str = Field(pattern=r"^(liked|downloads|local|saved|marks|smart:[\w-]+|playlist:[\w-]+|folder:[\w-]+|artist:[\w-]+)$")
    pinned: bool = True


def _own_folder(request: Request, fid: str) -> dict:
    f = _st(request).db.folder(fid)
    if not f:
        raise HTTPException(404, "That folder doesn't exist anymore")
    if f["origin"] == "spotify":
        raise HTTPException(409, "This folder comes from your Spotify app. Change it there and it updates here on the next sync.")
    return f


@router.post("/folders")
def create_folder(body: FolderIn, request: Request):
    try:
        return {"id": _st(request).db.create_folder(body.name, body.parent_id)}
    except KeyError:
        raise HTTPException(404, "That folder doesn't exist anymore")


@router.patch("/folders/{fid}")
def edit_folder(fid: str, body: FolderEdit, request: Request):
    _own_folder(request, fid)
    try:
        _st(request).db.update_folder(fid, name=body.name, parent_id=body.parent_id if body.move else False)
    except KeyError:
        raise HTTPException(404, "That folder doesn't exist anymore")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.delete("/folders/{fid}")
def delete_folder(fid: str, request: Request):
    _own_folder(request, fid)
    _st(request).db.delete_folder(fid)
    return {"ok": True}


@router.put("/playlists/{pid}/folder")
def move_to_folder(pid: str, body: PlaylistFolderIn, request: Request):
    """Works for every playlist, Spotify ones too (sync then leaves its folder alone)."""
    try:
        _st(request).db.move_playlist(pid, body.folder_id)
    except KeyError:
        raise HTTPException(404, "That playlist or folder doesn't exist anymore")
    return {"ok": True}


@router.put("/library/pin")
def pin(body: LibraryItemIn, request: Request):
    _st(request).db.pin(body.item, body.pinned)
    return {"ok": True}


class PinOrderIn(BaseModel):
    items: list[str] = Field(max_length=200)


@router.put("/library/pins")
def pin_order(body: PinOrderIn, request: Request):
    """Set the pinned items and their order, top first."""
    bad = [i for i in body.items if not PIN_ITEM.fullmatch(i)]
    if bad:
        raise HTTPException(422, f"Not something that can be pinned: {bad[0]}")
    _st(request).db.set_pin_order(list(dict.fromkeys(body.items)))
    return {"ok": True}


@router.put("/library/touch")
def touch(body: LibraryItemIn, request: Request):
    """Remember you just opened or played this, for the Recents sort."""
    _st(request).db.touch(body.item)
    return {"ok": True}


@router.post("/playlists")
def create_playlist(body: NewPlaylist, request: Request):
    pid = _st(request).db.create_playlist(body.name, body.description, tracks=body.tracks)
    return {"id": pid}


@router.get("/playlists/{pid}")
def get_playlist(pid: str, request: Request):
    p = _st(request).db.playlist(pid)
    if not p:
        raise HTTPException(404, "That playlist doesn't exist anymore")
    p["tracks"] = _decorate(request, p["tracks"])
    for t, (added_at, added_by) in zip(p["tracks"], p.pop("added")):
        t["added_at"], t["added_by"] = added_at or None, added_by
    p["sections"] = _st(request).sections.runs([t["id"] for t in p["tracks"]], _st(request).sections.raw(pid))
    p["inside"] = [{**x, "songs": [{**t, "from": {"list": r["list"], "index": r["index"]}} for r, t in zip(x["songs"], _decorate(request, [r["track"] for r in x["songs"]]))]}
                   for x in shape.inside(_st(request).db, pid)]
    p["since"], p["since_kind"] = since(p)
    p["platform"] = platform_of(p["origin"])
    if shared := _st(request).friends.together.of(pid):
        who = shared.pop("who")
        p["shared"], p["me"] = shared, "You"
        for t in p["tracks"]:
            t["added_by"] = who.get(t["id"], "You")
    p["copies"] = _st(request).platforms.copies(pid)
    if p["origin"] == "spotify-sync":
        st = _st(request)
        info = st.db.spotify_id_for(pid) or {}
        p["spotify_found"], p["spotify_total"] = info.get("found"), info.get("total")
        p["spotify_loaded"] = bool(info.get("loaded", 1))
        p["spotify_loading"] = st.spotify.loading(pid)
        p["spotify_load_error"] = st.spotify._load_errors.get(pid)
        me = (st.spotify._token or {}).get("user_id")
        p["me"] = me
    return p


@router.patch("/playlists/{pid}")
def edit_playlist(pid: str, body: PlaylistEdit, request: Request):
    _editable(request, pid)
    if not _st(request).db.update_playlist(pid, body.name, body.description):
        raise HTTPException(404, "That playlist doesn't exist anymore")
    return {"ok": True}


@router.delete("/playlists/{pid}")
def delete_playlist(pid: str, request: Request):
    if not _st(request).db.delete_playlist(pid):
        raise HTTPException(404, "That playlist doesn't exist anymore")
    return {"ok": True}


def _editable(request: Request, pid: str) -> None:
    if _st(request).db.playlist_origin(pid) == "spotify-sync":
        raise HTTPException(409, "This playlist mirrors Spotify, so change it in Spotify. Or make a copy to edit it here.")


@router.post("/playlists/{pid}/tracks")
def add_tracks(pid: str, body: AddIn, request: Request):
    _editable(request, pid)
    db, tracks = _st(request).db, body.tracks
    if body.duplicates != "add":
        p = db.playlist(pid)
        have = {t.id for t in p["tracks"]} if p else set()
        new = [t for t in tracks if t.id not in have]
        if body.duplicates == "ask" and len(new) < len(tracks):
            return {"added": 0, "duplicates": len(tracks) - len(new)}
        tracks = new
    try:
        n = db.add_to_playlist(pid, tracks) if tracks else 0
    except KeyError:
        raise HTTPException(404, "That playlist doesn't exist anymore")
    return {"added": n}


@router.post("/playlists/{pid}/remove")
def remove_track(pid: str, body: IndexIn, request: Request):
    _editable(request, pid)
    db = _st(request).db
    try:
        gone = db.remove_from_playlist(pid, body.index)
    except IndexError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "undo": _st(request).undo.add(lambda: db.restore_to_playlist(pid, gone))}


@router.post("/playlists/{pid}/move")
def move_track(pid: str, body: MoveIn, request: Request):
    _editable(request, pid)
    try:
        _st(request).db.move_in_playlist(pid, body.src, body.dst)
    except IndexError as e:
        raise HTTPException(400, str(e))
    st = _st(request)
    if st.sections.raw(pid)["list"]:
        st.sections.moved(pid, [t.id for t in st.db.playlist(pid)["tracks"]], body.dst)
    return {"ok": True}


# ---- downloads -------------------------------------------------------------------
@router.get("/downloads")
def list_downloads(request: Request):
    st = _st(request)
    return {"tracks": _decorate(request, st.db.downloads()), "active": st.downloads.active}


@router.post("/downloads")
async def download(body: TracksIn, request: Request):
    """Save songs for offline listening. Runs in the background, and carries on after a restart."""
    st = _st(request)
    have = st.db.downloaded_ids()
    queued = [t for t in body.tracks if t.source != "local"]
    for t in queued:
        if t.id in have:  # here for a playlist: now it's yours too, and stays when the playlist's go
            await st.downloads.ensure(t, pin=True)
    st.db.offline_pick([t for t in queued if t.id not in have])
    st.offline.wake()
    return {"queued": len(queued)}


@router.delete("/downloads/{track_id}")
def remove_download(track_id: str, request: Request):
    """A song a downloaded playlist has stays for as long as that does: `kept_by` says which."""
    st = _st(request)
    st.db.offline_unpick(track_id)
    if names := st.db.offline_lists_with(track_id):
        st.db.leave_download_to_lists(track_id)
        return {"ok": True, "kept_by": names}
    return {"ok": st.downloads.remove(track_id), "kept_by": []}


# ---- playlists kept downloaded (offline.py) ------------------------------------------
class OfflinePrefs(BaseModel):
    limit_gb: int | None = None
    small: bool | None = None


def _offline_key(request: Request, key: str) -> str:
    if not KEY.match(key) or (key != "liked" and not _st(request).db.playlist(key.split(":", 1)[1])):
        raise HTTPException(404, "Playlist not found")
    return key


@router.get("/offline")
def offline_status(request: Request, since: int | None = None):
    """How the downloads are going. since: also which songs finished after that `count`."""
    return _st(request).offline.status(since)


@router.patch("/offline")
async def offline_prefs(body: OfflinePrefs, request: Request):
    if body.limit_gb is not None and body.limit_gb not in LIMITS:
        raise HTTPException(400, "Pick one of the limits")
    return _st(request).offline.set_prefs(body.model_dump(exclude_none=True))


@router.delete("/offline")
async def offline_remove_all(request: Request):
    """Delete every download and stop keeping playlists downloaded."""
    return await _st(request).offline.remove_all()


@router.put("/offline/{key}")
async def offline_on(key: str, request: Request):
    return _st(request).offline.turn_on(_offline_key(request, key))


@router.delete("/offline/{key}")
async def offline_off(key: str, request: Request):
    if not KEY.match(key):
        raise HTTPException(404, "Playlist not found")
    return await _st(request).offline.turn_off(key)


# ---- browse ------------------------------------------------------------------------
STATS_RANGES = {"month": 28, "half": 182, "all": 0}  # days back; 0 is all time


@router.get("/stats")
def listening_stats(request: Request, range: str = "month"):
    """Your listening: plays, about how many minutes, and your most played songs and artists."""
    days = STATS_RANGES.get(range, 28)
    since = time.time() - days * 86400 if days else 0
    stats = _st(request).db.listening_stats(since)
    decorated = _decorate(request, stats["top_tracks"])
    for d, t in zip(decorated, stats["top_tracks"]):
        d["plays"] = t["plays"]
    return {**stats, "top_tracks": decorated, "range": range if range in STATS_RANGES else "month"}


def week_start(back: int = 0) -> float:
    """Midnight on Monday, this week or some weeks ago, on this PC's clock."""
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return (today - timedelta(days=today.weekday() + 7 * back)).timestamp()


@router.get("/stats/week")
def week_stats(request: Request, back: int = Query(0, ge=0, le=520)):
    """One Monday to Sunday: totals, tops, songs you'd never played before, and the minutes of
    the eight weeks up to it (oldest first)."""
    db = _st(request).db
    edges = [week_start(back + n) for n in range(7, -2, -1)]
    since, until = edges[-2], edges[-1]
    stats = db.listening_stats(since, 50, until)
    top = _decorate(request, stats["top_tracks"])
    for d, t in zip(top, stats["top_tracks"]):
        d["plays"] = t["plays"]
    minutes = db.minutes_between(edges)
    return {**stats, "top_tracks": top, "back": back, "start": since, "end": until,
            "new_tracks": _decorate(request, _st(request).past.new_between(since, until)),
            "weeks": [{"start": s, "minutes": m} for s, m in zip(edges, minutes)]}


@router.get("/home")
@_source_errors
async def home(request: Request):
    st = _st(request)
    try:
        sections = await st.youtube.home()
    except SourceError as e:
        sections, error = [], str(e)
    else:
        error = None
    month_ago = time.time() - 30 * 86400
    fresh = [_release_card(r) for r in st.db.releases(30) if r["is_new"] and r["found_at"] > month_ago]
    return {
        "releases": fresh,
        "unseen": st.db.unseen_releases(),
        "recent": _decorate(request, st.db.recent(12)),
        "playlists": st.db.playlists()[:8],
        "sections": sections,
        "error": error,
    }


@router.get("/artist/{channel_id}")
@_source_errors
async def artist(channel_id: str, request: Request):
    a = await _st(request).youtube.artist(channel_id)
    a["songs"] = _decorate(request, a["songs"])
    a["following"] = _st(request).db.is_following(channel_id)
    return a


# ---- following artists, and their new releases ------------------------------------
class FollowBody(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    cover: str | None = Field(default=None, max_length=2000)


def _release_card(r: dict) -> dict:
    return {"type": "album", "id": r["browse_id"], "title": r["title"], "cover": r["cover"],
            "subtitle": " · ".join(x for x in (r["kind"], r["artist"]) if x), "artist": r["artist"],
            "artist_id": r["artist_id"], "kind": r["kind"], "year": r["year"],
            "new": bool(r["is_new"]), "seen": bool(r["seen"]), "found_at": r["found_at"]}


def _artist_card(a: dict) -> dict:
    return {"type": "artist", "id": a["artist_id"], "title": a["name"], "subtitle": "Artist", "cover": a["cover"]}


@router.get("/artists/followed")
async def followed(request: Request):
    return {"artists": [_artist_card(a) for a in _st(request).db.followed_artists()]}


@router.put("/artists/{channel_id}/follow")
async def follow(channel_id: str, body: FollowBody, request: Request):
    """Follow an artist. Pulsar notes what they've already put out, then tells you about new things."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", channel_id):
        raise HTTPException(400, "That isn't a YouTube Music artist")
    st = _st(request)
    st.releases.follow(channel_id, body.name.strip(), body.cover)

    async def first_look():
        for a in st.db.followed_artists():
            if a["artist_id"] == channel_id and a["checked_at"] is None:
                try:
                    await st.releases.check_artist(a)
                except Exception:
                    pass  # the regular check tries again
    asyncio.get_running_loop().create_task(first_look())
    st.player._broadcast({"type": "follows"})  # every device's Your Library updates
    return {"following": True}


@router.delete("/artists/{channel_id}/follow")
async def unfollow(channel_id: str, request: Request):
    st = _st(request)
    st.releases.unfollow(channel_id)
    st.player._broadcast({"type": "follows"})
    return {"following": False}


@router.get("/releases")
async def releases(request: Request):
    """What's new: releases from artists you follow (new since you followed, then the rest of this year)."""
    st = _st(request)
    return {"releases": [_release_card(r) for r in st.db.releases()],
            "unseen": st.db.unseen_releases(),
            "artists": [_artist_card(a) for a in st.db.followed_artists()], "labels": len(st.labels.all()),
            "checking": st.releases.checking, "last_check": st.releases.last_check}


@router.post("/releases/seen")
async def releases_seen(request: Request):
    st = _st(request)
    st.db.mark_releases_seen()
    st.player._broadcast({"type": "releases", "unseen": 0})
    return {"ok": True}


@router.post("/releases/check")
async def releases_check(request: Request):
    """Look for new releases right now (What's new > Check now)."""
    found = await _st(request).releases.check_all(force=True)
    return {"found": [_release_card(r) for r in found], "unseen": _st(request).db.unseen_releases()}


@router.get("/album/{browse_id}")
@_source_errors
async def album(browse_id: str, request: Request):
    st = _st(request)
    if browse_id.startswith("mb:"):  # from a label you follow: only its name is known until now
        r = st.db.release(browse_id)
        found = r and await st.youtube.find_album(r["title"], r["artist"])
        if not found:
            raise HTTPException(404, f"{r['title']} isn't on YouTube Music yet" if r else "That release is gone")
        browse_id = found
    a = await st.youtube.album(browse_id)
    a["tracks"] = _decorate(request, a["tracks"])
    return a


@router.get("/ytplaylist/{playlist_id}")
@_source_errors
async def yt_playlist(playlist_id: str, request: Request):
    p = await _st(request).youtube.playlist(playlist_id)
    p["tracks"] = _decorate(request, p["tracks"])
    return p


# ---- import ------------------------------------------------------------------------
class LinkIn(BaseModel):
    url: str = Field(min_length=4, max_length=2000)
    save: bool = True  # create a playlist for multi-song links


@router.post("/import/link")
@_source_errors
async def import_link(body: LinkIn, request: Request):
    """Paste anything: YouTube video/playlist, SoundCloud track/set, Spotify playlist/album/track."""
    st = _st(request)
    url = body.url.strip()

    sp = parse_spotify_url(url)
    if sp:
        kind, sid = sp
        name, songs = await fetch_spotify_embed(st.http, kind, sid)
        if not songs:
            raise HTTPException(404, "That Spotify page has no songs")
        if kind == "track" and not body.save:  # just to hear it
            t = await match(st.youtube, songs[0])
            if not t:
                raise HTTPException(404, f"{songs[0].title} isn't on YouTube Music")
            return {"kind": "tracks", "tracks": _decorate(request, [t])}
        job = st.importer.start(name, [(name, songs)], origin="spotify", origin_url=url)
        return {"kind": "job", "job": job.public()}

    yt = parse_youtube_url(url)
    if yt:
        kind, yid = yt
        if kind == "video":
            t = await st.youtube.song(yid)
            return {"kind": "tracks", "tracks": _decorate(request, [t])}
        if kind in ("album", "artist"):
            return {"kind": kind, "id": yid}
        p = await st.youtube.playlist(yid, limit=None)
        tracks = [Track(**t) for t in p["tracks"]]
        if body.save and tracks:
            pid = st.db.create_playlist(p["name"] or "YouTube playlist", origin="youtube", origin_url=url, tracks=tracks)
            return {"kind": "playlist", "id": pid, "count": len(tracks)}
        return {"kind": "tracks", "tracks": _decorate(request, tracks)}

    if re.search(r"(^|//|\.)soundcloud\.com/|on\.soundcloud\.com/", url):
        name, tracks = await st.soundcloud.from_url(url)
        if not tracks:
            raise HTTPException(404, "No playable songs at that SoundCloud link")
        if name and body.save:
            pid = st.db.create_playlist(name, origin="soundcloud", origin_url=url, tracks=tracks)
            return {"kind": "playlist", "id": pid, "count": len(tracks)}
        return {"kind": "tracks", "tracks": _decorate(request, tracks)}

    dz = parse_deezer(url) if "deezer.com" in url else None
    if dz and dz[0] == "playlist":
        p = await st.platforms.deezer.playlist(dz[1])
        return {"kind": "job", "job": st.importer.start(p.name, [p], origin="deezer").public()}

    raise HTTPException(400, "Pulsar can open YouTube, YouTube Music, SoundCloud, Spotify and Deezer links.")


@router.post("/import/youtube-music")
async def import_youtube_music(request: Request):
    """Liked songs and every playlist in your YouTube Music library, using Pulsar's YouTube sign-in."""
    from .. import signin, ytm_library

    st = _st(request)
    text = signin.load(st.settings.data_dir)
    if not text:
        raise HTTPException(400, "Sign in to YouTube first (Settings > YouTube sign-in), then Pulsar can read your library.")
    try:
        ytm_library.headers(text)
    except ytm_library.LibraryError as e:
        raise HTTPException(400, str(e))

    async def read():
        liked, playlists = await ytm_library.read_async(text)
        return liked, [(name, f"https://music.youtube.com/playlist?list={pid}", tracks) for name, pid, tracks in playlists]

    job = st.importer.start_direct("Your YouTube Music library", [], [], origin="youtube", read=read())
    return {"job": job.public()}


class ProfileIn(BaseModel):
    profile: str = Field(min_length=2, max_length=300)


@router.post("/import/soundcloud-profile")
async def import_soundcloud_profile(body: ProfileIn, request: Request):
    """A public SoundCloud profile's liked songs and sets."""
    from ..sources.soundcloud import parse_profile

    user = parse_profile(body.profile)
    if not user:
        raise HTTPException(400, "Paste a SoundCloud profile link, like soundcloud.com/yourname.")
    job = _st(request).importer.start_direct(f"SoundCloud: {user}", [], [], origin="soundcloud",
                                             read=_st(request).soundcloud.profile(user))
    return {"job": job.public(), "user": user}


@router.post("/import/spotify-export")
async def import_spotify_export(request: Request, files: list[UploadFile] = File(...), platform: str = Form("")):
    """Any app's music as a file: Spotify's data download, Library.xml, CSVs, or Pulsar's own JSON."""
    blobs, total = {}, 0
    for f in files:
        data = await f.read()
        total += len(data)
        if total > MAX_UPLOAD:
            raise HTTPException(413, "That's more than 200 MB. Pick just the JSON or CSV files.")
        blobs[f.filename or "upload"] = data
    try:
        export = parse_export(blobs)
    except ImportError_ as e:
        raise HTTPException(400, str(e))
    origin = platform if platform in NAMES else export.platform if export.platform in NAMES else "spotify"
    job = _st(request).importer.start(f"Your {NAMES[origin]} library", export.playlists, liked=export.liked, origin=origin)
    return {"platform": NAMES[origin], "job": job.public(), "liked": len(export.liked), "playlists": len(export.playlists)}


@router.get("/import/jobs")
def jobs(request: Request):
    return {"jobs": [j.public() for j in sorted(_st(request).importer.jobs.values(), key=lambda j: -j.started_at)]}


@router.get("/import/jobs/{job_id}")
def job(job_id: str, request: Request):
    j = _st(request).importer.jobs.get(job_id)
    if not j:
        raise HTTPException(404, "No import with that id")
    return j.public()
