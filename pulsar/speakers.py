"""Play on a TV or speaker in the house: Chromecast and Google speakers, Sonos, and anything that speaks UPnP.

Pulsar joins them to the player as one more device, so every remote works the same. The speaker fetches the
song from this computer at an address made up for that one song; it never gets your access token. Songs follow
each other with a short gap: crossfade, the equalizer and speed only work on Pulsar's own devices.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import ssl
import struct
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlsplit
from xml.sax.saxutils import escape

import httpx

from . import nearby, pc
from .cache import DownloadError
from .cache import mime_for as cache_mime
from .models import Track
from .sources import local
from .sources.tools import ffmpeg_path

log = logging.getLogger("pulsar.speakers")

RENDERER = "urn:schemas-upnp-org:device:MediaRenderer:1"
SONOS = "urn:schemas-upnp-org:device:ZonePlayer:1"
AV, SOUND, ZONES = ("urn:schemas-upnp-org:service:AVTransport:1", "urn:schemas-upnp-org:service:RenderingControl:1", "urn:schemas-upnp-org:service:ZoneGroupTopology:1")
PLAIN = {".mp3", ".m4a", ".m4b", ".aac", ".flac", ".wav", ".ogg"}   # what every speaker reads
SETTLE = 6.0      # seconds a speaker gets to do as told before its own state counts
JUMP = 3.0        # the player and the speaker this far apart: you moved the song


class SpeakerError(Exception):
    pass


@dataclass
class Speaker:
    id: str
    name: str
    kind: str                       # cast | sonos | upnp
    host: str
    port: int
    model: str = ""
    urls: dict = field(default_factory=dict)

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "kind": self.kind, "model": self.model}


@dataclass
class State:
    playing: bool | None = None     # None: getting ready
    at: float = 0.0
    volume: float | None = None
    ended: bool = False


# ---------- Google Cast ----------
def _varint(n: int) -> bytes:
    out = b""
    while n > 127:
        out, n = out + bytes([n & 127 | 128]), n >> 7
    return out + bytes([n])


def pack(source: str, to: str, space: str, text: str) -> bytes:
    """One Cast message (a small protobuf) with its length in front."""
    body = b"\x08\x00"
    for tag, v in ((0x12, source), (0x1A, to), (0x22, space)):
        body += bytes([tag]) + _varint(len(v.encode())) + v.encode()
    raw = text.encode()
    body += b"\x28\x00\x32" + _varint(len(raw)) + raw
    return struct.pack(">I", len(body)) + body


def unpack(body: bytes) -> dict:
    out, i = {}, 0

    def num():
        nonlocal i
        n = shift = 0
        while True:
            b = body[i]
            i += 1
            n |= (b & 127) << shift
            shift += 7
            if b < 128:
                return n
    while i < len(body):
        key = num()
        if key & 7 == 0:
            out[key >> 3] = num()
        elif key & 7 == 2:
            size = num()
            out[key >> 3] = body[i:i + size]
            i += size
        else:
            raise ValueError("not a Cast message")
    return {"from": out.get(2, b"").decode(), "to": out.get(3, b"").decode(), "space": out.get(4, b"").decode(), "text": out.get(6, b"").decode()}


class Cast:
    APP = "CC1AD845"  # Google's own plain media player, on every Chromecast
    CONN, BEAT, MAIN, MEDIA = (f"urn:x-cast:com.google.cast.{x}" for x in ("tp.connection", "tp.heartbeat", "receiver", "media"))

    def __init__(self, speaker: Speaker, http=None, secure: bool = True):
        self.s, self.secure = speaker, secure
        self._n = 0
        self._wait: dict[int, asyncio.Future] = {}
        self._app: dict | None = None
        self._media: dict = {}
        self._media_at = 0.0
        self._volume: float | None = None
        self._tasks: list[asyncio.Task] = []
        self._gone = False

    async def open(self) -> None:
        ctx = None
        if self.secure:  # they sign their own certificates, so there's nothing to check them against
            ctx = ssl.create_default_context()
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        self._r, self._w = await asyncio.wait_for(asyncio.open_connection(self.s.host, self.s.port, ssl=ctx), 8)
        self._tasks = [asyncio.create_task(self._read()), asyncio.create_task(self._beat())]
        self._send("receiver-0", self.CONN, {"type": "CONNECT"})
        got = await self._ask("receiver-0", self.MAIN, {"type": "LAUNCH", "appId": self.APP}, 20)
        for _ in range(20):
            if self._app:
                break
            if got.get("type") == "LAUNCH_ERROR":
                raise SpeakerError(f"{self.s.name} didn't start its player")
            await asyncio.sleep(0.5)
            got = await self._ask("receiver-0", self.MAIN, {"type": "GET_STATUS"})
        if not self._app:
            raise SpeakerError(f"{self.s.name} didn't start its player")
        self._send(self._app["transportId"], self.CONN, {"type": "CONNECT"})

    def _send(self, to: str, space: str, d: dict) -> None:
        self._w.write(pack("pulsar", to, space, json.dumps(d)))

    async def _ask(self, to: str, space: str, d: dict, seconds: float = 10) -> dict:
        if self._gone:
            raise SpeakerError(f"{self.s.name} hung up")
        self._n += 1
        f = self._wait[self._n] = asyncio.get_running_loop().create_future()
        n = self._n
        try:
            self._send(to, space, {**d, "requestId": n})
            return await asyncio.wait_for(f, seconds)
        except asyncio.TimeoutError:
            raise SpeakerError(f"{self.s.name} isn't answering")
        finally:
            self._wait.pop(n, None)

    async def _beat(self) -> None:
        while True:
            self._send("receiver-0", self.BEAT, {"type": "PING"})
            await asyncio.sleep(5)

    async def _read(self) -> None:
        try:
            while True:
                size = struct.unpack(">I", await self._r.readexactly(4))[0]
                if size > 1_000_000:
                    break
                m = unpack(await self._r.readexactly(size))
                try:
                    d = json.loads(m["text"])
                except ValueError:
                    continue
                self._heard(m, d if isinstance(d, dict) else {})
        except (OSError, ValueError, IndexError, asyncio.IncompleteReadError):
            pass
        finally:
            self._gone = True
            for f in self._wait.values():
                if not f.done():
                    f.set_exception(SpeakerError(f"{self.s.name} hung up"))

    def _heard(self, m: dict, d: dict) -> None:
        kind = d.get("type")
        if kind == "PING":
            return self._send(m["from"], self.BEAT, {"type": "PONG"})
        if kind == "RECEIVER_STATUS":
            st = d.get("status") or {}
            self._volume = (st.get("volume") or {}).get("level", self._volume)
            was = self._app
            self._app = next((a for a in st.get("applications") or [] if a.get("appId") == self.APP), None)
            if was and not self._app:
                self._gone = True  # someone else is using the TV now
        if kind == "CLOSE" and self._app and m["from"] == self._app["transportId"]:
            self._gone = True
        if kind == "MEDIA_STATUS" and d.get("status"):
            self._media, self._media_at = {**self._media, **d["status"][0]}, time.monotonic()
            if d["status"][0].get("playerState") != "IDLE":
                self._media.pop("idleReason", None)
        f = self._wait.get(d.get("requestId") or 0)
        if f and not f.done():
            f.set_result(d)

    async def load(self, url: str, mime: str, t: Track, cover: str | None, at: float, play: bool) -> None:
        self._media = {}
        meta = {"metadataType": 3, "title": t.title, "artist": t.artist_line, **({"albumName": t.album} if t.album else {}), **({"images": [{"url": cover}]} if cover else {})}
        got = await self._ask(self._app["transportId"], self.MEDIA, {"type": "LOAD", "sessionId": self._app["sessionId"], "autoplay": play, "currentTime": at,
                              "media": {"contentId": url, "contentType": mime, "streamType": "BUFFERED", "metadata": meta, **({"duration": t.duration} if t.duration else {})}}, 30)
        if got.get("type") != "MEDIA_STATUS":
            raise SpeakerError(f"{self.s.name} can't play {t.title}")

    async def _do(self, kind: str, **more) -> None:
        if self._media.get("mediaSessionId") is not None:
            await self._ask(self._app["transportId"], self.MEDIA, {"type": kind, "mediaSessionId": self._media["mediaSessionId"], **more})

    async def play(self): await self._do("PLAY")
    async def pause(self): await self._do("PAUSE")
    async def seek(self, at: float): await self._do("SEEK", currentTime=at)
    async def stop(self): await self._do("STOP")

    async def volume(self, v: float) -> None:
        self._volume = v
        await self._ask("receiver-0", self.MAIN, {"type": "SET_VOLUME", "volume": {"level": round(v, 3)}})

    async def status(self) -> State:
        if self._gone:
            raise SpeakerError(f"{self.s.name} is doing something else now")
        if self._media.get("mediaSessionId") is not None and self._media.get("playerState") != "IDLE":
            await self._ask(self._app["transportId"], self.MEDIA, {"type": "GET_STATUS"})
        m = self._media
        now = m.get("playerState")
        if now == "IDLE" and m.get("idleReason") == "ERROR":
            raise SpeakerError(f"{self.s.name} couldn't play this song")
        return State({"PLAYING": True, "PAUSED": False}.get(now), float(m.get("currentTime") or 0), self._volume, now == "IDLE" and m.get("idleReason") == "FINISHED")

    async def close(self) -> None:
        for t in self._tasks:
            t.cancel()
        self._gone = True
        if hasattr(self, "_w"):
            self._w.close()


# ---------- Sonos and UPnP ----------
def clock(s: float) -> str:
    return f"{int(s) // 3600}:{int(s) // 60 % 60:02}:{int(s) % 60:02}"


def unclock(text: str | None) -> float:
    m = re.fullmatch(r"(\d+):(\d\d):(\d\d)(?:\.\d+)?", text or "")
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) if m else 0.0


def described(xml: str, url: str) -> Speaker | None:
    """A speaker from its own description page."""
    if len(xml) > 500_000:
        return None
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    for el in root.iter():
        el.tag = el.tag.rsplit("}", 1)[-1]
    base, urls = urlsplit(url), {}
    for s in root.iter("service"):
        kind, control = s.findtext("serviceType") or "", s.findtext("controlURL") or ""
        full = urljoin(url, control)
        if urlsplit(full).hostname == base.hostname:  # its controls are on the device itself
            urls.setdefault(kind.rsplit(":", 1)[0], full)
    get = lambda k: next((e.text.strip() for e in root.iter(k) if e.text), "")
    if AV.rsplit(":", 1)[0] not in urls:
        return None
    sonos = "sonos" in get("manufacturer").lower()
    name = get("roomName") if sonos else get("friendlyName")
    return Speaker(f"upnp:{get('UDN').removeprefix('uuid:') or base.netloc}", (name or "Speaker")[:60], "sonos" if sonos else "upnp", base.hostname or "", base.port or 80, get("modelName")[:60], urls)


class Upnp:
    def __init__(self, speaker: Speaker, http):
        self.s, self.http = speaker, http
        self._started = False
        self._high = 0.0
        self._length = 0.0

    async def _ask(self, service: str, action: str, quiet: bool = False, **args) -> dict:
        url = self.s.urls.get(service.rsplit(":", 1)[0])
        if not url:
            return {}
        body = "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in args.items())
        xml = (f'<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
               f'<s:Body><u:{action} xmlns:u="{service}">{body}</u:{action}></s:Body></s:Envelope>')
        try:
            r = await self.http.post(url, content=xml.encode(), headers={"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{service}#{action}"'}, timeout=8)
        except httpx.HTTPError:
            raise SpeakerError(f"{self.s.name} isn't answering")
        if r.status_code != 200:
            if quiet:
                return {}
            code = re.search(r"<errorCode>(\d+)", r.text)
            raise SpeakerError(f"{self.s.name} refused ({code[1] if code else r.status_code})")
        try:
            return {e.tag.rsplit("}", 1)[-1]: e.text or "" for e in ET.fromstring(r.text).iter() if len(e) == 0}
        except ET.ParseError:
            return {}

    async def open(self) -> None:
        await self._ask(AV, "GetTransportInfo", InstanceID=0)

    async def load(self, url: str, mime: str, t: Track, cover: str | None, at: float, play: bool) -> None:
        didl = ('<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/"><item id="1" parentID="0" restricted="1">'
                f"<dc:title>{escape(t.title)}</dc:title><dc:creator>{escape(t.artist_line)}</dc:creator><upnp:artist>{escape(t.artist_line)}</upnp:artist>"
                + (f"<upnp:album>{escape(t.album)}</upnp:album>" if t.album else "") + (f"<upnp:albumArtURI>{escape(cover)}</upnp:albumArtURI>" if cover else "")
                + f'<upnp:class>object.item.audioItem.musicTrack</upnp:class><res protocolInfo="http-get:*:{mime}:*">{escape(url)}</res></item></DIDL-Lite>')
        self._started, self._high, self._length = False, at, t.duration or 0
        await self._ask(AV, "Stop", quiet=True, InstanceID=0)
        await self._ask(AV, "SetAVTransportURI", InstanceID=0, CurrentURI=url, CurrentURIMetaData=didl)
        if play:
            await self.play()
        if at > 2:
            for _ in range(6):  # most only move once they're playing
                await asyncio.sleep(0.5)
                if await self._ask(AV, "Seek", quiet=True, InstanceID=0, Unit="REL_TIME", Target=clock(at)):
                    break

    async def play(self): await self._ask(AV, "Play", InstanceID=0, Speed=1)
    async def pause(self): await self._ask(AV, "Pause", quiet=True, InstanceID=0)

    async def seek(self, at: float) -> None:
        self._high = at
        await self._ask(AV, "Seek", quiet=True, InstanceID=0, Unit="REL_TIME", Target=clock(at))

    async def stop(self): await self._ask(AV, "Stop", quiet=True, InstanceID=0)

    async def volume(self, v: float) -> None:
        await self._ask(SOUND, "SetVolume", quiet=True, InstanceID=0, Channel="Master", DesiredVolume=round(v * 100))

    async def status(self) -> State:
        state = (await self._ask(AV, "GetTransportInfo", InstanceID=0)).get("CurrentTransportState", "")
        at = unclock((await self._ask(AV, "GetPositionInfo", quiet=True, InstanceID=0)).get("RelTime"))
        vol = (await self._ask(SOUND, "GetVolume", quiet=True, InstanceID=0, Channel="Master")).get("CurrentVolume")
        playing = {"PLAYING": True, "PAUSED_PLAYBACK": False}.get(state)
        if playing:
            self._started, self._high = True, max(at, 0)
        stopped = self._started and state in ("STOPPED", "NO_MEDIA_PRESENT")
        ended = stopped and (not self._length or self._high >= self._length - 8)
        if stopped and not ended:
            playing = False
        return State(playing, at if not stopped else self._high, int(vol) / 100 if (vol or "").isdigit() else None, ended)

    async def close(self) -> None:
        pass


def zones(xml: str) -> dict[str, str]:
    """Sonos rooms that lead a group: {uuid: "Kitchen + 2"}. Only those can be told what to play."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return {}
    out = {}
    for g in root.iter("ZoneGroup"):
        seen = [m for m in g.iter("ZoneGroupMember") if m.get("Invisible") != "1"]
        lead = next((m for m in seen if m.get("UUID") == g.get("Coordinator")), None)
        if lead is not None:
            out[lead.get("UUID", "")] = (lead.get("ZoneName") or "Sonos") + (f" + {len(seen) - 1}" if len(seen) > 1 else "")
    return out


# ---------- keeping them all ----------
class Speakers:
    def __init__(self, app_state, make: Callable | None = None):
        self.app = app_state
        self.make = make or (lambda s: Cast(s) if s.kind == "cast" else Upnp(s, self.app.http))
        self.found: dict[str, Speaker] = {}
        self.looked = 0.0
        self._songs: OrderedDict[str, dict] = OrderedDict()
        self._task: asyncio.Task | None = None
        self._looking: asyncio.Task | None = None
        self.on: str | None = None
        self.tick = 1.0
        self._tmp: tempfile.TemporaryDirectory | None = None

    # ---- finding them ----
    def status(self) -> dict:
        return {"speakers": [s.public() for s in sorted(self.found.values(), key=lambda s: s.name.lower())], "on": self.on, "shared": self.app.settings.shared, "looked": self.looked > 0}

    async def look(self) -> dict:
        if not self._looking or self._looking.done():
            self._looking = asyncio.create_task(self._look())
        await asyncio.shield(self._looking)
        return self.status()

    async def _look(self) -> None:
        cast, places = await asyncio.gather(asyncio.to_thread(nearby.mdns, ["_googlecast._tcp.local"]), asyncio.to_thread(nearby.ssdp, [RENDERER, SONOS]))
        found = {}
        for c in cast:
            s = Speaker(f"cast:{c['txt'].get('id') or c['ip']}", (c["txt"].get("fn") or "Chromecast")[:60], "cast", c["ip"], c["port"], (c["txt"].get("md") or "")[:60])
            found[s.id] = s
        for s in await asyncio.gather(*(self._describe(u) for u in places)):
            if s:
                found[s.id] = s
        found = await self._groups(found)
        for ip in pc.load(self.app.settings.data_dir).get("speakers") or []:
            if not any(s.host == ip for s in found.values()):
                try:
                    s = await self._at(ip)
                    found[s.id] = s
                except SpeakerError:
                    pass
        if self.on and self.on in self.found:
            found.setdefault(self.on, self.found[self.on])
        self.found, self.looked = found, time.time()

    async def _describe(self, url: str) -> Speaker | None:
        try:
            r = await self.app.http.get(url, timeout=4, follow_redirects=False)
            return described(r.text, url) if r.status_code == 200 else None
        except (httpx.HTTPError, UnicodeError):
            return None

    async def _groups(self, found: dict[str, Speaker]) -> dict[str, Speaker]:
        first = next((s for s in found.values() if s.kind == "sonos"), None)
        if not first:
            return found
        try:
            lead = zones((await Upnp(first, self.app.http)._ask(ZONES, "GetZoneGroupState")).get("ZoneGroupState", ""))
        except SpeakerError:
            return found
        if not lead:
            return found
        out = {}
        for s in found.values():
            if s.kind == "sonos":
                uuid = s.id.removeprefix("upnp:").removesuffix("_MR")
                if uuid not in lead:
                    continue
                s.name = lead[uuid]
            out[s.id] = s
        return out

    async def _at(self, ip: str) -> Speaker:
        """A speaker at an address you typed, for networks where they can't be found by asking around."""
        if not nearby.at_home(ip):
            raise SpeakerError("Type the speaker's address on your own network, like 192.168.1.40")
        if s := await self._describe(f"http://{ip}:1400/xml/device_description.xml"):  # Sonos
            return s
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection(ip, 8009), 4)
            w.close()
        except (OSError, asyncio.TimeoutError):
            raise SpeakerError("Nothing Pulsar can play on answered at that address")
        name = ""
        try:
            d = (await self.app.http.get(f"http://{ip}:8008/setup/eureka_info", timeout=4, follow_redirects=False)).json()
            name = str(d.get("name") or "")
        except (httpx.HTTPError, ValueError, AttributeError):
            pass
        return Speaker(f"cast:{ip}", (name or f"Chromecast at {ip}")[:60], "cast", ip, 8009)

    async def add(self, ip: str) -> dict:
        s = await self._at(ip.strip())
        self.found[s.id] = s
        have = pc.load(self.app.settings.data_dir).get("speakers") or []
        pc.save(self.app.settings.data_dir, {"speakers": [*dict.fromkeys([*have, s.host])][-20:]})
        return self.status()

    # ---- what they fetch ----
    async def song(self, t: Track, where: Speaker) -> tuple[str, str, str | None]:
        """(address, kind, cover address) of a song, made up for this one speaker and song."""
        kind = "audio/mpeg"
        path = None
        if t.id.startswith("local:"):
            path = self.app.db.local_path(t.id)
        elif t.id.startswith("pod:"):
            path = self.app.downloads.path_for(t.id)
        else:
            t = self.app.tidy.standing.get(t.id) or t
            try:
                path = self.app.db.local_path(t.id) if t.id.startswith("local:") else await self.app.downloads.ensure(t)
            except DownloadError as e:
                raise SpeakerError(str(e))
        if not path and not t.id.startswith("pod:"):
            raise SpeakerError("That song's file isn't there anymore")
        if path:
            ext = Path(path).suffix.lower()
            if where.kind != "cast" and ext not in PLAIN:
                path = await asyncio.to_thread(self._plainer, str(path))
            kind = local.mime_for(Path(path)) if t.id.startswith("local:") and ext in PLAIN else cache_mime(str(path))
        key = secrets.token_urlsafe(18)
        self._songs[key] = {"path": str(path) if path else None, "mime": kind, "id": t.id, "cover": t.cover}
        while len(self._songs) > 8:
            self._songs.popitem(last=False)
        base = f"http://{nearby.address_towards(where.host) or nearby.my_addresses()[0]}:{self.app.settings.port}/api/speaker/{key}"
        cover = t.cover if (t.cover or "").startswith("https://") else f"{base}/cover.jpg" if t.cover else None
        return f"{base}/song{Path(path).suffix if path else '.mp3'}", kind, cover

    def _plainer(self, path: str) -> str:
        """A copy as mp3, for speakers that don't read opus or webm."""
        self._tmp = self._tmp or tempfile.TemporaryDirectory(prefix="pulsar-speaker-")
        out = Path(self._tmp.name) / f"{secrets.token_hex(6)}.mp3"
        for old in sorted(Path(self._tmp.name).glob("*.mp3"), key=lambda p: p.stat().st_mtime)[:-3]:
            old.unlink(missing_ok=True)
        ff = ffmpeg_path()
        r = ff and subprocess.run([ff, "-v", "error", "-i", path, "-vn", "-b:a", "320k", str(out)], capture_output=True, timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if not r or r.returncode:
            raise SpeakerError("That song can't be made ready for this speaker")
        return str(out)

    def fetched(self, key: str) -> dict | None:
        return self._songs.get(key)

    # ---- playing ----
    async def play_on(self, sid: str) -> dict:
        s = self.found.get(sid)
        if not s:
            raise SpeakerError("That speaker isn't there anymore. Look again.")
        if not self.app.settings.shared:
            raise SpeakerError("Speakers fetch the music from this computer. Turn on \"Use Pulsar on other devices\" in Settings first.")
        if self.on == sid and self.app.player.output == sid:
            return self.status()
        await self.leave()
        box = self.make(s)
        try:
            await box.open()
            st = await box.status()
        except (OSError, asyncio.TimeoutError, SpeakerError) as e:
            await box.close()
            raise SpeakerError(str(e) if isinstance(e, SpeakerError) else f"{s.name} isn't answering. Is it on, and on the same network?")
        self.on = sid
        self._task = asyncio.create_task(self._follow(s, box, st))
        await asyncio.sleep(0)
        return self.status()

    async def leave(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def _news(self, queue: asyncio.Queue) -> list[dict]:
        """What changed in the player, as soon as it does, and otherwise nothing after a tick. Where the song is
        doesn't count: the speaker told us that itself, and waking up for it would ask the speaker nonstop."""
        end = time.monotonic() + self.tick
        while (left := end - time.monotonic()) > 0:
            try:
                msgs = [await asyncio.wait_for(queue.get(), left)]
            except asyncio.TimeoutError:
                break
            while not queue.empty():
                msgs.append(queue.get_nowait())
            if msgs := [m for m in msgs if m.get("type") != "position"]:
                return msgs
        return []

    async def _follow(self, s: Speaker, box, st: State) -> None:
        """Does on the speaker what the player says, and tells the player how it's going."""
        p = self.app.player
        yours, why = p.volume, None
        me = p.connect(s.id, s.name)
        if st.volume is not None:
            p.set_volume(st.volume)  # the speaker's own, so it never jumps to your PC's
        p.set_output(s.id)
        loaded, told, told_at, volume, last, misses = None, None, 0.0, p.volume, (p.live_position(), time.time()), 0
        try:
            while True:
                msgs = await self._news(me.queue)
                if p.output != s.id or any(m.get("type") == "replaced" for m in msgs):
                    return
                cur = p.current
                if not cur or p.external():
                    if loaded:
                        await box.pause()
                    loaded = told = None
                    continue
                if abs(p.volume - volume) > 0.004:
                    volume = p.volume
                    await box.volume(volume)
                if loaded != cur.id:
                    if not p.playing:
                        if loaded and told:
                            await box.pause()
                            told = False
                        continue
                    at = p.live_position()
                    try:
                        url, mime, cover = await self.song(cur, s)
                        if p.current is not cur and (not p.current or p.current.id != cur.id):
                            continue
                        await box.load(url, mime, cur, cover, at, True)
                        misses = 0
                    except SpeakerError as e:
                        misses += 1
                        p._broadcast({"type": "speaker", "text": f"Skipped {cur.title}: {e}"})
                        if misses >= 3 or p.auto_next() is None:
                            p.pause()
                            misses = 0
                        else:
                            p.next()
                        continue
                    loaded, told, told_at, last = cur.id, True, time.time(), (at, time.time())
                    p.report(s.id, at, True)
                    continue
                moved = next((m["seek"] for m in reversed(msgs) if "seek" in m), None)
                due = last[0] + (time.time() - last[1] if told else 0)
                if moved is None and abs(p.live_position() - due) > JUMP and time.time() - told_at > SETTLE:
                    moved = p.live_position()
                if moved is not None:
                    await box.seek(moved)
                    last, told_at = (moved, time.time()), time.time()
                if p.playing != told:
                    want = p.playing  # you may press again while the speaker is still doing this one
                    await (box.play() if want else box.pause())
                    told, told_at = want, time.time()
                    last = (p.live_position(), time.time())
                    continue
                if moved is not None:
                    continue
                before = p.version
                st = await box.status()
                if p.version != before:  # you pressed something while it answered: its answer is old news
                    continue
                if p.output != s.id or not p.current or p.current.id != loaded:
                    continue
                if st.volume is not None and abs(st.volume - volume) > 0.015 and abs(p.volume - volume) < 0.004:
                    volume = st.volume  # turned on the speaker itself
                    p.set_volume(volume)
                end, loop = (p.trim(cur) or {}).get("end"), p.loop
                if st.ended or (end and st.at >= end - 0.3 and st.playing):
                    loaded = None
                    p.ended(s.id)
                    continue
                if loop and st.at >= loop["end"]:
                    p.seek(loop["start"])
                    continue
                if st.playing is None:
                    last = (p.live_position(), time.time())
                    continue
                if st.playing != told and time.time() - told_at < SETTLE:
                    continue
                told = st.playing
                last = (st.at, time.time())
                p.report(s.id, st.at, st.playing)
        except (OSError, asyncio.TimeoutError, SpeakerError) as e:
            why = str(e) if isinstance(e, SpeakerError) else f"{s.name} stopped answering"
        except Exception:
            log.exception("Playing on %s failed", s.name)
            why = f"{s.name} stopped answering"
        finally:
            self.on = None
            try:
                if why is None:
                    await asyncio.wait_for(box.stop(), 3)
            except (OSError, asyncio.TimeoutError, SpeakerError):
                pass
            await box.close()
            left = p.output
            p.disconnect(me)
            p.set_volume(yours)
            if why and left == s.id:
                p._broadcast({"type": "speaker", "text": why})

    async def close(self) -> None:
        await self.leave()
        if self._tmp:
            self._tmp.cleanup()
