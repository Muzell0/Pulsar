"""Windows: the buttons under Pulsar's picture when you point at it in the taskbar.

Previous, play or pause, next, and repeat on the right. Windows calls it a thumbnail toolbar
(ITaskbarList3). It belongs to the window's own thread, so everything that touches it runs inside the
window's message handler; other threads only post it a message.
"""
from __future__ import annotations

import ctypes
import io
import logging
import threading
import time
from ctypes import wintypes as w
from typing import Callable

log = logging.getLogger("pulsar.taskbar")

PREVIOUS, TOGGLE, NEXT, REPEAT = range(4)
NEXT_REPEAT = {"off": "all", "all": "one", "one": "off"}  # like the button in the app
GREEN = (30, 215, 96, 255)

WM_COMMAND, WM_SETTINGCHANGE, WM_NCDESTROY, WM_REFRESH = 0x111, 0x1A, 0x82, 0x8000 + 0x50
THBN_CLICKED = 0x1800
THB_ICON, THB_TOOLTIP, THB_FLAGS = 0x2, 0x4, 0x8
THBF_DISABLED = 0x1


def looks(state: dict) -> list[tuple[str, str, bool, bool]]:
    """For each button: its drawing, what it says, whether it works now, and whether it's lit."""
    some, repeat = bool(state.get("current")), state.get("repeat", "off")
    return [("previous", "Previous", some, False),
            ("pause", "Pause", some, False) if state.get("playing") else ("play", "Play", some, False),
            ("next", "Next", some, False),
            ("repeat_one" if repeat == "one" else "repeat",
             {"off": "Repeat is off", "all": "Repeating the queue", "one": "Repeating this song"}.get(repeat, "Repeat"), True, repeat != "off")]


def draw(name: str, size: int, color: tuple) -> bytes:
    """One icon as a PNG. Drawn big and shrunk, so it's smooth at every screen scale."""
    from PIL import Image, ImageDraw
    n = 256
    im = Image.new("RGBA", (n, n), color[:3] + (0,))
    d = ImageDraw.Draw(im)
    if name == "play":
        d.polygon([(70, 34), (70, 222), (222, 128)], fill=color)
    elif name == "pause":
        d.rounded_rectangle((58, 36, 108, 220), 10, fill=color)
        d.rounded_rectangle((148, 36, 198, 220), 10, fill=color)
    elif name == "next":
        d.polygon([(44, 44), (44, 212), (178, 128)], fill=color)
        d.rounded_rectangle((180, 44, 212, 212), 8, fill=color)
    elif name == "previous":
        d.polygon([(212, 44), (212, 212), (78, 128)], fill=color)
        d.rounded_rectangle((44, 44, 76, 212), 8, fill=color)
    else:  # two arrows chasing each other
        d.line([(34, 134), (34, 104), (62, 76), (186, 76)], fill=color, width=24, joint="curve")
        d.polygon([(176, 30), (176, 122), (236, 76)], fill=color)
        d.line([(222, 122), (222, 152), (194, 180), (70, 180)], fill=color, width=24, joint="curve")
        d.polygon([(80, 134), (80, 226), (20, 180)], fill=color)
        if name == "repeat_one":
            d.rectangle((150, 123, 255, 255), fill=(0, 0, 0, 0))
            d.line([(178, 160), (202, 144), (202, 224)], fill=color, width=24, joint="curve")
    out = io.BytesIO()
    im.resize((size, size), Image.LANCZOS).save(out, "PNG")
    return out.getvalue()


class _Button(ctypes.Structure):  # THUMBBUTTON
    _fields_ = [("mask", w.DWORD), ("id", w.UINT), ("bitmap", w.UINT), ("icon", w.HICON), ("tip", w.WCHAR * 260), ("flags", w.DWORD)]


class _GUID(ctypes.Structure):
    _fields_ = [("a", w.DWORD), ("b", w.WORD), ("c", w.WORD), ("d", ctypes.c_ubyte * 8)]


def _guid(text: str) -> _GUID:
    import uuid
    return _GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


class Buttons:
    """The buttons on one window. attach() must run on the window's own thread."""

    def __init__(self, on_click: Callable[[int], None]):
        self.on_click = on_click
        self.state: dict = {}
        self.hwnd = None
        self.added = False
        self.result: int | None = None   # what Windows said to the last call (0 is fine)
        self._icons: dict[tuple, int] = {}
        self._list = None
        self._user, self._com = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("comctl32")
        proc = self._proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t, ctypes.c_size_t, ctypes.c_size_t)
        self._proc = proc(self._message)  # kept here: Windows calls it for as long as the window lives
        self._com.SetWindowSubclass.argtypes = [w.HWND, proc, ctypes.c_size_t, ctypes.c_size_t]
        self._com.RemoveWindowSubclass.argtypes = [w.HWND, proc, ctypes.c_size_t]
        self._com.DefSubclassProc.argtypes = [w.HWND, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        self._com.DefSubclassProc.restype = ctypes.c_ssize_t
        self._user.PostMessageW.argtypes = [w.HWND, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        self._user.RegisterWindowMessageW.argtypes = [w.LPCWSTR]
        self._user.CreateIconFromResourceEx.argtypes = [ctypes.c_char_p, w.DWORD, w.BOOL, w.DWORD, ctypes.c_int, ctypes.c_int, w.UINT]
        self._user.CreateIconFromResourceEx.restype = w.HICON
        self._created = self._user.RegisterWindowMessageW("TaskbarButtonCreated")

    def attach(self, hwnd: int) -> None:
        if hwnd == self.hwnd:
            return
        self.hwnd, self.added = hwnd, False
        if not self._com.SetWindowSubclass(hwnd, self._proc, 1, 0):
            raise OSError("Windows didn't let Pulsar listen to its window")
        self._show()  # the taskbar button may be there already; if not, Windows says when it is

    def update(self, state: dict) -> None:
        """From any thread."""
        self.state = state
        if self.hwnd:
            self._user.PostMessageW(self.hwnd, WM_REFRESH, 0, 0)

    def _message(self, hwnd, msg, wparam, lparam, _id, _data):
        try:
            if msg == self._created:  # also after the window was hidden, or Explorer restarted
                self.added = False
                self._show()
            elif msg == WM_REFRESH:
                self._show()
            elif msg == WM_SETTINGCHANGE and self.added:  # light or dark may have changed
                self._show()
            elif msg == WM_COMMAND and (wparam >> 16) & 0xFFFF == THBN_CLICKED:
                self.on_click(wparam & 0xFFFF)
                return 0
            elif msg == WM_NCDESTROY:
                self._com.RemoveWindowSubclass(hwnd, self._proc, 1)
                if hwnd == self.hwnd:
                    self.hwnd, self.added = None, False
        except Exception:
            log.exception("Taskbar buttons")
        return self._com.DefSubclassProc(hwnd, msg, wparam, lparam)

    def _call(self, slot: int, *args) -> int:
        """Call one method of ITaskbarList3 by its place in the interface."""
        table = ctypes.cast(self._list, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        kinds = [ctypes.c_void_p if isinstance(a, (ctypes.Array, type(None))) else type(a) for a in args]
        fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *kinds)(table[slot])
        return fn(self._list, *[ctypes.addressof(a) if isinstance(a, ctypes.Array) else a for a in args])

    def _show(self) -> None:
        if self._list is None:
            ole, found = ctypes.WinDLL("ole32"), ctypes.c_void_p()
            ole.CoInitializeEx(None, 2)  # the window's thread; does nothing when it's set up already
            hr = ole.CoCreateInstance(ctypes.byref(_guid("56FDF344-FD6D-11d0-958A-006097C9A090")), None, 1,
                                      ctypes.byref(_guid("ea1afb91-9e28-4b86-90e9-9e9f8a5eefaf")), ctypes.byref(found))
            if hr or not found.value:
                raise OSError(f"No taskbar to talk to ({hr & 0xFFFFFFFF:#x})")
            self._list = found
            self._call(3)  # HrInit
        ink = (32, 32, 32, 255) if _light_taskbar() else (255, 255, 255, 255)
        row = (_Button * 4)()
        for i, (name, tip, works, lit) in enumerate(looks(self.state)):
            b = row[i]
            b.mask, b.id, b.tip = THB_ICON | THB_TOOLTIP | THB_FLAGS, i, tip
            b.icon = self._icon(name, GREEN if lit else ink)
            b.flags = 0 if works else THBF_DISABLED
        # 15 is ThumbBarAddButtons (once for each taskbar button), 16 is ThumbBarUpdateButtons
        self.result = self._call(16 if self.added else 15, w.HWND(self.hwnd), w.UINT(4), row)
        if self.result == 0:
            self.added = True

    def _icon(self, name: str, color: tuple) -> int:
        if (name, color) not in self._icons:
            size = self._user.GetSystemMetrics(49) or 16  # SM_CXSMICON: bigger on a sharper screen
            png = draw(name, size, color)
            self._icons[name, color] = self._user.CreateIconFromResourceEx(png, len(png), True, 0x30000, size, size, 0)
        return self._icons[name, color]


def _light_taskbar() -> bool:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "SystemUsesLightTheme")[0])
    except OSError:
        return False


def follow(read: Callable[[], dict | None], changed: Callable[[dict], None], quitting: threading.Event) -> None:
    """Tell the buttons whenever the song, play/pause or repeat changes."""
    last = None
    while not quitting.is_set():
        started = time.monotonic()
        try:
            s = read() or {}
        except Exception:  # the main PC is off
            s = {}
        now = {"current": bool(s.get("current")), "playing": bool(s.get("playing")), "repeat": s.get("repeat", "off")}
        if now != last:
            last = now
            changed(now)
        # Pulsar in this same program answers at once; asking another PC takes a request, so that's less often.
        quitting.wait(.4 if time.monotonic() - started < .002 else 2)
