"""The one shape every part of Pulsar agrees on: a Track."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

Source = Literal["youtube", "soundcloud", "local", "podcast", "plugin"]

PREFIXES = {"yt:": "youtube", "sc:": "soundcloud", "local:": "local", "pod:": "podcast", "plug:": "plugin"}


class Track(BaseModel):
    # "yt:<videoId>", "sc:<soundcloud id>", "local:<hash>", "pod:<hash>" (an episode) or "plug:<plugin>:<id>". Stable, so it can be
    # liked, queued, put in playlists and downloaded.
    id: str
    source: Source
    title: str
    artists: list[str] = []
    album: str | None = None
    duration: float | None = None  # seconds
    cover: str | None = None  # absolute URL, or /api/cover/<id> for local files
    # Links for artist/album pages (YouTube Music ids). Optional everywhere.
    artist_id: str | None = None
    album_id: str | None = None
    # Marked explicit on YouTube Music. None: nobody says (videos, SoundCloud, songs saved before 0.17).
    explicit: bool | None = None
    # A podcast episode or a piece of an audiobook: it remembers where you stopped, and stays out of your music stats.
    spoken: bool | None = None
    # Original web page (SoundCloud permalink, YouTube watch page).
    url: str | None = None

    @property
    def artist_line(self) -> str:
        return ", ".join(self.artists) if self.artists else "Unknown artist"


def source_of(track_id: str) -> Source:
    for prefix, source in PREFIXES.items():
        if track_id.startswith(prefix):
            return source  # type: ignore[return-value]
    raise ValueError(f"Unknown track id: {track_id!r}")
