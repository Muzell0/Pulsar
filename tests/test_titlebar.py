"""Pulsar's top bar as the window's title bar (Windows)."""
import os
import re
import time
from pathlib import Path

import pytest

from pulsar import titlebar

WEB = Path(__file__).parent.parent / "pulsar/web"


class FakeBar:
    def __init__(self):
        self.said = []

    def hide(self, yes):
        self.said.append(yes)


def test_only_a_page_with_its_own_buttons_loses_the_title_bar():
    """An error page or an older Pulsar has no close button: the normal title bar has to stay."""
    class Window:
        def __init__(self, answer):
            self.answer, self.ran = answer, []

        def evaluate_js(self, js):
            self.ran.append(js)
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer
    for answer, hidden in ((True, True), (False, False), (None, False), (RuntimeError("no page"), False)):
        bar, window = FakeBar(), Window(answer)
        titlebar.fit(window, bar)
        assert bar.said == [hidden] and (len(window.ran) == 2) == hidden


def test_page_and_window_agree():
    index, js = (WEB / "index.html").read_text("utf-8"), (WEB / "js/window.js").read_text("utf-8")
    assert 'id="win-buttons"' in index
    for name in re.findall(r'data-win="(\w+)"', index) + ["drag", "resize_top"]:
        assert callable(getattr(titlebar.WindowApi, name))
        getattr(titlebar.WindowApi(), name)()  # before the window is up: nothing happens
    assert "drag?.()" in js and "resize_top?.()" in js


@pytest.mark.skipif(os.name != "nt", reason="needs Windows")
def test_on_a_real_window():
    import ctypes
    from ctypes import wintypes as w
    user = ctypes.WinDLL("user32")
    user.CreateWindowExW.restype = w.HWND
    user.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + [ctypes.c_int] * 4 + [w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    for f in ("DestroyWindow", "IsZoomed", "IsIconic"):
        getattr(user, f).argtypes = [w.HWND]
    user.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
    user.ClientToScreen.argtypes = [w.HWND, ctypes.POINTER(w.POINT)]
    hwnd = user.CreateWindowExW(0, "STATIC", "Pulsar test", 0x10CF0000, 50, 50, 500, 400, None, None, None, None)
    assert hwnd

    def pump(until, seconds=5):
        end, msg = time.time() + seconds, w.MSG()
        while time.time() < end and not until():
            while user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user.DispatchMessageW(ctypes.byref(msg))
            time.sleep(.02)
        return until()

    def title_height():
        r, p = w.RECT(), w.POINT(0, 0)
        user.GetWindowRect(hwnd, ctypes.byref(r))
        user.ClientToScreen(hwnd, ctypes.byref(p))
        return p.y - r.top
    bar = titlebar.TitleBar()
    bar.attach(hwnd)
    normal = title_height()
    assert normal > 20
    bar.hide(True)
    assert pump(lambda: title_height() == 0), title_height()
    bar.toggle_size()
    assert pump(lambda: user.IsZoomed(hwnd))
    assert 0 < title_height() < normal  # just the part hanging over the screen's edge
    bar.toggle_size()
    assert pump(lambda: not user.IsZoomed(hwnd) and title_height() == 0)
    bar.command(titlebar.SC_MINIMIZE)
    assert pump(lambda: user.IsIconic(hwnd))
    bar.command(titlebar.SC_RESTORE)
    assert pump(lambda: not user.IsIconic(hwnd))
    bar.hide(False)
    assert pump(lambda: title_height() == normal)
    bar.close()
    assert pump(lambda: bar.hwnd is None)
