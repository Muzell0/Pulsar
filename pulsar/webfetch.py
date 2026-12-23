"""Fetching from addresses that other people write (podcast feeds and what's in them).

Anyone can put any address in a feed, also one inside your home network. So every hop is checked first:
only http and https, and only machines on the public internet.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx

HOPS = 8  # podcast hosts send you through a few counters before the file


class NotPublic(Exception):
    pass


def is_public(host: str, port: int) -> bool:
    try:
        found = {i[4][0] for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
        return bool(found) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in found)
    except (OSError, ValueError, UnicodeError):
        return False


async def check(url: str) -> str:
    parts = urlsplit(url)
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        port = 0
    if parts.scheme not in ("http", "https") or not parts.hostname or not port or parts.username:
        raise NotPublic("That isn't a web address")
    if not await asyncio.to_thread(is_public, parts.hostname, port):
        raise NotPublic("That address can't be reached, or it isn't on the internet")
    return url


async def get(http: httpx.AsyncClient, url: str, headers: dict | None = None) -> httpx.Response:
    """An open (streaming) answer. Close it with aclose()."""
    for _ in range(HOPS):
        await check(url)
        r = await http.send(http.build_request("GET", url, headers=headers or {}), stream=True, follow_redirects=False)
        if r.status_code not in (301, 302, 303, 307, 308) or "location" not in r.headers:
            return r
        await r.aclose()
        url = urljoin(url, r.headers["location"])
    raise NotPublic("That address keeps sending us somewhere else")
