"""The YouTube light: green while songs start normally, amber when something is off, red when they don't.
It's also amber while backups don't work.

It goes by how the last songs really went, so it can turn amber before you notice anything.
"""
from __future__ import annotations

import time
from collections import deque

LOOK = 12
HOURS = 6
# yt-dlp says these when YouTube starts changing something it still gets around for now
OMENS = ("nsig", "sabr", "po token", "challenge", "signature", "some formats may be missing", "javascript runtime")
BOT = ("not a bot", "sign in to confirm", "cookies")


class Health:
    def __init__(self, on_change=None, clock=time.time):
        self.clock = clock
        self.on_change = on_change
        self.seen: deque = deque(maxlen=LOOK)  # (time, how it went, what was said)
        self.fallback = lambda: False  # playing through downloads right now?
        self.waiting = lambda: None    # a helper version that's ready for the next start
        self.backup = lambda: None     # {"at", "text"} when the last backup didn't work
        self._said = "ok"

    def note(self, how: str, words: str = "") -> None:
        """how: "ok", "odd" (it worked, with a warning) or "bad"."""
        self.seen.append((self.clock(), how, words))
        now = self._youtube()["light"]
        if now != self._said:
            self._said = now
            if self.on_change:
                self.on_change()

    def heard(self, warnings: list[str]) -> None:
        """A song unlocked; these are the warnings that came with it."""
        text = " ".join(warnings).lower()
        self.note("odd" if any(o in text for o in OMENS) else "ok", text[:300])

    def light(self) -> dict:
        h = self._youtube()
        if h["light"] == "ok" and (e := self.backup()):
            return {"light": "amber", "title": "Your library isn't being backed up", "fix": "backup", "text": e["text"]}
        return h

    def _youtube(self) -> dict:
        recent = [s for s in self.seen if s[0] > self.clock() - HOURS * 3600]
        last = [s[1] for s in recent]
        words = " ".join(s[2] for s in recent if s[1] == "bad").lower()
        ready = self.waiting()
        fix = "restart" if ready else "helpers"
        if last[-3:] == ["bad"] * 3:
            if any(b in words for b in BOT):
                return {"light": "red", "title": "YouTube wants you to sign in", "fix": "signin",
                        "text": "It's asking this connection to prove it's not a bot. Sign in to YouTube in Settings and songs play again."}
            return {"light": "red", "title": "Songs from YouTube aren't starting", "fix": fix,
                    "text": f"yt-dlp {ready} is ready and usually fixes this. Restart Pulsar to use it." if ready else
                            "YouTube probably changed something. Update the YouTube helpers, then restart Pulsar."}
        if last[-6:].count("bad") >= 2:
            return {"light": "amber", "title": "Some YouTube songs aren't starting", "fix": fix,
                    "text": "If it keeps going, update the YouTube helpers." if not ready else f"yt-dlp {ready} is ready. Restart Pulsar to use it."}
        if last[-6:].count("odd") >= 3:
            return {"light": "amber", "title": "YouTube is changing something", "fix": fix,
                    "text": "Songs still play, but the helpers are warning about it. Updating them now avoids trouble later."}
        if self.fallback():
            return {"light": "amber", "title": "Songs take a second longer to start", "fix": fix,
                    "text": "YouTube is refusing direct streams on this connection, so Pulsar downloads each song as it plays. Nothing you need to do."}
        return {"light": "ok", "title": "YouTube is working", "text": "", "fix": None}
