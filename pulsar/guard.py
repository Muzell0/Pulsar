"""Who may talk to Pulsar. Being on this PC isn't enough: every website you open in a browser here is too.

A web page somewhere else can make your browser send things to 127.0.0.1, or give its own name this PC's address
and read the answers. Browsers say which page a request comes from (Origin, Sec-Fetch-Site) and which name it was
sent to (Host), and a page can't lie about any of them. So this looks at all three before anything else does.
What isn't a browser (the phone's shortcuts, Home Assistant, the other PC, speakers) says none of it, and gets in as ever.
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import re
import socket
import sys
import time
from typing import Callable, Iterable
from urllib.parse import parse_qs, urlsplit

PRIVATE = ("/api", "/claude", "/plugin")   # everything else is the app's own pages, with nothing of yours in them
OWN_KEY = ("/api/deck/", "/claude/")       # they check a key of their own, and their page has no address (or isn't a browser)
PICTURES = ("/api/cover/", "/api/art?", "/api/speaker/")  # shown or played by other things on your network. They can be seen, not read
CALLBACKS = ("/api/spotify/callback", "/api/tidal/callback")  # where a sign-in page sends you back to
EXTENSIONS = ("chrome-extension", "moz-extension", "safari-web-extension")  # the Send to Pulsar button
HOME = ("local", "lan", "home", "internal", "localdomain", "home.arpa")  # names only your own network gives out: nobody can buy a website under them
WAIT = 60  # seconds before this PC's names are looked up again


def _search_domains() -> set[str]:
    """What this network puts behind a PC's name ("pc.office.example")."""
    found: set[str] = set()
    try:
        if sys.platform == "win32":
            import winreg
            at = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, at + r"\Interfaces") as k:
                places = [at, *(rf"{at}\Interfaces\{winreg.EnumKey(k, i)}" for i in range(winreg.QueryInfoKey(k)[0]))]
            for p in places:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, p) as k:
                    for name in ("Domain", "DhcpDomain", "SearchList"):
                        try:
                            found |= set(re.split(r"[,\s]+", str(winreg.QueryValueEx(k, name)[0])))
                        except OSError:
                            pass
        else:
            with open("/etc/resolv.conf", encoding="utf-8") as f:
                for line in f:
                    if line.startswith(("search", "domain")):
                        found |= set(line.split()[1:])
    except OSError:
        pass
    return {d.strip(".").lower() for d in found if d.strip(".")}


def own_names() -> set[str]:
    """Every way to write this PC's own name."""
    full = socket.gethostname().lower().rstrip(".")
    short = full.split(".")[0]
    return {n for n in {full, short, *(f"{short}.{d}" for d in {*HOME, *_search_domains()})} if n}


def split_host(host: str) -> tuple[str, str]:
    """("name", "port") from a Host header or an address. IPv6 has colons of its own."""
    m = re.fullmatch(r"\[([0-9a-fA-F:.%]+)\](?::(\d+))?|([^:\[\]/@\s]+)(?::(\d+))?", host.strip())
    return ("", "") if not m else ((m[1] or m[3]).lower().rstrip("."), m[2] or m[4] or "")


def at_home(name: str) -> bool:
    """A name without a dot, or under one that only home networks use. No website has one of those."""
    return bool(name) and ("." not in name or name.endswith(tuple(f".{d}" for d in HOME)))


def is_ip(name: str) -> bool:
    try:
        return bool(ipaddress.ip_address(name.split("%")[0]))
    except ValueError:
        return False


class Guard:
    def __init__(self, app, token: Callable[[], str] = lambda: "", allowed: Iterable[str] = (), links: Callable[[], Iterable[str | None]] = lambda: (),
                 tell: Callable[[str], None] = lambda words: None, names: Callable[[], set[str]] = own_names):
        """links: the addresses the secure link gave out. allowed: names you put in pulsar.toml."""
        self.app, self.token, self.links, self.tell, self._look = app, token, links, tell, names
        self.allowed = {split_host(a.split("://")[-1].rstrip("/"))[0] for a in allowed} - {""}
        self._names: tuple[float, set[str]] = (float("-inf"), set())
        self._told: set[str] = set()

    # ---- the name it was sent to ----
    def known(self, name: str) -> bool:
        """A name no website can point here. An address in numbers can't be a website's name at all, and Tailscale hands out
        every name under ts.net itself. Any other name with a dot has to be this PC's own, or one you allowed."""
        if is_ip(name) or at_home(name) or name in self.allowed or name.endswith(".ts.net"):
            return True
        if name not in self._names[1] and time.monotonic() - self._names[0] > WAIT:
            self._names = (time.monotonic(), self._look())
        return name in self._names[1]

    def near(self, origin: str) -> bool:
        """Is this page something on your own network, like a dashboard that shows Pulsar inside it?"""
        name = (urlsplit(origin).hostname or "").lower()
        if is_ip(name):
            return not ipaddress.ip_address(name.split("%")[0]).is_global
        if name.endswith(".ts.net"):  # other people have pages there too
            return name in {urlsplit(u).hostname for u in self.links() if u}
        return at_home(name) or (bool(name) and self.known(name))

    # ---- the page it came from ----
    def _stranger(self, heads: dict[str, str]) -> str | None:
        """The other website behind this request, or None when it's Pulsar's own page or no page at all."""
        site, origin = heads.get("sec-fetch-site", ""), heads.get("origin", "")
        if site in ("same-origin", "none"):
            return None  # the browser's own word for it
        if origin:
            o = urlsplit(origin)
            usual = {"https": "443", "http": "80"}.get(o.scheme, "")
            try:
                there = ((o.hostname or "").lower().rstrip("."), str(o.port or usual))
            except ValueError:
                return origin
            name, port = split_host(heads.get("host", ""))
            return None if there == (name, port or usual) or there[0] in self.allowed else origin
        return (heads.get("referer") or "another website") if site else None

    def why_not(self, method: str, path: str, heads: dict[str, str], query: str = "", tests: bool = False) -> tuple[int, str, str] | None:
        """(status, words, who) when this request has no business here."""
        private = path.startswith(tuple(f"{p}/" for p in PRIVATE)) or path in PRIVATE
        framed = heads.get("sec-fetch-dest") in ("iframe", "frame", "embed", "object")
        if not private:
            if framed and path in ("/", "/index.html") and heads.get("sec-fetch-site") == "cross-site" and not self.near(heads.get("referer", "")):
                return 403, "Another website tried to show Pulsar inside itself. To do that on purpose, use panel.html.", heads.get("referer") or "another website"
            return None
        given = heads.get("x-pulsar-token") or (parse_qs(query).get("token") or [""])[0]
        if (token := self.token()) and given and hmac.compare_digest(given.encode(), token.encode()):
            return None  # no website knows it, so this is one of yours
        name = split_host(heads.get("host", ""))[0]
        if "host" in heads and not self.known(name) and not (tests and name == "testserver"):  # no Host at all: an old speaker, never a browser
            return 421, f"Pulsar doesn't know the name {name[:80] or 'this was sent to'}. If it's yours, put it under allowed_hosts in pulsar.toml.", name or "no name"
        if path.startswith(OWN_KEY) or (method in ("GET", "HEAD") and f"{path}?".startswith(PICTURES)):
            return None
        who = self._stranger(heads)
        if who is None or (path == "/api/send" and urlsplit(who).scheme in EXTENSIONS):
            return None
        if path in CALLBACKS and method == "GET" and heads.get("sec-fetch-mode", "navigate") == "navigate" and not framed:
            return None  # finished by a code that only the sign-in you started knows
        return 403, "That came from another website, so Pulsar didn't listen.", who

    def _say(self, who: str) -> None:
        name = (urlsplit(who).netloc or who)[:80]
        if name in self._told or len(self._told) >= 50:  # once each, and a page that keeps making up names can't fill the list
            return
        self._told.add(name)
        self.tell(name)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        heads = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        tests = (scope.get("server") or ("",))[0] == "testserver"  # Starlette's test client: a real connection has an address here
        no = self.why_not(scope["method"], scope["path"], heads, (scope.get("query_string") or b"").decode("latin-1"), tests)
        if not no:
            return await self.app(scope, receive, self._plain(scope["path"], send))
        status, words, who = no
        self._say(who)
        body = json.dumps({"detail": words}).encode()
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), (b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff")]})
        await send({"type": "http.response.body", "body": body})

    @staticmethod
    def _plain(path: str, send):
        """An answer is only ever what it says it is: no browser may read one as a script or a page."""
        if not path.startswith("/api/"):
            return send

        async def out(msg):
            if msg["type"] == "http.response.start":
                msg = {**msg, "headers": [*msg.get("headers", ()), (b"x-content-type-options", b"nosniff")]}
            await send(msg)
        return out
