"""How much memory Pulsar uses, and giving some of it back while its window is out of sight or a game is on.

Pulsar is two things to your computer: the program itself (it finds and serves the music) and the web
engine that draws the window, which runs in a few processes of its own. The second one is most of it, and
Task Manager may list it apart, so `used` adds them up instead of showing only the small number.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

log = logging.getLogger("pulsar.memory")
AWAY = 20.0  # seconds out of sight before it gives memory back: long enough for a quick look elsewhere


def family(pairs: list[tuple[int, int]], me: int) -> list[int]:
    """Every process started by `me`, and by those. pairs: (process, the one that started it)."""
    mine, more = {me}, True
    while more:
        new = {p for p, parent in pairs if parent in mine and p not in mine}
        more = bool(new)
        mine |= new
    return sorted(mine - {me})


def _linux(pid: int) -> float:
    try:  # each process's fair share, so what they have in common isn't counted twice
        return int(re.search(r"^Pss:\s+(\d+)", Path(f"/proc/{pid}/smaps_rollup").read_text(), re.M)[1]) / 1000
    except (OSError, TypeError):
        return 0.0


def _linux_pairs() -> list[tuple[int, int]]:
    out = []
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                out.append((int(p.name), int(re.search(r"^PPid:\s+(\d+)", (p / "status").read_text(), re.M)[1])))
            except (OSError, TypeError):
                pass
    return out


def _mac() -> dict[int, tuple[int, float]]:
    rows = subprocess.run(["ps", "-axo", "pid=,ppid=,rss="], capture_output=True, text=True, timeout=5).stdout.split("\n")
    return {int(a): (int(b), int(c) / 1000) for a, b, c in (r.split() for r in rows if len(r.split()) == 3)}


def _windows() -> tuple[list[tuple[int, int]], object]:
    import ctypes
    from ctypes import wintypes as w

    class Entry(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t), ("module", w.DWORD),
                    ("threads", w.DWORD), ("parent", w.DWORD), ("priority", w.LONG), ("flags", w.DWORD), ("exe", w.WCHAR * 260)]

    class Counters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS_EX2
        _fields_ = [("cb", w.DWORD), ("faults", w.DWORD), *((n, ctypes.c_size_t) for n in ("peak", "working", "a", "b", "c", "d", "page", "peakpage", "private", "ours")),
                    ("shared", ctypes.c_uint64)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = k.OpenProcess.restype = w.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(Entry)]
    k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k.CloseHandle.argtypes = [w.HANDLE]
    k.K32GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD]
    pairs, snap = [], k.CreateToolhelp32Snapshot(2, 0)
    e = Entry(size=ctypes.sizeof(Entry))
    more = k.Process32FirstW(snap, ctypes.byref(e))
    while more:
        pairs.append((e.pid, e.parent))
        more = k.Process32NextW(snap, ctypes.byref(e))
    k.CloseHandle(snap)

    def size(pid: int) -> float:
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return 0.0
        try:
            c = Counters()
            c.cb = ctypes.sizeof(c)
            if k.K32GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):  # the number Task Manager shows
                return c.ours / 1e6
            c.cb = Counters.ours.offset  # an older Windows doesn't know that one: everything it has in use
            return c.working / 1e6 if k.K32GetProcessMemoryInfo(h, ctypes.byref(c), c.cb) else 0.0
        finally:
            k.CloseHandle(h)
    return pairs, size


def used() -> dict | None:
    """{"program": MB, "window": MB, "total": MB}, or None where it can't be read."""
    me = os.getpid()
    try:
        if sys.platform == "win32":
            pairs, size = _windows()
        elif sys.platform.startswith("linux"):
            pairs, size = _linux_pairs(), _linux
        else:
            all_ = _mac()
            pairs, size = [(p, v[0]) for p, v in all_.items()], lambda pid: all_.get(pid, (0, 0.0))[1]
        mine, rest = size(me), sum(size(p) for p in family(pairs, me))
        return {"program": round(mine), "window": round(rest), "total": round(mine + rest)} if mine else None
    except Exception as e:
        log.debug("Couldn't read the memory use: %s", e)
        return None


class Rest:
    """Tells the web engine to hold on to less while nobody can see the window, or a game needs the room. The music, the timers and
    the page all keep going; pictures and caches come back when you open it again."""

    def __init__(self, less, wait: float = AWAY):
        self.less, self.wait = less, wait  # less(True) gives memory back, less(False) is normal again
        self.resting, self._timer, self._lock = False, None, threading.Lock()
        self._visible, self._game = True, False

    def seen(self, visible: bool | None = None, game: bool | None = None) -> None:
        with self._lock:
            self._visible = self._visible if visible is None else visible
            self._game = self._game if game is None else game
            visible = self._visible and not self._game
            if self._timer:
                self._timer.cancel()
                self._timer = None
            if not visible:
                self._timer = threading.Timer(self.wait, self._go)
                self._timer.daemon = True
                self._timer.start()
                return
            back, self.resting = self.resting, False
        if back:
            self._tell(False)

    def _go(self) -> None:
        with self._lock:
            if self._timer is None or self.resting:
                return
            self._timer, self.resting = None, True
        self._tell(True)

    def _tell(self, less: bool) -> None:
        try:
            self.less(less)
        except Exception as e:
            log.debug("The web engine keeps its memory: %s", e)


_rest: Rest | None = None


def game(on: bool) -> None:
    """A game started or ended (watch.py)."""
    if _rest:
        _rest.seen(game=on)


def look_after(window) -> None:
    """Windows: watches the window (from its own thread, once it's shown)."""
    from System import Action
    from Microsoft.Web.WebView2.Core import CoreWebView2MemoryUsageTargetLevel as Level

    form = window.native

    def less(on: bool) -> None:
        def go():
            form.webview.CoreWebView2.MemoryUsageTargetLevel = Level.Low if on else Level.Normal
        form.BeginInvoke(Action(go))

    global _rest
    rest = _rest = Rest(less)

    def changed(*_):
        rest.seen(bool(form.Visible) and str(form.WindowState) != "Minimized")
    form.VisibleChanged += changed
    form.Resize += changed
