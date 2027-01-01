"""Fetching from addresses that other people write (podcast feeds and what's in them).

Anyone can put any address in a feed, also one inside your home network. So every hop is checked first:
only http and https, and only machines on the public internet. And the address that was checked is the one
that's called: a name that's looked up twice can answer with something else the second time.
"""
from __future__ import annotations

import asyncio
import contextvars
import ipaddress
import logging
import socket
from urllib.parse import urljoin, urlsplit

import httpcore
import httpx

log = logging.getLogger("pulsar.webfetch")

HOPS = 8  # podcast hosts send you through a few counters before the file
_outside: contextvars.ContextVar[bool] = contextvars.ContextVar("outside", default=False)  # this request may only go to the public internet


class NotPublic(Exception):
    pass


def addresses(host: str, port: int) -> list[str]:
    """Where this name is, or nothing when any of it isn't on the public internet. The old kind of address first: everyone has those."""
    try:
        found = {i[4][0] for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
        return sorted(found, key=lambda a: (":" in a, a)) if all(ipaddress.ip_address(a.split("%")[0]).is_global for a in found) else []
    except (OSError, ValueError, UnicodeError):
        return []


def is_public(host: str, port: int) -> bool:
    return bool(addresses(host, port))


class Careful(httpcore.AsyncNetworkBackend):
    """Opens connections for the app's web client. For get() below it calls the very address it checked. The name still goes
    along in the request and the certificate, so nothing else changes."""

    def __init__(self, real: httpcore.AsyncNetworkBackend):
        self.real = real

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        where = await asyncio.to_thread(addresses, host, port) if _outside.get() else [host]
        problem: Exception = httpcore.ConnectError("That address isn't on the internet")
        for a in where:
            try:
                return await self.real.connect_tcp(a, port, timeout=timeout, local_address=local_address, socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as e:
                problem = e
        raise problem

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        return await self.real.connect_unix_socket(path, timeout=timeout, socket_options=socket_options)

    async def sleep(self, seconds):
        await self.real.sleep(seconds)


def careful(http: httpx.AsyncClient) -> httpx.AsyncClient:
    try:  # httpx has no door for this. Without it every hop is still checked, only not at the same moment
        pool = http._transport._pool
        pool._network_backend = Careful(pool._network_backend)
    except AttributeError:
        log.warning("This httpx can't be told which address to call")
    return http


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
        ours = _outside.set(True)
        try:
            r = await http.send(http.build_request("GET", url, headers=headers or {}), stream=True, follow_redirects=False)
        finally:
            _outside.reset(ours)
        if r.status_code not in (301, 302, 303, 307, 308) or "location" not in r.headers:
            return r
        await r.aclose()
        url = urljoin(url, r.headers["location"])
    raise NotPublic("That address keeps sending us somewhere else")
