"""Notifications on your phone, also while Pulsar is closed there: new releases, concerts, episodes and messages.

Web push: the phone's own service (Apple, Google, Mozilla or Microsoft) carries a note that only that phone can
open. Each device picks what it wants to hear about. Needs the secure address (securelink.py).
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import struct
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

log = logging.getLogger("pulsar.push")

KINDS = ("messages", "releases", "concerts", "podcasts")
SERVICES = ("fcm.googleapis.com", "web.push.apple.com", ".push.apple.com", "updates.push.services.mozilla.com", ".push.services.mozilla.com", ".notify.windows.com")
MOST = 20


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def point(key) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _hkdf(salt: bytes, secret: bytes, info: bytes, size: int) -> bytes:
    return HKDF(hashes.SHA256(), size, salt, info).derive(secret)


def lock(text: bytes, theirs: bytes, auth: bytes, mine=None, salt: bytes | None = None) -> bytes:
    """A note only that device can open (RFC 8291)."""
    mine, salt = mine or ec.generate_private_key(ec.SECP256R1()), salt or os.urandom(16)
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
    me = point(mine.public_key())
    key = _hkdf(auth, shared, b"WebPush: info\0" + theirs + me, 32)
    body = AESGCM(_hkdf(salt, key, b"Content-Encoding: aes128gcm\0", 16)).encrypt(_hkdf(salt, key, b"Content-Encoding: nonce\0", 12), text + b"\x02", None)
    return salt + struct.pack(">IB", 4096, len(me)) + me + body


def known_service(url: str) -> bool:
    p = urlsplit(url)
    host = p.hostname or ""
    return p.scheme == "https" and p.port in (None, 443) and not p.username and any(host == s or (s[0] == "." and host.endswith(s)) for s in SERVICES)


def words(msg: dict) -> tuple[str, dict] | None:
    """What a message on the open pages says as a notification: (kind, {"title", "body", "url"})."""
    kind, found = msg.get("type"), msg.get("found") or []
    if kind == "releases" and found:
        r = found[0]
        more = f" and {len(found) - 1} more" if len(found) > 1 else ""
        return "releases", {"title": f"New from {r['artist']}", "body": f"{r['title']}{more}", "url": f"#/album/{r['id']}" if len(found) == 1 else "#/new"}
    if kind == "concerts" and found:
        c, n = found[0], msg.get("count") or len(found)
        place = ", ".join(x for x in (c.get("venue"), c.get("city")) if x)
        return "concerts", {"title": f"{c.get('artist') or c.get('name') or 'A concert'} is playing near you", "body": place + (f" and {n - 1} more" if n > 1 else ""), "url": "#/concerts"}
    if kind == "podcasts" and msg.get("title"):
        n = msg.get("count") or 1
        return "podcasts", {"title": msg.get("show") or "New episode", "body": msg["title"] + (f" and {n - 1} more" if n > 1 else ""), "url": f"#/podcast/{msg['id']}" if n == 1 and msg.get("id") else "#/podcasts"}
    if kind == "friends" and msg.get("from"):
        return "messages", {"title": str(msg["from"]), "body": str(msg.get("text") or "Sent you something"), "url": "#/messages"}
    if kind == "friends" and (msg.get("asked") or msg.get("joined")):
        return "messages", {"title": f"{msg['asked']} wants to be friends" if msg.get("asked") else f"You and {msg['joined']} are friends now", "body": "", "url": "#/friends"}
    return None


class Push:
    def __init__(self, data_dir: Path, http: Callable, loop: Callable):
        self.path, self._http, self._loop = Path(data_dir) / "push.json", http, loop
        self._lock = threading.Lock()
        try:
            self.data = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("devices", [])

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data), "utf-8")
        os.replace(tmp, self.path)

    def _key(self):
        with self._lock:
            if not self.data.get("key"):
                self.data["key"] = b64(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, "big"))
                self._save()
        return ec.derive_private_key(int.from_bytes(unb64(self.data["key"]), "big"), ec.SECP256R1())

    @property
    def public(self) -> str:
        return b64(point(self._key().public_key()))

    # ---- who hears ----
    def add(self, profile: str, endpoint: str, p256dh: str, auth: str, name: str, what: list[str]) -> dict:
        if not known_service(endpoint):
            raise ValueError("This browser's notification service isn't one Pulsar knows")
        try:
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(p256dh))
            assert len(unb64(auth)) == 16
        except (ValueError, AssertionError):
            raise ValueError("This browser sent something Pulsar can't read")
        d = {"profile": profile, "endpoint": endpoint, "p256dh": p256dh, "auth": auth, "name": name[:60], "what": [k for k in KINDS if k in what], "at": time.time()}
        self.data["devices"] = [*(x for x in self.data["devices"] if x["endpoint"] != endpoint), d][-MOST:]
        self._save()
        return {"what": d["what"]}

    def remove(self, endpoint: str) -> None:
        self.data["devices"] = [x for x in self.data["devices"] if x["endpoint"] != endpoint]
        self._save()

    def get(self, endpoint: str) -> dict | None:
        return next((x for x in self.data["devices"] if x["endpoint"] == endpoint), None)

    # ---- telling them ----
    def event(self, profile: str, make: Callable[[], dict]) -> None:
        """Something happened for a profile. Called from wherever it happened, so it never waits."""
        if not any(d["profile"] == profile for d in self.data["devices"]):
            return
        said = words(make())
        if not said:
            return
        kind, note = said
        loop = self._loop()
        for d in self.data["devices"]:
            if loop and d["profile"] == profile and kind in d["what"]:
                asyncio.run_coroutine_threadsafe(self._quietly(d, {**note, "tag": kind if kind != "messages" else f"msg-{note['title']}"}), loop)

    async def _quietly(self, d: dict, note: dict) -> None:
        try:
            await self.send(d, note)
        except Exception as e:
            log.info("A notification didn't go out: %s", e)

    def _pass(self, endpoint: str) -> str:
        """Proof that it's the same Pulsar the device said yes to (VAPID)."""
        p = urlsplit(endpoint)
        part = lambda d: b64(json.dumps(d, separators=(",", ":")).encode())
        text = f"{part({'typ': 'JWT', 'alg': 'ES256'})}.{part({'aud': f'https://{p.netloc}', 'exp': int(time.time()) + 12 * 3600, 'sub': 'https://github.com/Muzell0/Pulsar'})}"
        r, s = decode_dss_signature(self._key().sign(text.encode(), ec.ECDSA(hashes.SHA256())))
        return f"vapid t={text}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={self.public}"

    async def send(self, d: dict, note: dict) -> None:
        text = json.dumps({**note, "title": note["title"][:120], "body": note["body"][:300]}).encode()
        try:
            r = await self._http().post(d["endpoint"], content=lock(text, unb64(d["p256dh"]), unb64(d["auth"])), timeout=15, follow_redirects=False,
                                        headers={"Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": "86400", "Urgency": "normal", "Authorization": self._pass(d["endpoint"])})
        except httpx.HTTPError as e:
            raise RuntimeError(f"no answer from {urlsplit(d['endpoint']).hostname}") from e
        if r.status_code in (404, 410):  # turned off on the device, or the app is gone
            self.remove(d["endpoint"])
            raise RuntimeError("That device doesn't take notifications anymore")
        if r.status_code >= 400:
            raise RuntimeError(f"The notification service answered {r.status_code}")
