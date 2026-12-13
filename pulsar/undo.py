"""Undo for the little "Removed from ..." messages.

When something reversible happens (a song taken out of the queue or a playlist,
a song unliked, the queue cleared), the route files a way to put it back here
and hands the app a token. Pressing Undo sends the token back. Tokens are kept
for a few minutes and only the most recent ones are remembered.
"""
from __future__ import annotations

import secrets
import time
from collections import OrderedDict
from typing import Any, Callable

KEEP = 50          # how many undos are remembered at once
LIFETIME = 300.0   # seconds an Undo button keeps working (the message is gone long before)


class UndoBook:
    def __init__(self, keep: int = KEEP, lifetime: float = LIFETIME, clock: Callable[[], float] = time.time):
        self.keep = keep
        self.lifetime = lifetime
        self.clock = clock
        self._items: OrderedDict[str, tuple[float, Callable[[], Any]]] = OrderedDict()

    def add(self, restore: Callable[[], Any]) -> str:
        """File a way to put something back. Returns the token for the Undo button."""
        self._prune()
        token = secrets.token_urlsafe(9)
        self._items[token] = (self.clock(), restore)
        while len(self._items) > self.keep:
            self._items.popitem(last=False)
        return token

    def run(self, token: str) -> Any:
        """Put it back. Each token works once. KeyError when it's unknown or too old."""
        self._prune()
        item = self._items.pop(token, None)
        if item is None:
            raise KeyError("That can't be undone anymore")
        return item[1]()

    def _prune(self) -> None:
        cutoff = self.clock() - self.lifetime
        for token in [t for t, (at, _) in self._items.items() if at < cutoff]:
            del self._items[token]
