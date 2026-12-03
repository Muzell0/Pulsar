"""The one shape every part of Pulsar agrees on: a Track."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

Source = Literal["youtube", "local"]


class Track(BaseModel):
    # "yt:<videoId>" or "local:<hash>". Stable, so it can be liked, queued and cached.
    id: str
    source: Source
    title: str
    artists: list[str] = []
    album: str | None = None
    duration: float | None = None  # seconds
    cover: str | None = None  # absolute URL for YouTube, /api/cover/<id> for local

    @property
    def artist_line(self) -> str:
        return ", ".join(self.artists) if self.artists else "Unknown artist"


def source_of(track_id: str) -> Source:
    if track_id.startswith("yt:"):
        return "youtube"
    if track_id.startswith("local:"):
        return "local"
    raise ValueError(f"Unknown track id: {track_id!r}")
