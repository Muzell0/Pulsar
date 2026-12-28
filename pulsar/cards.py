"""Tap a card, hear an album: cards to print, each with a cover and a code. A phone's camera reads the code (or taps
an NFC tag with the same address) and the album plays in the room. A card's code only plays that one thing: it opens
nothing else in Pulsar, so guests and kids can use them too."""
from __future__ import annotations

import secrets
import time

from . import shape
from .models import Track

MOST = 200


class CardError(Exception):
    pass


def code_path(text: str) -> dict:
    """A QR code as one SVG path: {"size", "d"}."""
    import qrcode
    q = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M)
    q.add_data(text)
    q.make(fit=True)
    d = []
    for y, row in enumerate(q.modules):
        x = 0
        while x < len(row):
            n = 0
            while x + n < len(row) and row[x + n]:
                n += 1
            if n:
                d.append(f"M{x} {y}h{n}v1h-{n}z")
            x += n or 1
    return {"size": len(q.modules), "d": "".join(d)}


class Cards:
    def __init__(self, st):
        self.st = st

    def all(self) -> dict[str, dict]:
        return self.st.past.get("cards", {})

    def add(self, kind: str, id: str, title: str, sub: str = "", cover: str | None = None) -> dict:
        have = self.all()
        for code, c in have.items():
            if (c["kind"], c["id"]) == (kind, id):
                return {"code": code, **c}
        if len(have) >= MOST:
            raise CardError(f"{MOST} cards is the most. Take a few away first.")
        code = secrets.token_urlsafe(7)
        have[code] = {"kind": kind, "id": id, "title": title, "sub": sub, "cover": cover, "at": time.time()}
        self.st.past.put("cards", have)
        return {"code": code, **have[code]}

    def drop(self, code: str) -> dict | None:
        have = self.all()
        gone = have.pop(code, None)
        self.st.past.put("cards", have)
        return gone

    def put_back(self, code: str, card: dict) -> None:
        self.st.past.put("cards", {**self.all(), code: card})

    async def tap(self, code: str) -> dict:
        """The card was scanned. The same card again pauses, and once more goes on."""
        c = self.all().get(code)
        if not c:
            raise CardError("This card isn't in Pulsar anymore")
        p, href = self.st.player, f"#/{c['kind']}/{c['id']}" if c["kind"] != "liked" else "#/liked"
        what = {"title": c["title"], "sub": c["sub"], "cover": c["cover"]}
        if p.current and p._source and (p._source[0] or {}).get("card") == code:
            if p.playing:
                p.pause()
                return {**what, "playing": False, "text": "Paused. Scan it again to go on."}
            p.resume(None)
            return {**what, "playing": True, "text": "Playing again"}
        if c["kind"] == "album":
            tracks = (await self.st.youtube.album(c["id"]))["tracks"]
        elif c["kind"] == "liked":
            tracks = self.st.db.likes()
        else:
            tracks = (shape.whole(self.st.db, c["id"]) or {}).get("tracks", [])
        tracks = [t if isinstance(t, Track) else Track(**t) for t in tracks]
        if not tracks:
            raise CardError(f"There's nothing in {c['title']} to play")
        p.play(tracks, 0 if c["kind"] == "album" else None, None, False if c["kind"] == "album" else True, {"href": href, "title": c["title"], "kind": "Album" if c["kind"] == "album" else "Playlist", "card": code})
        if not p.playing:
            return {**what, "playing": False, "text": "It's ready, but nothing can play sound right now. Open Pulsar on the PC."}
        return {**what, "playing": True, "text": "Playing now"}
