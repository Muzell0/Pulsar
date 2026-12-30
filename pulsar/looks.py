"""The look gallery: whole looks people shared. The list is a file in Pulsar's repository, so a look added there
shows up in everyone's gallery without an update; the copy that came with Pulsar is used until then, and offline."""
from __future__ import annotations

import json
import time
from pathlib import Path

URL = "https://raw.githubusercontent.com/Muzell0/Pulsar/main/pulsar/web/looks.json"
OURS = Path(__file__).parent / "web" / "looks.json"
FRESH = 12 * 3600


def clean(raw) -> list[dict]:
    """The page checks every choice in a look (theme.js cleanLook); here only its shape and size."""
    out = []
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict) or not isinstance(x.get("name"), str):
            continue
        look = {"code": x["code"]} if isinstance(x.get("code"), str) and x["code"].startswith("pulsar-look:") else {"look": x["look"]} if isinstance(x.get("look"), dict) else None
        if look and len(json.dumps(look)) < 6000:
            out.append({"name": x["name"][:60], "by": str(x.get("by") or "")[:40], **look})
    return out[:500]


class Looks:
    def __init__(self, st):
        self.st = st
        self.got: list[dict] = []
        self.at = 0.0

    async def all(self) -> list[dict]:
        if time.time() - self.at > FRESH:
            self.at = time.time()  # one try every so often, also when it fails
            try:
                r = await self.st.http.get(URL, timeout=6)
                self.got = clean(r.json()) if r.status_code == 200 else self.got
            except Exception:
                pass
        return self.got or clean(json.loads(OURS.read_text(encoding="utf-8")))
