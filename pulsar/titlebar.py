"""Windows: Pulsar's own top bar in place of the normal title bar, like Spotify's.

It stays an ordinary window (snapping, shadow, resizing, Win+arrows, the taskbar's animations): only the
strip with the title is handed to the page, by answering WM_NCCALCSIZE. The page draws the minimize,
maximize and close buttons and asks for what they do through WindowApi.

The title bar is only given up while the page on screen really has those buttons. An error page, or an
older Pulsar on your main PC, gets the normal one back, so there's always a way to close the window.
"""
from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes as w
from typing import Callable

from .frame import within

log = logging.getLogger("pulsar.titlebar")

WM_NCCALCSIZE, WM_NCDESTROY, WM_NCLBUTTONDOWN, WM_SYSCOMMAND, WM_CLOSE = 0x83, 0x82, 0xA1, 0x112, 0x10
WM_GRAB, WM_FRAME = 0x8000 + 0x51, 0x8000 + 0x52
WM_QUERYENDSESSION, WM_ENDSESSION = 0x11, 0x16
SC_MINIMIZE, SC_MAXIMIZE, SC_RESTORE = 0xF020, 0xF030, 0xF120
HTCAPTION, HTTOP = 2, 12
SM_CYSIZEFRAME, SM_CXPADDEDBORDER = 33, 92
SWP_FRAMECHANGED = 0x20 | 0x1 | 0x2 | 0x4 | 0x10  # and don't move, resize, reorder or activate

HAS_BUTTONS = "!!document.getElementById('win-buttons')"
SHOW_BUTTONS = "document.documentElement.toggleAttribute('data-frameless', %s)"


class _Margins(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int), ("top", ctypes.c_int), ("bottom", ctypes.c_int)]


class TitleBar:
    def __init__(self):
        self.hwnd = None
        self.hidden = False
        self.ending: Callable[[], None] | None = None  # Windows is shutting down, now: there are about five seconds
        self._user, self._com = ctypes.WinDLL("user32"), ctypes.WinDLL("comctl32")
        proc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t, ctypes.c_size_t, ctypes.c_size_t)
        self._proc = proc(self._message)  # kept here: Windows calls it for as long as the window lives
        self._com.SetWindowSubclass.argtypes = [w.HWND, proc, ctypes.c_size_t, ctypes.c_size_t]
        self._com.RemoveWindowSubclass.argtypes = [w.HWND, proc, ctypes.c_size_t]
        self._com.DefSubclassProc.argtypes = [w.HWND, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        self._com.DefSubclassProc.restype = ctypes.c_ssize_t
        for name in ("PostMessageW", "SendMessageW"):
            getattr(self._user, name).argtypes = [w.HWND, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        self._user.SetWindowPos.argtypes = [w.HWND, w.HWND] + [ctypes.c_int] * 4 + [w.UINT]
        self._user.IsZoomed.argtypes = [w.HWND]
        self._user.GetDpiForWindow.argtypes = [w.HWND]

    def attach(self, hwnd: int) -> None:
        """On the window's own thread."""
        if hwnd != self.hwnd and self._com.SetWindowSubclass(hwnd, self._proc, 2, 0):
            self.hwnd = hwnd

    def hide(self, yes: bool) -> None:
        """From any thread: give the title bar's place to the page, or put it back."""
        self._post(WM_FRAME, int(yes))

    def grab(self, edge: int = HTCAPTION) -> None:
        """The mouse went down on the page's top bar: Windows moves (or resizes) the window from here."""
        self._post(WM_GRAB, edge)

    def command(self, what: int) -> None:
        self._post(WM_SYSCOMMAND, what)

    def close(self) -> None:
        self._post(WM_CLOSE)

    def toggle_size(self) -> None:
        if self.hwnd:
            self.command(SC_RESTORE if self._user.IsZoomed(self.hwnd) else SC_MAXIMIZE)

    def _post(self, msg: int, value: int = 0) -> None:
        if self.hwnd:
            self._user.PostMessageW(self.hwnd, msg, value, 0)

    def _message(self, hwnd, msg, wparam, lparam, _id, _data):
        try:
            if msg == WM_NCCALCSIZE and wparam and self.hidden:
                inside = ctypes.cast(lparam, ctypes.POINTER(w.RECT)).contents  # comes in as the whole window
                top = inside.top
                result = self._com.DefSubclassProc(hwnd, msg, wparam, lparam)  # sides and bottom as usual
                inside.top = top
                if self._user.IsZoomed(hwnd):  # a maximized window hangs over the edge of the screen
                    dpi = self._user.GetDpiForWindow(hwnd)
                    inside.top += self._user.GetSystemMetricsForDpi(SM_CYSIZEFRAME, dpi) + self._user.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi)
                return result
            if msg == WM_FRAME:
                if self.hidden != bool(wparam):
                    self.hidden = bool(wparam)
                    # A sliver of real frame at the top keeps the shadow and the rounded corners.
                    ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(w.HWND(hwnd), ctypes.byref(_Margins(0, 0, int(self.hidden), 0)))
                    self._user.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAMECHANGED)
                return 0
            if msg == WM_GRAB:
                at = w.POINT()
                self._user.GetCursorPos(ctypes.byref(at))
                self._user.ReleaseCapture()
                self._user.SendMessageW(hwnd, WM_NCLBUTTONDOWN, wparam, (at.y & 0xFFFF) << 16 | (at.x & 0xFFFF))
                return 0
            if msg == WM_QUERYENDSESSION:
                return 1  # closing the window only hides it, and that must never keep the PC from shutting down
            if msg == WM_ENDSESSION:
                if wparam and self.ending:  # 0: another program stopped the shutdown
                    self.ending()
                return 0
            if msg == WM_NCDESTROY:
                self._com.RemoveWindowSubclass(hwnd, self._proc, 2)
                self.hwnd = None
        except Exception:
            log.exception("Title bar")
        return self._com.DefSubclassProc(hwnd, msg, wparam, lparam)


class WindowApi:
    """What the page can ask of its window (window.pywebview.api). Nothing here can do more than the
    three buttons and the title bar of any window."""

    def __init__(self):
        self._bar: TitleBar | None = None

    def minimize(self):
        if self._bar:
            self._bar.command(SC_MINIMIZE)

    def maximize(self):
        if self._bar:
            self._bar.toggle_size()

    def close(self):
        if self._bar:
            self._bar.close()

    def drag(self):
        if self._bar:
            self._bar.grab()

    def resize_top(self):
        if self._bar:
            self._bar.grab(HTTOP)


def fit(window, bar: TitleBar) -> None:
    """After every page load: hide the title bar only if this page has its own buttons."""
    try:
        has = within(window.evaluate_js, HAS_BUTTONS) is True
        bar.hide(has)
        if has:
            within(window.evaluate_js, SHOW_BUTTONS % "true")
    except Exception as e:
        bar.hide(False)
        log.info("Kept the normal title bar: %s", e)
