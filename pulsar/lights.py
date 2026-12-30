"""Lights that follow the music: Philips Hue, and LED strips running WLED.

They take the colours of the cover. "Calm" drifts slowly through them; "beat" moves on with the beat, for songs
whose beat Pulsar knows (sound.py). Never faster than twice a second and always fading, so it isn't a strobe.
Everything stays on your own network, and the lights go back to how they were when the music stops for good.
"""
from __future__ import annotations

import asyncio
import colorsys
import hashlib
import io
import logging
import time
from typing import Callable

import httpx

from . import nearby, pc, sound, webfetch

log = logging.getLogger("pulsar.lights")

CALM, FASTEST, QUIET_AFTER = 6.0, 0.5, 90
EARLY = 0.08  # seconds a light needs to react


class LightError(Exception):
    pass


def xy(rgb: tuple[int, int, int]) -> list[float]:
    """A colour the way Hue wants it."""
    r, g, b = ((v / 255 / 12.92 if v / 255 <= 0.04045 else ((v / 255 + 0.055) / 1.055) ** 2.4) for v in rgb)
    x, y, z = r * 0.4124 + g * 0.3576 + b * 0.1805, r * 0.2126 + g * 0.7152 + b * 0.0722, r * 0.0193 + g * 0.1192 + b * 0.9505
    n = x + y + z
    return [round(x / n, 4), round(y / n, 4)] if n else [0.3127, 0.329]


def lively(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    """The same colour, strong enough to see on a wall."""
    h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    return tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h, min(1.0, max(0.55, s * 1.3)) if s > 0.12 else s, 1.0))


def made_up(seed: str) -> list[tuple[int, int, int]]:
    h = int(hashlib.sha1(seed.encode()).hexdigest()[:4], 16) / 65535
    return [tuple(round(c * 255) for c in colorsys.hsv_to_rgb((h + d) % 1, 0.8, 1)) for d in (0, 0.09, 0.5)]


def colours(picture: bytes, seed: str) -> list[tuple[int, int, int]]:
    """Up to four clearly different colours of a cover, the most colourful first."""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(picture)) as im:
            im.draft("RGB", (128, 128))
            small = im.convert("RGB").resize((48, 48)).quantize(12)
        flat, counts = small.getpalette(), small.getcolors()
    except Exception:
        return made_up(seed)
    found = []
    for n, i in counts:
        rgb = tuple(flat[i * 3:i * 3 + 3])
        h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
        if v > 0.18:
            found.append((s * v * (n / 2304) ** 0.5, h, s, rgb))
    out: list = []
    for _, h, s, rgb in sorted(found, reverse=True):
        if s < 0.2 and out:
            continue
        if all(min(abs(h - k), 1 - abs(h - k)) > 0.05 for k, _ in out):
            out.append((h, lively(rgb)))
    return [c for _, c in out[:4]] or made_up(seed)


class Lights:
    def __init__(self, app_state, client: Callable | None = None):
        self.app = app_state
        self.found: dict[str, dict] = {}   # id -> {"id","kind","ip","name"}
        self.rooms: list[dict] = []
        self._client = client
        self._wake = asyncio.Event()
        self._before: dict[str, dict] = {}  # how each light was
        self._palette: tuple[str, list] = ("", [])
        self._failed = 0
        self._dawn = 0.0  # a wake-up light is on until then

    # ---- settings (for this PC) ----
    def _conf(self) -> dict:
        d = pc.load(self.app.settings.data_dir).get("lights") or {}
        return {"on": bool(d.get("on")), "style": d.get("style") if d.get("style") in ("calm", "beat") else "calm", "bright": min(1.0, max(0.05, float(d.get("bright") or 0.7))),
                "bridges": d.get("bridges") or {}, "strips": d.get("strips") or {}, "rooms": d.get("rooms") or []}

    def _save(self, **changes) -> None:
        pc.save(self.app.settings.data_dir, {"lights": {**self._conf(), **changes}})
        self._wake.set()

    def status(self) -> dict:
        c = self._conf()
        return {"on": c["on"], "style": c["style"], "bright": c["bright"],
                "found": [{**f, "ready": f["ip"] in c["bridges"] or f["ip"] in c["strips"]} for f in self.found.values()],
                "strips": [{"ip": ip, "name": n} for ip, n in c["strips"].items()], "bridges": list(c["bridges"]),
                "rooms": [{**r, "on": r["id"] in c["rooms"]} for r in self.rooms]}

    def set(self, changes: dict) -> dict:
        self._save(**{k: v for k, v in changes.items() if k in ("on", "style", "bright", "rooms")})
        return self.status()

    # ---- asking ----
    async def _ask(self, method: str, url: str, body=None):
        """Lights sign their own certificates, so this has its own client, used for your network only."""
        self._client = self._client or httpx.AsyncClient(verify=False, timeout=4, follow_redirects=False)
        if not nearby.at_home(httpx.URL(url).host):
            raise LightError("That isn't an address on your own network")
        try:
            r = await self._client.request(method, url, json=body)
            return r.json()
        except (httpx.HTTPError, ValueError):
            raise LightError("The lights aren't answering")

    async def look(self) -> dict:
        got = await asyncio.to_thread(nearby.mdns, ["_hue._tcp.local", "_wled._tcp.local"])
        self.found = {}
        for g in got:
            kind = "hue" if "_hue." in g["name"] else "wled"
            self.found[g["ip"]] = {"id": g["ip"], "ip": g["ip"], "kind": kind, "name": g["name"].split("._")[0][:60] or ("Hue bridge" if kind == "hue" else "LED strip")}
        await self.read_rooms()
        return self.status()

    async def add(self, ip: str) -> dict:
        """Connect a bridge or strip. A Hue bridge wants its round button pressed first."""
        ip = ip.strip()
        if not nearby.at_home(ip):
            raise LightError("Type its address on your own network, like 192.168.1.40")
        c = self._conf()
        kind = (self.found.get(ip) or {}).get("kind")
        if kind != "hue":
            try:
                info = await self._ask("GET", f"http://{ip}/json/info")
                if isinstance(info, dict) and str(info.get("brand", "")).upper() == "WLED":
                    self._save(strips={**c["strips"], ip: str(info.get("name") or "LED strip")[:60]})
                    return self.status()
            except LightError:
                if kind == "wled":
                    raise
        got = await self._ask("POST", f"https://{ip}/api", {"devicetype": "pulsar#pc"})
        first = got[0] if isinstance(got, list) and got and isinstance(got[0], dict) else {}
        if (first.get("error") or {}).get("type") == 101:
            raise LightError("Press the round button on your Hue bridge, then try again within 30 seconds")
        key = (first.get("success") or {}).get("username")
        if not key:
            raise LightError("That isn't a Hue bridge or a WLED light")
        self._save(bridges={**c["bridges"], ip: key})
        await self.read_rooms()
        if not c["rooms"] and self.rooms:
            self._save(rooms=[self.rooms[0]["id"]])
        return self.status()

    async def forget(self, ip: str) -> dict:
        c = self._conf()
        await self.put_back()
        self._save(bridges={k: v for k, v in c["bridges"].items() if k != ip}, strips={k: v for k, v in c["strips"].items() if k != ip})
        self.rooms = [r for r in self.rooms if not r["id"].startswith(f"{ip}/")]
        return self.status()

    async def read_rooms(self) -> None:
        rooms = []
        for ip, key in self._conf()["bridges"].items():
            try:
                groups, lamps = await self._ask("GET", f"https://{ip}/api/{key}/groups"), await self._ask("GET", f"https://{ip}/api/{key}/lights")
            except LightError:
                rooms += [r for r in self.rooms if r["id"].startswith(f"{ip}/")]
                continue
            if not isinstance(groups, dict) or not isinstance(lamps, dict):
                continue
            for gid, g in groups.items():
                able = [i for i in g.get("lights") or [] if "xy" in ((lamps.get(i) or {}).get("state") or {})]
                if g.get("type") in ("Room", "Zone", "Entertainment") and able:
                    rooms.append({"id": f"{ip}/{gid}", "name": str(g.get("name"))[:60], "lights": able})
        self.rooms = rooms

    # ---- following ----
    def _lamps(self, c: dict) -> list[tuple[str, str]]:
        """(address, what it answers to) of every light that takes part."""
        out = [(f"http://{ip}/json/state", "wled") for ip in c["strips"]]
        for r in self.rooms:
            ip = r["id"].split("/")[0]
            if r["id"] in c["rooms"] and ip in c["bridges"]:
                out += [(f"https://{ip}/api/{c['bridges'][ip]}/lights/{i}", "hue") for i in r["lights"]]
        return list(dict.fromkeys(out))

    async def _colours(self, t) -> list:
        if self._palette[0] == t.id:
            return self._palette[1]
        raw = b""
        try:
            if (t.cover or "").startswith("/api/"):
                raw = (await self.app.http.get(f"http://127.0.0.1:{self.app.settings.port}{t.cover}", timeout=8)).content
            elif t.cover:
                r = await webfetch.get(self.app.http, t.cover, {})
                raw = await r.aread()
                await r.aclose()
        except Exception:
            pass
        self._palette = (t.id, await asyncio.to_thread(colours, raw, t.id))
        return self._palette[1]

    colours_of = _colours  # the keyboard lights use them too (keys.py)

    async def _remember(self, lamps) -> None:
        for url, kind in lamps:
            if url in self._before:
                continue
            got = await self._ask("GET", url)
            if kind == "wled":
                self._before[url] = {"on": got.get("on"), "bri": got.get("bri"), "seg": [{"id": s.get("id"), "col": s.get("col"), "fx": s.get("fx")} for s in got.get("seg") or []]}
            else:
                st = got.get("state") or {}
                self._before[url] = {"on": st.get("on"), "bri": st.get("bri"), **({"ct": st["ct"]} if st.get("colormode") == "ct" and "ct" in st else {"xy": st["xy"]} if "xy" in st else {})}

    async def put_back(self) -> None:
        was, self._before = self._before, {}
        for url, st in was.items():
            try:
                if "/json/state" in url:
                    await self._ask("POST", url, {k: v for k, v in st.items() if v is not None})
                elif st.get("on"):
                    await self._ask("PUT", f"{url}/state", {k: v for k, v in st.items() if v is not None})
                else:
                    await self._ask("PUT", f"{url}/state", {"on": False})
            except LightError:
                pass

    async def show(self, lamps, palette, step: int, bright: float, fade: float) -> None:
        async def one(n, url, kind):
            rgb = palette[(n + step) % len(palette)]
            if kind == "wled":
                two = palette[(n + step + 1) % len(palette)]
                await self._ask("POST", url, {"on": True, "bri": round(bright * 255), "transition": round(fade * 10), "seg": [{"col": [list(rgb), list(two), [0, 0, 0]]}]})
            else:
                await self._ask("PUT", f"{url}/state", {"on": True, "bri": max(1, round(bright * 254)), "xy": xy(rgb), "transitiontime": round(fade * 10)})
        hue = [x for x in enumerate(lamps) if x[1][1] == "hue"]
        part = hue if len(hue) <= 5 or fade > 1 else [x for x in hue if x[0] % 3 == step % 3]  # a bridge takes about ten changes a second
        todo = [one(n, *lamp) for n, lamp in [*part[:20], *(x for x in enumerate(lamps) if x[1][1] == "wled")]]
        for r in await asyncio.gather(*todo, return_exceptions=True):
            if isinstance(r, LightError):
                self._failed += 1
                return
            if isinstance(r, Exception):
                raise r
        self._failed = 0

    async def sunrise(self, part: float) -> None:
        """The wake-up light: from a deep red glimmer (0) to warm daylight (1). Works with "Lights follow the music" off too."""
        c = self._conf()
        if c["bridges"] and not self.rooms:
            await self.read_rooms()
        lamps = self._lamps(c)
        if not lamps:
            return
        self._dawn = time.time() + 600
        await self._remember(lamps)
        part = min(1.0, max(0.0, part))
        stops = [(255, 60, 10), (255, 130, 40), (255, 190, 110), (255, 225, 180)]
        i = min(2, int(part * 3))
        f = part * 3 - i
        rgb = tuple(round(a + (b - a) * f) for a, b in zip(stops[i], stops[i + 1]))
        await self.show(lamps, [rgb], 0, max(0.01, part ** 1.6), 14)

    def dawn_over(self, keep: bool = True) -> None:
        """You're up. keep: the light stays on the way it is now."""
        if self._dawn:
            self._dawn = 0.0
            if keep:
                self._before = {}

    def _next_beat(self, t) -> tuple[float, bool]:
        """(seconds until the next change, on the beat?)."""
        r = sound.row(self.app.db, t.id) if t.source != "podcast" else None
        if not r or not r.get("bpm") or (r.get("steady") or 0) < sound.STEADY:
            return CALM / 2, False
        beat = 60 / r["bpm"]
        every = beat * max(1, -(-FASTEST // beat))
        at = self.app.player.live_position() + EARLY - (r.get("beat_in") or 0)
        return every - at % every, True

    async def background(self) -> None:
        step, quiet, last = 0, time.time(), 0.0
        while True:
            wait = 2.0
            try:
                c, p = self._conf(), self.app.player
                if c["on"] and c["bridges"] and not self.rooms:
                    await self.read_rooms()
                lamps = self._lamps(c) if c["on"] else []
                if self._dawn > time.time():
                    pass  # the alarm has them
                elif lamps and p.playing and p.current:
                    quiet = time.time()
                    palette = await self._colours(p.current)
                    await self._remember(lamps)
                    wait, beat = self._next_beat(p.current) if c["style"] == "beat" else (CALM, False)
                    if beat and wait < 0.05:
                        wait += FASTEST
                    if time.time() - last >= FASTEST * 0.8:
                        await self.show(lamps, palette, step, c["bright"], 0.3 if beat else wait * 0.8)
                        step, last = step + 1, time.time()
                        if beat:
                            wait = self._next_beat(p.current)[0]
                    if self._failed > 5:
                        wait, self._failed = 30, 0
                elif self._before and (not c["on"] or time.time() - quiet > QUIET_AFTER):
                    await self.put_back()
            except LightError:
                wait = 20
            except Exception:
                log.exception("The lights had a hiccup")
                wait = 20
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), wait)
            except asyncio.TimeoutError:
                pass
