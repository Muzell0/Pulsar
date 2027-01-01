"""Windows: when the web engine that draws Pulsar's window crashes, it's written down and the window comes back.

The engine (WebView2) runs in programs of its own. When the one with the page dies, loading the page again is
enough. When all of it dies, the window can't be used anymore and Pulsar opens itself again.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

log = logging.getLogger("pulsar.webengine")

MOST, WITHIN = 3, 5 * 60  # more often than this it isn't a hiccup, and trying again would never end
PAGE, ALL, STUCK = "RenderProcessExited", "BrowserProcessExited", "RenderProcessUnresponsive"


class Mender:
    """What to do about each crash. `before`: when it was mended earlier, also by a Pulsar that restarted for it."""

    def __init__(self, note: Callable, reload: Callable, restart: Callable, before: list | None = None, keep: Callable = lambda times: None, clock=time.time):
        self.note, self.reload, self.restart, self.keep, self.clock = note, reload, restart, keep, clock
        self.times = [t for t in before or [] if isinstance(t, (int, float))]
        self._stuck = 0.0

    def failed(self, kind: str, reason: str = "", code: int = 0) -> str:
        """-> "reload", "restart", "gave up", or "" when the engine sorts it out by itself."""
        now = self.clock()
        if kind == STUCK:  # said again every few seconds for as long as it lasts
            if now - self._stuck > WITHIN:
                self.note("crash", "The page in Pulsar's window stopped answering", "warn", kind=kind, reason=reason)
            self._stuck = now
            return ""
        if kind not in (PAGE, ALL):
            self.note("crash", "A part of the web engine stopped and was started again", "warn", kind=kind, reason=reason, code=code)
            return ""
        self.times = [t for t in self.times if now - t < WITHIN]
        do = "gave up" if len(self.times) >= MOST else "reload" if kind == PAGE else "restart"
        self.note("crash", "The web engine crashed" + (", again and again" if do == "gave up" else ""), "error", kind=kind, reason=reason, code=code, then=do)
        if do == "gave up":
            return do
        self.times.append(now)
        self.keep(self.times)
        (self.reload if do == "reload" else self.restart)()
        return do


def look_after(window, mender: Mender, closing: threading.Event) -> None:
    """On the window's own thread, once its page has loaded."""
    def failed(_, args):
        if closing.is_set():
            return
        facts = {}
        for name in ("ProcessFailedKind", "Reason", "ExitCode"):  # an older engine doesn't know them all
            try:
                facts[name] = getattr(args, name)
            except Exception:
                pass
        kind, reason, code = str(facts.get("ProcessFailedKind", "")), str(facts.get("Reason", "")), int(facts.get("ExitCode") or 0)
        # Not from in here: the engine is waiting for this to return.
        threading.Thread(target=mender.failed, args=(kind, reason, code), name="pulsar-mender", daemon=True).start()
    window.native.webview.CoreWebView2.ProcessFailed += failed
