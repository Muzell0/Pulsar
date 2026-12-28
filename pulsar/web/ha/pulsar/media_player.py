"""The player itself: what's on, the buttons, your playlists, and playing anything by name."""
from __future__ import annotations

import asyncio
import logging

from homeassistant.components.media_player import (
    BrowseMedia,
    MediaClass,
    MediaPlayerDeviceClass,
    MediaPlayerEnqueue,
    MediaPlayerEntity,
    MediaPlayerEntityFeature as Can,
    MediaPlayerState,
    MediaType,
    RepeatMode,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .link import Link

log = logging.getLogger(__name__)
REPEATS = {"off": RepeatMode.OFF, "all": RepeatMode.ALL, "one": RepeatMode.ONE}


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    link = Link(async_get_clientsession(hass), entry.data["base"], entry.data["token"])
    async_add_entities([PulsarPlayer(link, entry.entry_id)])


class PulsarPlayer(MediaPlayerEntity):
    _attr_name = "Pulsar"
    _attr_icon = "mdi:music-circle"
    _attr_should_poll = False
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_media_content_type = MediaType.MUSIC
    _attr_supported_features = (
        Can.PLAY | Can.PAUSE | Can.STOP | Can.NEXT_TRACK | Can.PREVIOUS_TRACK | Can.SEEK | Can.VOLUME_SET | Can.VOLUME_STEP | Can.VOLUME_MUTE
        | Can.SHUFFLE_SET | Can.REPEAT_SET | Can.SELECT_SOURCE | Can.PLAY_MEDIA | Can.BROWSE_MEDIA | Can.MEDIA_ENQUEUE | Can.CLEAR_PLAYLIST
    )

    def __init__(self, link: Link, uid: str) -> None:
        self.link = link
        self._attr_unique_id = uid
        self._attr_available = False
        self._lists: list[dict] = []
        self._before = 0.5  # the volume to go back to after a mute

    async def async_added_to_hass(self) -> None:
        task = self.hass.async_create_background_task(self._listen(), "pulsar listens")
        self.async_on_remove(task.cancel)

    async def _listen(self) -> None:
        wait = 5
        while True:
            try:
                async for msg in self.link.listen():
                    wait = 5
                    if msg.get("type") == "hello":
                        await self._read_lists()
                    if msg.get("type") in ("hello", "state"):
                        self.show(msg["state"])
                    elif msg.get("type") == "position":
                        self._at(msg["position"])
                        self._attr_state = MediaPlayerState.PLAYING if msg["playing"] else MediaPlayerState.PAUSED
                    else:
                        continue
                    self.async_write_ha_state()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # the PC is off, or Pulsar is closed
                log.debug("Pulsar isn't answering: %s", type(e).__name__)
            if self._attr_available:
                self._attr_available = False
                self.async_write_ha_state()
            await asyncio.sleep(wait)
            wait = min(60, wait * 2)

    def _at(self, position: float) -> None:
        self._attr_media_position = int(position)
        self._attr_media_position_updated_at = dt_util.utcnow()

    def show(self, s: dict) -> None:
        t = s.get("current") or {}
        self._attr_available = True
        self._attr_state = MediaPlayerState.IDLE if not t else MediaPlayerState.PLAYING if s["playing"] else MediaPlayerState.PAUSED
        self._attr_media_title, self._attr_media_artist, self._attr_media_album_name = t.get("title"), ", ".join(t.get("artists") or []) or None, t.get("album")
        self._attr_media_content_id, self._attr_media_duration = t.get("id"), int(t.get("duration") or 0) or None
        self._attr_media_image_url = self.link.picture(t.get("cover"))
        self._at(s.get("position") or 0)
        self._attr_volume_level = s["volume"]
        self._attr_is_volume_muted = s["volume"] == 0
        if s["volume"]:
            self._before = s["volume"]
        self._attr_shuffle, self._attr_repeat = bool(s["shuffle"]), REPEATS.get(s["repeat"], RepeatMode.OFF)
        self._attr_source = (s.get("source") or {}).get("title")

    async def _read_lists(self) -> None:
        try:
            self._lists = (await self.link.ask("GET", "/api/ha/lists"))["lists"]
            self._attr_source_list = list(dict.fromkeys(x["name"] for x in self._lists if x["count"]))
        except Exception as e:
            log.debug("Pulsar's playlists: %s", type(e).__name__)

    async def _do(self, path: str, body: dict | None = None) -> None:
        try:
            await self.link.ask("POST", path, body)
        except Exception as e:
            raise HomeAssistantError(str(e) or "Pulsar didn't answer") from e

    # ---- the buttons ----
    async def async_media_play(self) -> None:
        await self._do("/api/player/resume")

    async def async_media_pause(self) -> None:
        await self._do("/api/player/pause")

    async def async_media_stop(self) -> None:
        await self._do("/api/player/pause")

    async def async_media_next_track(self) -> None:
        await self._do("/api/player/next")

    async def async_media_previous_track(self) -> None:
        await self._do("/api/player/previous")

    async def async_media_seek(self, position: float) -> None:
        await self._do("/api/player/seek", {"value": position})

    async def async_set_volume_level(self, volume: float) -> None:
        await self._do("/api/player/volume", {"value": volume})

    async def async_mute_volume(self, mute: bool) -> None:
        await self.async_set_volume_level(0 if mute else self._before)

    async def async_set_shuffle(self, shuffle: bool) -> None:
        await self._do("/api/player/shuffle", {"on": shuffle})

    async def async_set_repeat(self, repeat: RepeatMode) -> None:
        await self._do("/api/player/repeat", {"mode": str(getattr(repeat, "value", repeat))})

    async def async_clear_playlist(self) -> None:
        await self._do("/api/player/clear")

    async def async_select_source(self, source: str) -> None:
        got = next((x for x in self._lists if x["name"] == source), None)
        await self._do("/api/ha/play", {"what": got["id"] if got else source})

    async def async_play_media(self, media_type, media_id: str, enqueue: MediaPlayerEnqueue | None = None, announce: bool | None = None, **kwargs) -> None:
        """A playlist from the list, or words: "Gym", or "Night Drive by Mara Vale"."""
        when = {"next": "next", "add": "add"}.get(getattr(enqueue, "value", enqueue), "play")
        await self._do("/api/ha/play", {"what": media_id, "when": when})

    async def async_browse_media(self, media_content_type=None, media_content_id=None) -> BrowseMedia:
        await self._read_lists()
        return BrowseMedia(media_class=MediaClass.DIRECTORY, media_content_id="", media_content_type="library", title="Pulsar", can_play=False, can_expand=True,
                           children_media_class=MediaClass.PLAYLIST, children=[
                               BrowseMedia(media_class=MediaClass.PLAYLIST, media_content_id=x["id"], media_content_type=MediaType.PLAYLIST, title=x["name"],
                                           can_play=True, can_expand=False, thumbnail=self.link.picture(x["cover"])) for x in self._lists if x["count"]])
