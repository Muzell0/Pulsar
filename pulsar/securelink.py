"""A secure (https) address for Pulsar, through Tailscale.

Phones only allow the microphone, notifications and songs saved on the phone on a secure page. Tailscale gives
this PC a real certificate and passes visits on to Pulsar, for your own Tailscale devices only: "serve", never
"funnel", so nothing is opened to the internet.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger("pulsar.securelink")

PLACES = (r"C:\Program Files\Tailscale\tailscale.exe", "/Applications/Tailscale.app/Contents/MacOS/Tailscale")
PORTS = (443, 8443, 10000)


class LinkError(Exception):
    def __init__(self, words: str, url: str | None = None):
        super().__init__(words)
        self.url = url  # a page that fixes it


def find() -> str | None:
    return shutil.which("tailscale") or next((p for p in PLACES if Path(p).is_file()), None)


def run(args: list[str], seconds: float = 15) -> tuple[int, str]:
    exe = find()
    if not exe:
        raise LinkError("Tailscale isn't installed on this PC")
    p = subprocess.Popen([exe, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        out, _ = p.communicate(timeout=seconds)
        return p.returncode, out.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:  # it waits while you still have to turn something on in the browser
        p.kill()
        out, _ = p.communicate()
        return -1, out.decode("utf-8", "replace")


class SecureLink:
    def __init__(self, port: Callable[[], int], run: Callable = run, find: Callable = find):
        self.port, self._run, self._find = port, run, find
        self.url: str | None = None
        self._seen: tuple[float, dict] = (-1e9, {})  # when Tailscale was asked about your devices, and what it said

    def _json(self, *args) -> dict:
        code, out = self._run(list(args))
        try:
            d = json.loads(out[out.index("{"):]) if code == 0 and "{" in out else {}
        except ValueError:
            d = {}
        return d if isinstance(d, dict) else {}

    def _ours(self, serving: dict, name: str) -> int | None:
        """The port our own address is on, if it's on."""
        for at, web in (serving.get("Web") or {}).items():
            to = ((web.get("Handlers") or {}).get("/") or {}).get("Proxy") or ""
            if re.fullmatch(rf"http://(127\.0\.0\.1|localhost):{self.port()}/?", to) and at.split(":")[0] == name:
                return int(at.rsplit(":", 1)[1])
        return None

    def status(self) -> dict:
        if not self._find():
            self.url = None
            return {"tailscale": False, "ready": False, "url": None}
        me = self._json("status", "--json")
        name = ((me.get("Self") or {}).get("DNSName") or "").rstrip(".")
        ready = me.get("BackendState") == "Running" and bool(name)
        port = self._ours(self._json("serve", "status", "--json"), name) if ready else None
        self.url = f"https://{name}{'' if port == 443 else f':{port}'}" if port else None
        return {"tailscale": True, "ready": ready, "url": self.url}

    def near(self, ip: str) -> bool | None:
        """Is the device at this Tailscale address on the same network as this PC? None: Tailscale can't say (they may
        be talking through a relay, or haven't in a while)."""
        if not self._find():
            return None
        if time.monotonic() - self._seen[0] > 30:
            self._seen = (time.monotonic(), self._json("status", "--json"))
        for peer in (self._seen[1].get("Peer") or {}).values():
            if ip in (peer.get("TailscaleIPs") or []):
                try:
                    at = ipaddress.ip_address((peer.get("CurAddr") or "").rsplit(":", 1)[0].strip("[]").split("%")[0])
                except ValueError:
                    return None
                return at.is_private and not at.is_loopback
        return None

    def turn_on(self) -> dict:
        s = self.status()
        if not s["tailscale"]:
            raise LinkError("Install Tailscale on this PC and on your phone first. It's free for yourself.", "https://tailscale.com/download")
        if not s["ready"]:
            raise LinkError("Open Tailscale on this PC and sign in first")
        if s["url"]:
            return s
        used = {int(k) for k in (self._json("serve", "status", "--json").get("TCP") or {}) if str(k).isdigit()}  # something else of yours: left alone
        port = next((p for p in PORTS if p not in used), None)
        if not port:
            raise LinkError("Tailscale is already using every port Pulsar could take")
        code, out = self._run(["serve", "--bg", f"--https={port}", f"http://127.0.0.1:{self.port()}"])
        s = self.status()
        if s["url"]:
            return s
        log.warning("tailscale serve: %s %s", code, out[:500])
        page = re.search(r"https://login\.tailscale\.com/\S+", out)
        if page:
            raise LinkError("Tailscale wants you to allow secure addresses once. Allow it on the page that opens, then try again.", page[0])
        raise LinkError("Tailscale didn't turn it on. In Tailscale's admin page, under DNS, turn on MagicDNS and HTTPS Certificates, then try again.", "https://login.tailscale.com/admin/dns")

    def turn_off(self) -> dict:
        s = self.status()
        if s["url"]:
            port = s["url"].rsplit(":", 1)[-1]
            self._run(["serve", f"--https={port if port.isdigit() else 443}", "off"])
        return self.status()


class FrontDoor:
    """Tailscale hands visits on from this PC itself, and "from this PC" needs no token. So a visit that came
    through someone else's hands never counts as this PC, whoever the last hand was."""

    HANDED = {b"x-forwarded-for", b"x-forwarded-host", b"x-forwarded-proto", b"forwarded", b"tailscale-user-login", b"via"}

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            heads = scope.get("headers") or []
            host = next((v.split(b":")[0].lower() for k, v in heads if k == b"host"), b"")
            if (host.endswith(b".ts.net") or any(k in self.HANDED for k, _ in heads)) and (scope.get("client") or ("",))[0] in ("127.0.0.1", "::1", "localhost", "testclient"):
                scope = {**scope, "client": ("0.0.0.0", 0)}
        await self.app(scope, receive, send)
