"""One song's own page of things: where it starts and ends, stars, a note, tags, and what it's made of."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..models import Track
from ..songs import file_format, format_words

router = APIRouter(prefix="/api")


def _st(request: Request):
    return request.app.state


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
    else:
        raise HTTPException(404, "Unknown song")
    level = st.db.get_loudness(track_id)
    return {"where": where, "words": format_words(f) or "The format isn't known until it's played once",
            "lufs": level["lufs"] if level else None}
