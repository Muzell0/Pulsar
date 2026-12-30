"""Keyboard, mouse and case lights that follow the music, through the free OpenRGB app (openrgb.org).

OpenRGB talks to nearly every brand's lights and lets other programs on this PC steer them (its "SDK Server" tab,
port 6742). Pulsar speaks the oldest version of that language, which every OpenRGB understands. The colors drift
across the keys, and swell softly with the beat: never faster than twice a second, so it isn't a strobe. How your
lights were set comes back when the music stops for good or Pulsar closes.
"""
from __future__ import annotations

import asyncio
import logging
import math
import struct
import time

from . import pc, sound

log = logging.getLogger("pulsar.keys")

HOST, PORT = "127.0.0.1", 6742
COUNT, DATA, NAME, LEDS, CUSTOM, MODE = 0, 1, 50, 1050, 1100, 1101
KINDS = {0: "Motherboard", 1: "Memory", 2: "Graphics card", 3: "Cooler", 4: "LED strip", 5: "Keyboard", 6: "Mouse", 7: "Mouse mat", 8: "Headset", 9: "Headset stand", 10: "Gamepad", 11: "Light", 12: "Speaker"}
RATE, QUIET = 1 / 12, 90


class NoKeys(Exception):
    pass


class _Read:
    def __init__(self, raw: bytes):
        self.raw, self.at = raw, 0

    def take(self, fmt: str):
        out = struct.unpack_from("<" + fmt, self.raw, self.at)
        self.at += struct.calcsize("<" + fmt)
        return out[0] if len(out) == 1 else out

    def skip(self, each: int) -> None:
        """Past a list: its length, then that many things of this size."""
        n = self.take("H")
        self.at += n * each

    def text(self) -> str:
        n = self.take("H")
        out = self.raw[self.at:self.at + n].rstrip(b"\0").decode("utf-8", "replace")
        self.at += n
        return out


def read_device(raw: bytes) -> dict:
    """What OpenRGB says about one device: its name, kind, colors now, and the mode it's in (to put back)."""
    r = _Read(raw)
    r.take("I")
    kind, name = r.take("i"), r.text()
    for _ in range(4):
        r.text()  # what it is, version, serial, where
    modes, active, was = r.take("H"), r.take("i"), b""
    for i in range(modes):
        start = r.at
        r.text()
        r.take("iIIIIIIII")  # value, flags, slowest, fastest, fewest and most colors, speed, direction, color mode
        r.skip(4)
        if i == active:
            was = raw[start:r.at]
    for _ in range(r.take("H")):
        r.text()
        r.take("iIII")
        r.skip(1)  # which key is where
    leds = r.take("H")
    for _ in range(leds):
        r.text()
        r.take("I")
    colors = [r.take("I") for _ in range(r.take("H"))]
    return {"kind": KINDS.get(kind, "Lights"), "name": name[:80], "leds": len(colors), "colors": colors, "mode": active, "was": was}


class OpenRGB:
    """One connection."""

    def __init__(self, reader, writer):
        self.r, self.w = reader, writer

    @classmethod
    async def open(cls, host=HOST, port=PORT) -> "OpenRGB":
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 3)
        except (OSError, asyncio.TimeoutError):
            raise NoKeys("OpenRGB isn't answering. Open it, go to SDK Server, and press Start Server.")
        me = cls(reader, writer)
        me.send(0, NAME, b"Pulsar\0")
        return me

    def send(self, device: int, what: int, body: bytes = b"") -> None:
        self.w.write(b"ORGB" + struct.pack("<III", device, what, len(body)) + body)

    async def _answer(self, what: int) -> bytes:
        while True:
            try:
                head = await asyncio.wait_for(self.r.readexactly(16), 5)
                _, got, size = struct.unpack("<III", head[4:])
                if head[:4] != b"ORGB" or size > 4_000_000:
                    raise NoKeys("Something else than OpenRGB answered")
                body = await asyncio.wait_for(self.r.readexactly(size), 5)
            except (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError):
                raise NoKeys("OpenRGB stopped answering")
            if got == what:  # it also says when its device list changed
                return body

    async def devices(self) -> list[dict]:
        self.send(0, COUNT)
        n = struct.unpack_from("<I", await self._answer(COUNT))[0]
        out = []
        for i in range(min(n, 64)):
            self.send(i, DATA)
            out.append({"id": i, **read_device(await self._answer(DATA))})
        return [d for d in out if d["leds"]]

    def paint(self, device: int, colors: list[int]) -> None:
        body = struct.pack(f"<H{len(colors)}I", len(colors), *colors)
        self.send(device, LEDS, struct.pack("<I", len(body) + 4) + body)

    def by_hand(self, device: int) -> None:
        self.send(device, CUSTOM)

    def put_back(self, d: dict) -> None:
        if d["was"]:
            body = struct.pack("<i", d["mode"]) + d["was"]
            self.send(d["id"], MODE, struct.pack("<I", len(body) + 4) + body)
        self.paint(d["id"], d["colors"])

    async def flush(self) -> None:
        try:
            await asyncio.wait_for(self.w.drain(), 3)
        except (OSError, asyncio.TimeoutError):
            raise NoKeys("OpenRGB stopped answering")

    def close(self) -> None:
        self.w.close()


def frame(palette: list[tuple[int, int, int]], n: int, at: float, swell: float, bright: float) -> list[int]:
    """The color of each of n lights: the cover's colors as a slow wave. at: seconds. swell: 0 to 1, the beat."""
    out, k = [], len(palette)
    level = bright * (0.72 + 0.28 * swell)
    for i in range(n):
        x = ((i / max(n, 12)) * 1.0 + at * 0.05) % 1 * k
        a, b, f = palette[int(x) % k], palette[(int(x) + 1) % k], x % 1
        f = f * f * (3 - 2 * f)
        r, g, bl = (max(0, min(255, round((p + (q - p) * f) * level))) for p, q in zip(a, b))
        out.append(r | g << 8 | bl << 16)
    return out


class Keys:
    def __init__(self, app_state, connect=OpenRGB.open, clock=time.time):
        self.app, self.connect, self.clock = app_state, connect, clock
        self.link: OpenRGB | None = None
        self.found: list[dict] = []
        self.error = ""
        self._wake = asyncio.Event()

    def _conf(self) -> dict:
        d = pc.load(self.app.settings.data_dir).get("keys") or {}
        return {"on": bool(d.get("on")), "beat": bool(d.get("beat", True)), "bright": min(1.0, max(0.1, float(d.get("bright") or 1))), "skip": [str(x) for x in d.get("skip") or []][:64]}

    def status(self) -> dict:
        c = self._conf()
        return {**{k: c[k] for k in ("on", "beat", "bright")}, "error": self.error if c["on"] else "", "devices": [{"name": d["name"], "kind": d["kind"], "on": d["name"] not in c["skip"]} for d in self.found]}

    async def set(self, changes: dict) -> dict:
        c = {**self._conf(), **{k: v for k, v in changes.items() if k in ("on", "beat", "bright", "skip") and v is not None}}
        if c["on"] and not self.link:
            await self._open()  # says what's wrong right away
        before = set(self._conf()["skip"])
        pc.save(self.app.settings.data_dir, {"keys": c})
        if self.link:
            for d in self.found:
                if d["name"] in set(c["skip"]) - before:
                    self.link.put_back(d)
                elif d["name"] in before - set(c["skip"]):
                    self.link.by_hand(d["id"])
        if not c["on"]:
            await self.stop()
        self._wake.set()
        return self.status()

    async def _open(self) -> None:
        link = await self.connect()
        try:
            self.found = await link.devices()
        except Exception:
            link.close()
            raise
        if not self.found:
            link.close()
            raise NoKeys("OpenRGB is on, but it doesn't see any lights")
        self.link, self.error = link, ""
        skip = self._conf()["skip"]
        for d in self.found:
            if d["name"] not in skip:
                link.by_hand(d["id"])

    async def stop(self) -> None:
        """Your own lights again."""
        link, self.link = self.link, None
        if link:
            try:
                skip = self._conf()["skip"]
                for d in self.found:
                    if d["name"] not in skip:
                        link.put_back(d)
                await link.flush()
            except NoKeys:
                pass
            link.close()

    def _swell(self, t) -> float:
        """1 on the beat, fading to 0 before the next. Every other beat for fast songs."""
        r = sound.row(self.app.db, t.id) if t.source != "podcast" else None
        if not r or not r.get("bpm") or (r.get("steady") or 0) < sound.STEADY:
            return 0.5 + 0.5 * math.sin(self.clock() * 0.8)
        beat = 60 / r["bpm"]
        every = beat * max(1, -(-0.5 // beat))
        part = ((self.app.player.live_position() - (r.get("beat_in") or 0)) % every) / every
        return (1 - part) ** 1.7

    async def background(self) -> None:
        quiet = 0.0
        while True:
            wait = 2.0
            try:
                c, p = self._conf(), self.app.player
                if c["on"] and p.playing and p.current:
                    if not self.link:
                        await self._open()
                    quiet, wait = self.clock(), RATE
                    palette = await self.app.lights.colours_of(p.current)
                    swell = self._swell(p.current) if c["beat"] else 0.6
                    for d in self.found:
                        if d["name"] not in c["skip"]:
                            self.link.paint(d["id"], frame(palette, d["leds"], self.clock(), swell, c["bright"]))
                    await self.link.flush()
                elif self.link and self.clock() - quiet > QUIET:
                    await self.stop()
            except NoKeys as e:
                self.error, wait = str(e), 20
                if self.link:
                    self.link.close()
                    self.link = None
            except asyncio.CancelledError:
                await self.stop()
                raise
            except Exception:
                log.exception("The keyboard lights had a hiccup")
                wait = 20
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), wait)
            except asyncio.TimeoutError:
                pass
