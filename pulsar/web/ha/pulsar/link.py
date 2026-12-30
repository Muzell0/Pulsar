"""Talking to Pulsar over your home network."""
from __future__ import annotations

import asyncio
import json
from urllib.parse import parse_qs, quote, urlsplit


class Refused(Exception):
    """Pulsar is there, and doesn't know this key."""


def read_address(text: str) -> tuple[str, str]:
    """("http://192.168.1.5:8765", the key) from the address Pulsar gives you."""
    p = urlsplit(text.strip())
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("not an address")
    return f"{p.scheme}://{p.netloc}", (parse_qs(p.query).get("token") or [""])[0]


class Link:
    def __init__(self, session, base: str, token: str):
        self.session, self.base, self.token = session, base, token

    async def ask(self, method: str, path: str, body: dict | None = None) -> dict:
        async with asyncio.timeout(20):
            async with self.session.request(method, self.base + path, json=body, headers={"X-Pulsar-Token": self.token}) as r:
                if r.status in (401, 403):
                    raise Refused
                if r.status >= 400:
                    try:
                        said = (await r.json()).get("detail")
                    except Exception:
                        said = None
                    raise RuntimeError(said if isinstance(said, str) else f"Pulsar answered {r.status}")
                return await r.json()

    async def listen(self):
        """Every change in what's playing, as it happens."""
        from aiohttp import ClientTimeout
        async with self.session.get(f"{self.base}/api/events?watch=true&name=Home%20Assistant", headers={"X-Pulsar-Token": self.token}, timeout=ClientTimeout(total=None, connect=15)) as r:
            if r.status in (401, 403):
                raise Refused
            r.raise_for_status()
            data, left = "", b""
            while chunk := await asyncio.wait_for(r.content.readany(), 60):  # it says something every 15 seconds
                *lines, left = (left + chunk).split(b"\n")
                for line in lines:
                    line = line.rstrip(b"\r").decode("utf-8", "replace")
                    if line.startswith("data:"):
                        data += line[5:].strip()
                    elif not line and data:
                        try:
                            yield json.loads(data)
                        finally:
                            data = ""

    def picture(self, cover: str | None) -> str | None:
        """A cover Home Assistant can fetch: one that's on the internet, or one from Pulsar."""
        if not cover or cover.startswith("http"):
            return cover or None
        return f"{self.base}{cover}{'&' if '?' in cover else '?'}token={quote(self.token)}"
