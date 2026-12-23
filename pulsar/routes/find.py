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
    left = [(t, last.get(k)) for k, (t, got) in _owned(st).items()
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
    picks = sorted((a for a in mine if len(mine[a]) >= ENOUGH), key=lambda a: -len(mine[a]))[:MOST]
    known = st.past.get("albums", {})
    gate = asyncio.Semaphore(3)

    async def ask(aid: str) -> None:
        async with gate:
            try:
                a = await st.youtube.album(aid)
            except Exception:
                return  # it's tried again next time
        known[aid] = {"name": a["name"], "artists": a["artists"], "cover": a["cover"], "keys": [song_key(t) for t in a["tracks"]]}

    if missing := [a for a in picks if a not in known]:
        await asyncio.gather(*(ask(a) for a in missing))
        st.past.put("albums", {a: known[a] for a in picks if a in known})
    out = []
    for aid in picks:
        a = known.get(aid)
        if not a:
            continue
        total, n = len(a["keys"]), sum(k in heard for k in a["keys"])
        if total > ENOUGH and n < total:
            out.append({"type": "album", "id": aid, "title": a["name"], "cover": a["cover"],
                        "subtitle": f"{', '.join(a['artists'])}. {n} of {total} heard"})
    return {"albums": out}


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
    await lab.check(force=check)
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
    x = await _st(request).labels.follow(body.id, body.name)
    return {"following": True, "count": len(x["releases"])}


@router.delete("/labels/{lid}")
def label_unfollow(lid: str, request: Request):
    _st(request).labels.unfollow(lid)
    return {"following": False}


@router.post("/albums/find")
@_source_errors
async def album_find(body: AlbumIn, request: Request):
    """The album page for a release MusicBrainz knows by name."""
    if aid := await _st(request).youtube.find_album(body.title, body.artist):
        return {"id": aid}
    raise HTTPException(404, f"{body.title} isn't on YouTube Music yet")
