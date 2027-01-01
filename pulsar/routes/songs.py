"""One song's own page of things: where it starts and ends, stars, a note, tags, and what it's made of."""
from __future__ import annotations

import asyncio
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..models import Track
from ..plugins import PluginError
from ..songs import clean_tag, file_format, format_words, quality
from .library import _decorate

router = APIRouter(prefix="/api")


def _st(request: Request):
    return request.app.state


class TagsIn(BaseModel):
    tracks: list[Track] = Field(min_length=1, max_length=10000)
    add: list[str] = Field(default=[], max_length=50)
    remove: list[str] = Field(default=[], max_length=50)


class TagEdit(BaseModel):
    name: str | None = Field(default=None, max_length=200)  # null: off every song


@router.get("/marks")
def marks(request: Request):
    """Your tags, and how many songs have stars or a note."""
    songs = _st(request).songs
    return {"tags": songs.tags(), "rated": len(songs.rated()), "notes": len(songs.notes())}


@router.get("/marks/{kind}")
def marked(kind: str, request: Request, tag: str = ""):
    songs = _st(request).songs
    if kind not in ("tag", "rated", "notes"):
        raise HTTPException(404)
    return {"tracks": _decorate(request, songs.tagged(clean_tag(tag)) if kind == "tag" else songs.rated() if kind == "rated" else songs.notes())}


@router.post("/tags")
def tag_songs(body: TagsIn, request: Request):
    songs = _st(request).songs
    songs.tag(body.tracks, [t for t in map(clean_tag, body.add) if t], [clean_tag(t) for t in body.remove])
    return {"tags": songs.tags()}


@router.patch("/tags/{tag}")
def edit_tag(tag: str, body: TagEdit, request: Request):
    new = clean_tag(body.name) if body.name is not None else None
    if new == "":
        raise HTTPException(400, "A tag needs a name")
    _st(request).songs.rename_tag(clean_tag(tag), new)
    return {"tag": new}


@router.get("/songs/{track_id}")
def song(track_id: str, request: Request):
    return _st(request).songs.get(track_id)


class SongBody(BaseModel):
    track: Track
    start: float | None = Field(default=None, ge=0, le=86400)
    end: float | None = Field(default=None, ge=0, le=86400)
    stars: float | None = Field(default=None, ge=0, le=5, multiple_of=0.5)
    note: str | None = Field(default=None, max_length=4000)


@router.put("/songs")
async def set_song(body: SongBody, request: Request):
    """Only what you send changes. null takes it away."""
    st = _st(request)
    changes = {k: getattr(body, k) for k in body.model_fields_set - {"track"}}
    if body.start is not None and body.end is not None and body.end - body.start < 1:
        raise HTTPException(400, "The end has to come after the start")
    if "note" in changes:
        changes["note"] = (changes["note"] or "").strip()
    out = st.songs.set(body.track, changes)
    if {"start", "end"} & changes.keys() and body.track.id in st.player.near():
        st.player.trims_changed()
    return out


@router.get("/format/{track_id}")
async def what_format(track_id: str, request: Request):
    """The sound of a song as it plays now: where it comes from, and its format."""
    st = _st(request)
    where, f = "YouTube", {}
    if st.player.current and st.player.current.id == track_id and st.player.external():
        return {"where": st.player.external_label or "the Spotify app", "words": "Set in the Spotify app's own sound quality"}
    path = st.db.local_path(track_id) if track_id.startswith("local:") else st.downloads.path_for(track_id)
    if path:
        f, where = file_format(path), "Your own file" if track_id.startswith("local:") else "A copy on this PC"
    elif track_id.startswith("yt:"):
        try:
            f = (await st.youtube.resolve(track_id)).format
        except Exception as e:
            raise HTTPException(502, f"Couldn't look at that song: {e}")
    elif track_id.startswith("sc:"):
        where = "SoundCloud"
    elif track_id.startswith("pod:") and (url := st.podcasts.audio(track_id)):
        where, f = f"The podcast's own site ({st.podcasts.episode(track_id)['show']})", {"codec": PurePosixPath(urlsplit(url).path).suffix[1:6]}
    elif track_id.startswith("plug:"):
        try:
            got = await st.plugins.where(track_id)
        except PluginError as e:
            raise HTTPException(502, str(e))
        where, f = "A plugin", {} if isinstance(got, str) else await asyncio.to_thread(file_format, str(got))
    else:
        raise HTTPException(404, "Unknown song")
    level = st.db.get_loudness(track_id)
    return {"where": where, "words": format_words(f) or "The format isn't known until it's played once",
            "quality": quality(f), "lufs": level["lufs"] if level else None}
