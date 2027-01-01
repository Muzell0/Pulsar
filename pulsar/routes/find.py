"""Finding something to play: the surprise button, albums to finish, why a song was suggested, labels."""
from __future__ import annotations

import asyncio
import json
import random
import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..db import song_key
from ..models import Track
from ..musicbrainz import MusicBrainzError
from .library import _decorate, _source_errors, _st

router = APIRouter(prefix="/api")
YEAR, MONTH = 365 * 86400, 30 * 86400
ENOUGH = 3        # songs you have from an album before it's worth finishing
MOST = 14         # albums looked at for the shelf


def _owned(st) -> dict[str, tuple[dict, float]]:
    """{song_key: (song, when you got it)}: what you liked or put in a playlist."""
    out: dict[str, tuple[dict, float]] = {}
    with st.db.conn() as c:
        for q in ("SELECT track, added_at FROM playlist_items", "SELECT track, liked_at AS added_at FROM likes"):
            for r in c.execute(q):
                t = json.loads(r["track"])
                k, at = song_key(t), r["added_at"] or 0
                out[k] = (t, min(at, out[k][1]) if k in out else at)
    return out


# ---- the surprise button ----
@router.get("/surprise")
def surprise(request: Request):
    """Songs you have and haven't heard in a year, in a random order."""
    tracks, last = pick_surprise(_st(request))
    return {"tracks": _decorate(request, tracks), "last": last}


def pick_surprise(st) -> tuple[list[dict], float | None]:
    now = time.time()
    last = {p.key: p.at for p in st.past.plays()}
    owned = _owned(st)
    with st.db.conn() as c:
        since = {r["id"]: r["mtime"] for r in c.execute("SELECT id, mtime FROM local_tracks")}
    for t in st.db.local_tracks(limit=-1):  # your own files are yours without a like
        owned.setdefault(song_key(t) if t.artists else t.id, (t.model_dump(), since.get(t.id, 0)))
    left = [(t, last.get(k)) for k, (t, got) in owned.items()
            if (last[k] < now - YEAR if k in last else got < now - MONTH)]
    heard = [x for x in left if x[1]]  # one you once played beats one you never did
    random.shuffle(left)
    first = random.choice(heard) if heard and random.random() < 0.7 else left[0] if left else None
    if not first:
        return [], None
    rest = [t for t, _ in left if t["id"] != first[0]["id"]][:29]
    return [first[0], *rest], first[1]


# ---- albums to finish ----
@router.get("/unfinished")
async def unfinished(request: Request):
    """Albums you have three or more songs from and never heard all of."""
    st = _st(request)
    owned = await asyncio.to_thread(_owned, st)
    heard = {p.key for p in await asyncio.to_thread(st.past.plays)}
    mine: dict[str, set[str]] = {}
    for k, (t, _) in owned.items():
        if str(t.get("album_id") or "").startswith("MPRE"):
            mine.setdefault(t["album_id"], set()).add(k)
    have = sorted((a for a in mine if len(mine[a]) >= ENOUGH), key=lambda a: -len(mine[a]))
    known = st.past.get("albums", {})
    gate = asyncio.Semaphore(3)

    async def ask(aid: str) -> None:
        async with gate:
            try:
                a = await st.youtube.album(aid)
            except Exception:
                return  # it's tried again next time
        known[aid] = {"name": a["name"], "artists": a["artists"], "cover": a["cover"], "keys": [song_key(t) for t in a["tracks"]]}

    def done(aid: str) -> bool:
        keys = known[aid]["keys"]
        return len(keys) <= ENOUGH or all(k in heard for k in keys)

    for _ in range(3):  # the ones you finished make room for the next ones
        picks = [a for a in have if a not in known or not done(a)][:MOST]
        if not (missing := [a for a in picks if a not in known]):
            break
        await asyncio.gather(*(ask(a) for a in missing))
        st.past.put("albums", {a: known[a] for a in have if a in known})
    out = []
    for aid in picks:
        if (a := known.get(aid)) and not done(aid):
            n = sum(k in heard for k in a["keys"])
            out.append({"type": "album", "id": aid, "title": a["name"], "cover": a["cover"],
                        "subtitle": f"{', '.join(a['artists'])}. {n} of {len(a['keys'])} heard"})
    return {"albums": out}


# ---- your albums as records ----
def _album_key(t: dict) -> str | None:
    if t.get("album_id"):
        return str(t["album_id"])
    if not t.get("album") or not t.get("artists"):
        return None
    return f"{t['artists'][0]}|{t['album']}".lower()


@router.get("/shelf")
def shelf(request: Request):
    """Every album you have songs from: what you liked, put in a playlist, or have as files."""
    st = _st(request)
    out: dict[str, dict] = {}
    songs = [(t, at) for t, at in _owned(st).values()] + [(t.model_dump(), 0) for t in st.db.local_tracks(limit=20000)]
    seen: set[str] = set()
    for t, at in songs:
        k = _album_key(t)
        if not k or t["id"] in seen:
            continue
        seen.add(t["id"])
        a = out.setdefault(k, {"key": k, "id": t.get("album_id"), "title": t.get("album") or "", "artists": t["artists"][:2], "cover": t.get("cover"), "count": 0, "added": 0})
        a["count"] += 1
        a["added"] = max(a["added"], at)
        a["cover"] = a["cover"] or t.get("cover")
        a["title"] = a["title"] or t.get("album") or ""
    return {"albums": sorted((a for a in out.values() if a["title"]), key=lambda a: -a["added"])}


@router.get("/shelf/songs")
def shelf_songs(key: str, request: Request):
    """The songs you have from one of them."""
    st = _st(request)
    found = {t["id"]: t for t in [t for t, _ in _owned(st).values()] + [t.model_dump() for t in st.db.local_tracks(limit=20000)] if _album_key(t) == key}
    if not found:
        raise HTTPException(404, "You don't have songs from that album")
    return {"tracks": _decorate(request, list(found.values()))}


# ---- why this song? ----
@router.post("/why")
def why(track: Track, request: Request):
    st = _st(request)
    lead = (track.artists or [""])[0]
    owned = [t for t, _ in _owned(st).values()]
    near = [t for t in owned if lead and lead.casefold() in (a.casefold() for a in t.get("artists") or []) and t["id"] != track.id]
    plays = st.past.plays()
    key = song_key(track)
    return {"seed": st.mixes.why.get(track.id), "artist": lead,
            "songs": _decorate(request, near[:5]), "songs_count": len(near),
            "artist_plays": sum(p.artist.casefold() == lead.casefold() for p in plays) if lead else 0,
            "plays": sum(p.key == key for p in plays), "have": any(t["id"] == track.id for t in owned),
            "artist_followed": any(a["artist_id"] == track.artist_id for a in st.db.followed_artists())}


# ---- labels ----
class LabelIn(BaseModel):
    id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    name: str = Field(min_length=1, max_length=200)


class AlbumIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    artist: str = Field(default="", max_length=300)


async def _mb(call):
    try:
        return await call
    except MusicBrainzError as e:
        raise HTTPException(502, str(e))


@router.get("/labels")
async def labels(request: Request, check: bool = False):
    lab = _st(request).labels
    await _st(request).releases.check_labels(force=check)
    return {"labels": [{"id": x["id"], "name": x["name"], "count": len(x["releases"])} for x in lab.all()], "releases": lab.newest()}


@router.get("/labels/search")
async def label_search(q: str, request: Request):
    return {"labels": await _mb(_st(request).labels.search(q[:200]))}


@router.post("/labels/of")
async def label_of(body: AlbumIn, request: Request):
    lab = _st(request).labels
    have = {x["id"] for x in lab.all()}
    return {"labels": [{**x, "following": x["id"] in have} for x in await _mb(lab.of_album(body.title, body.artist))]}


@router.put("/labels")
async def label_follow(body: LabelIn, request: Request):
    st = _st(request)
    x = await st.labels.follow(body.id, body.name)
    await st.releases.check_labels()  # notes what it had out already, so only what comes next is news
    return {"following": True, "count": len(x["releases"])}


@router.delete("/labels/{lid}")
def label_unfollow(lid: str, request: Request):
    st = _st(request)
    st.labels.unfollow(lid)
    st.db.unfollow_artist(f"label:{lid}")  # its releases leave What's new
    return {"following": False}


@router.post("/albums/find")
@_source_errors
async def album_find(body: AlbumIn, request: Request):
    """The album page for a release MusicBrainz knows by name."""
    if aid := await _st(request).youtube.find_album(body.title, body.artist):
        return {"id": aid}
    raise HTTPException(404, f"{body.title} isn't on YouTube Music yet")
