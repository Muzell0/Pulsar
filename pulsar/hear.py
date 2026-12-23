"""What song is this? The phone turns a few seconds of sound into a fingerprint (web/js/fingerprint.js), and
Shazam's own service says which song it is. The sound itself never leaves the phone.

Shazam has no official way in for small apps, so this can stop working when they change something.
"""
from __future__ import annotations

import re
import time
import uuid

import httpx

URL = "https://amp.shazam.com/discovery/v5/en-US/US/iphone/-/tag/{}/{}"
PARAMS = {"sync": "true", "webv3": "true", "sampling": "true", "connected": "", "shazamapiversion": "v3", "sharehub": "true", "hubv5minorversion": "v5.1", "hidelb": "true", "video": "v3"}
HEAD = {"X-Shazam-Platform": "IPHONE", "X-Shazam-AppVersion": "14.1.0", "Accept": "*/*", "Accept-Language": "en-US", "User-Agent": "Shazam/3685 CFNetwork/1197 Darwin/20.0.0"}
PRINT = re.compile(r"data:audio/vnd\.shazam\.sig;base64,[A-Za-z0-9+/=]{64,60000}")


class HearError(Exception):
    pass


async def ask(http: httpx.AsyncClient, print_: str, ms: int) -> dict | None:
    """{"title", "artist", "album", "cover"} of what was playing, or None."""
    if not PRINT.fullmatch(print_):
        raise HearError("That isn't a fingerprint of a sound")
    body = {"timezone": "Etc/UTC", "signature": {"uri": print_, "samplems": ms}, "timestamp": int(time.time() * 1000), "context": {}, "geolocation": {}}
    try:
        r = await http.post(URL.format(str(uuid.uuid4()).upper(), str(uuid.uuid4()).upper()), params=PARAMS, headers=HEAD, json=body, timeout=12)
        d = r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        d = None
    if not isinstance(d, dict):
        raise HearError("The song finder isn't answering right now. Try again in a minute.")
    t = d.get("track") or {}
    if not t.get("title"):
        return None
    facts = [m for s in t.get("sections") or [] for m in s.get("metadata") or []]
    return {"title": str(t["title"])[:200], "artist": str(t.get("subtitle") or "")[:200], "album": next((str(m.get("text"))[:200] for m in facts if m.get("title") == "Album"), None),
            "cover": next((v for k in ("coverarthq", "coverart") if str(v := (t.get("images") or {}).get(k) or "").startswith("https://")), None)}
