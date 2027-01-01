"""Where Pulsar's windows are: the size and place you left them in, and that they're never off the screen.

Everything here counts in the screen's real pixels. pywebview counts in pixels of a 100% screen and multiplies
them by the scale of whichever screen it thinks of, which puts a window beside the screen at 125% or 150%.
"""
from __future__ import annotations

import ctypes
import logging
import os
import threading

log = logging.getLogger("pulsar.frame")

SEEN = (120, 40)  # this much of a window has to be on a screen for it to count as being there
KEEP_SIZE, KEEP_ORDER, NO_FOCUS = 0x1, 0x4, 0x10
ON_TOP = -1
Box = tuple[int, int, int, int]  # left, top, right, bottom


def within(what, *args, wait: float = 5):
    """Ask the window something, and stop waiting when it doesn't answer: a page that crashed never does."""
    got: dict = {}

    def run():
        try:
            got["is"] = what(*args)
        except Exception as e:
            got["error"] = e
    t = threading.Thread(target=run, name="pulsar-window", daemon=True)
    t.start()
    t.join(wait)
    if t.is_alive():
        raise TimeoutError("The window doesn't answer")
    if "error" in got:
        raise got["error"]
    return got["is"]


def _shared(a: Box, b: Box) -> tuple[int, int]:
    return max(0, min(a[2], b[2]) - max(a[0], b[0])), max(0, min(a[3], b[3]) - max(a[1], b[1]))


def fit(box: Box, screens: list[dict]) -> Box | None:
    """The box on today's screens: as it was when it's still there, moved and shrunk when it hangs over the edge,
    None when that screen is gone."""
    best = max(screens, key=lambda s: _shared(box, s["work"])[0] * _shared(box, s["work"])[1], default=None)
    if not best or any(has < need for has, need in zip(_shared(box, best["work"]), SEEN)):
        return None
    left, top, right, bottom = best["work"]
    wide, tall = min(box[2] - box[0], right - left), min(box[3] - box[1], bottom - top)
    x, y = min(max(box[0], left), right - wide), min(max(box[1], top), bottom - tall)
    return x, y, x + wide, y + tall


def spot(name: str, size: tuple[int, int], saved, screens: list[dict], scale: float = 1) -> tuple[int, int] | None:
    """Where the little lyrics go: where you left them, or at the bottom of your main screen."""
    if not screens:
        return None
    if isinstance(saved, list) and len(saved) == 2 and all(isinstance(n, int) for n in saved):
        whole = [{"work": s["whole"]} for s in screens]  # over the taskbar is fine for these
        if at := fit((saved[0], saved[1], saved[0] + size[0], saved[1] + size[1]), whole):
            return at[:2]
    main = next((s for s in screens if s["main"]), screens[0])
    if name == "taskbar":
        return main["whole"][0] + int(8 * scale), main["whole"][3] - size[1]
    left, _, right, bottom = main["work"]
    return left + (right - left - size[0]) // 2, bottom - size[1] - int(40 * scale)


# ---- Windows ----
def screens() -> list[dict]:
    """[{"whole": box, "work": the part without the taskbar, "main": bool}]"""
    from ctypes import wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("whole", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]
    found, user = [], ctypes.WinDLL("user32")
    each = ctypes.WINFUNCTYPE(w.BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t)
    user.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(Info)]
    user.EnumDisplayMonitors.argtypes = [ctypes.c_void_p, ctypes.c_void_p, each, ctypes.c_ssize_t]

    def one(monitor, *_):
        i = Info(size=ctypes.sizeof(Info))
        if user.GetMonitorInfoW(monitor, ctypes.byref(i)):
            found.append({"whole": _edges(i.whole), "work": _edges(i.work), "main": bool(i.flags & 1)})
        return True
    user.EnumDisplayMonitors(None, None, each(one), 0)
    return found


def _edges(r) -> Box:
    return r.left, r.top, r.right, r.bottom


def _user():
    from ctypes import wintypes as w
    user = ctypes.WinDLL("user32")
    user.SetWindowPos.argtypes = [w.HWND, w.HWND] + [ctypes.c_int] * 4 + [w.UINT]
    user.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
    for name in ("IsIconic", "GetDpiForWindow"):
        getattr(user, name).argtypes = [w.HWND]
    user.ShowWindowAsync.argtypes = [w.HWND, ctypes.c_int]
    return user


def handle(window) -> int:
    return int(window.native.Handle.ToInt64())


def box_of(window) -> Box:
    from ctypes import wintypes as w
    r = w.RECT()
    _user().GetWindowRect(handle(window), ctypes.byref(r))
    return _edges(r)


def put(window, name: str, saved) -> None:
    """One of the little windows, in its place."""
    user, (left, top, right, bottom) = _user(), box_of(window)
    at = spot(name, (right - left, bottom - top), saved, screens(), user.GetDpiForWindow(handle(window)) / 96)
    if at:
        user.SetWindowPos(handle(window), None, *at, 0, 0, KEEP_SIZE | KEEP_ORDER | NO_FOCUS)


def stay_on_top(window, hidden: bool) -> None:
    """Back over the taskbar, or out of the way."""
    user, h = _user(), handle(window)
    user.ShowWindowAsync(h, 0 if hidden else 4)  # SW_HIDE, SW_SHOWNOACTIVATE
    if not hidden:
        user.SetWindowPos(h, ON_TOP, 0, 0, 0, 0, 0x2 | KEEP_SIZE | NO_FOCUS)


def forward(window) -> None:
    """Bring a window to the front. Only a minimized one is restored: a maximized one stays as big as it was."""
    window.show()
    if os.name != "nt":
        return window.restore()
    user, h = _user(), handle(window)
    if user.IsIconic(h):
        user.ShowWindowAsync(h, 9)  # SW_RESTORE, which also makes it maximized again when it was


def read(window) -> dict | None:
    """{"at": box, "max": whether it's maximized}, on the window's own thread."""
    form = window.native
    how = str(form.WindowState)
    r = form.Bounds if how == "Normal" else form.RestoreBounds
    return {"at": [r.Left, r.Top, r.Right, r.Bottom], "max": how == "Maximized"} if r.Width > 0 and r.Height > 0 else None


def place(window, saved) -> None:
    """Before the window shows, on its own thread: the size, place and maximized state it was closed with."""
    from System.Drawing import Rectangle  # pythonnet, which pywebview uses on Windows
    from System.Windows.Forms import FormStartPosition, FormWindowState
    at = saved.get("at") if isinstance(saved, dict) else None
    if not (isinstance(at, list) and len(at) == 4 and all(isinstance(n, int) for n in at)):
        return
    form, box = window.native, fit(tuple(at), screens())
    if box:
        form.StartPosition = FormStartPosition.Manual
        form.Bounds = Rectangle(box[0], box[1], box[2] - box[0], box[3] - box[1])
    if saved.get("max"):
        form.WindowState = FormWindowState.Maximized
