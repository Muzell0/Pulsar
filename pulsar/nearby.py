"""Finds things on your home network: Chromecasts and Google speakers, Sonos and other UPnP speakers and TVs,
Hue bridges and WLED lights. Two old, simple ways of asking everyone at once: mDNS and SSDP.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import struct
import time
from concurrent.futures import ThreadPoolExecutor

MDNS, SSDP = ("224.0.0.251", 5353), ("239.255.255.250", 1900)


def at_home(ip: str) -> bool:
    """An address on your own network, not the internet and not this computer."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.version == 4 and a.is_private and not (a.is_loopback or a.is_link_local or a.is_multicast or a.is_unspecified)


def my_addresses() -> list[str]:
    ips: set[str] = set()
    try:
        ips |= {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        pass
    ips.add(address_towards("10.255.255.255") or "")
    return sorted(ip for ip in ips if at_home(ip))


def address_towards(ip: str) -> str | None:
    """This computer's address as that device sees it."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((ip, 9))
            return s.getsockname()[0]
    except OSError:
        return None


# ---- mDNS ----
def question(service: str) -> bytes:
    name = b"".join(bytes([len(p)]) + p.encode() for p in service.split(".")) + b"\0"
    return struct.pack(">6H", 0, 0, 1, 0, 0, 0) + name + struct.pack(">2H", 12, 0x8001)  # PTR; please answer just me


def _name(d: bytes, i: int) -> tuple[str, int]:
    parts, end, hops = [], None, 0
    while d[i]:
        if d[i] >= 0xC0:
            end = end if end is not None else i + 2
            i = ((d[i] & 0x3F) << 8) | d[i + 1]
            hops += 1
            if hops > 20:
                raise ValueError("going in circles")
            continue
        parts.append(d[i + 1:i + 1 + d[i]].decode("utf-8", "replace"))
        i += 1 + d[i]
    return ".".join(parts), end if end is not None else i + 1


def answers(d: bytes) -> list[dict]:
    """The services in an answer: [{"name", "port", "txt": {}, "ip"}]."""
    try:
        _, _, q, a, n, x = struct.unpack(">6H", d[:12])
        i = 12
        for _ in range(q):
            i = _name(d, i)[1] + 4
        srv, txt, ip, ptr = {}, {}, {}, []
        for _ in range(a + n + x):
            name, i = _name(d, i)
            kind, _, _, size = struct.unpack(">HHIH", d[i:i + 10])
            i += 10
            if kind == 12:
                ptr.append(_name(d, i)[0])
            elif kind == 33:
                srv[name] = (struct.unpack(">H", d[i + 4:i + 6])[0], _name(d, i + 6)[0])
            elif kind == 16:
                j, got = i, {}
                while j < i + size:
                    k, _, v = d[j + 1:j + 1 + d[j]].decode("utf-8", "replace").partition("=")
                    got[k.lower()] = v
                    j += 1 + d[j]
                txt[name] = got
            elif kind == 1 and size == 4:
                ip[name] = socket.inet_ntoa(d[i:i + 4])
            i += size
    except (struct.error, IndexError, ValueError, OSError):
        return []
    return [{"name": n, "port": srv.get(n, (0, ""))[0], "txt": txt.get(n, {}), "ip": ip.get(srv.get(n, (0, ""))[1])} for n in dict.fromkeys([*ptr, *srv])]


def _ask(to: tuple[str, int], packets: list[bytes], seconds: float) -> list[tuple[bytes, str]]:
    """Send to everyone from each of this computer's networks, and collect who answers."""
    def on(address: str):
        got = []
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as s:
                s.bind((address, 0))
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
                end, again = time.monotonic() + seconds, 0.0
                while (now := time.monotonic()) < end:
                    if now >= again:
                        for p in packets:
                            s.sendto(p, to)
                        again = now + seconds / 2.5
                    s.settimeout(max(0.05, min(end, again) - now))
                    try:
                        data, who = s.recvfrom(9000)
                        got.append((data, who[0]))
                    except TimeoutError:
                        pass
        except OSError:
            pass
        return got
    mine = my_addresses()
    if not mine:
        return []
    with ThreadPoolExecutor(len(mine)) as pool:
        return [x for part in pool.map(on, mine) for x in part if at_home(x[1])]


def mdns(services: list[str], seconds: float = 2.5) -> list[dict]:
    out = {}
    for data, who in _ask(MDNS, [question(s) for s in services], seconds):
        for a in answers(data):
            if any(a["name"].endswith(s) for s in services) and a["port"]:
                out[a["name"]] = {**a, "ip": a["ip"] if a["ip"] and at_home(a["ip"]) else who}
    return list(out.values())


def ssdp(targets: list[str], seconds: float = 2.5) -> list[str]:
    """Where the devices that answered describe themselves. Only addresses on the device itself count."""
    ask = [f'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\nST: {t}\r\n\r\n'.encode() for t in targets]
    out = {}
    for data, who in _ask(SSDP, ask, seconds):
        m = re.search(rb"(?im)^location:\s*(http://([\d.]+)(?::\d+)?/\S*)", data)
        if m and m.group(2).decode() == who:
            out[m.group(1).decode("latin-1")] = 1
    return list(out)
