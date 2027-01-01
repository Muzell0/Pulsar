"""The buttons under Pulsar's picture in the Windows taskbar."""
import io
import os
import subprocess
import sys
import threading
import time

import pytest
from PIL import Image

from pulsar import taskbar


def test_what_the_buttons_show():
    idle = taskbar.looks({})
    assert [b[0] for b in idle] == ["previous", "play", "next", "repeat"] and [b[2] for b in idle] == [False, False, False, True]
    on = taskbar.looks({"current": True, "playing": True, "repeat": "one"})
    assert [b[0] for b in on] == ["previous", "pause", "next", "repeat_one"] and on[3][3] and all(b[2] for b in on)


def test_repeat_goes_around():
    seen, mode = [], "off"
    for _ in range(3):
        mode = taskbar.NEXT_REPEAT[mode]
        seen.append(mode)
    assert seen == ["all", "one", "off"]


@pytest.mark.parametrize("name", ["previous", "play", "pause", "next", "repeat", "repeat_one"])
def test_icons_are_drawn(name):
    im = Image.open(io.BytesIO(taskbar.draw(name, 24, taskbar.GREEN)))
    assert im.size == (24, 24) and im.getchannel("A").getextrema()[1] == 255 and im.getpixel((0, 0))[3] == 0


def test_buttons_hear_about_changes_once():
    states, quitting, told = [{"current": 1, "playing": True}, {"current": 1, "playing": True}, None], threading.Event(), []

    def read():
        if len(states) == 1:
            quitting.set()
        return states.pop(0)
    taskbar.follow(read, told.append, quitting)
    assert told == [{"current": True, "playing": True, "repeat": "off"}, {"current": False, "playing": False, "repeat": "off"}]


@pytest.mark.skipif(os.name != "nt", reason="needs Windows")
def test_on_a_real_window():
    import ctypes
    from ctypes import wintypes as w
    user = ctypes.WinDLL("user32")
    user.CreateWindowExW.restype = w.HWND
    user.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + [ctypes.c_int] * 4 + [w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    user.SendMessageW.argtypes = [w.HWND, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    user.DestroyWindow.argtypes = [w.HWND]
    hwnd = user.CreateWindowExW(0, "STATIC", "Pulsar test", 0x10CF0000, 50, 50, 300, 200, None, None, None, None)
    assert hwnd
    clicks = []
    b = taskbar.Buttons(clicks.append)

    def pump(until, seconds=8):
        end, msg = time.time() + seconds, w.MSG()
        while time.time() < end and not until():
            while user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user.TranslateMessage(ctypes.byref(msg))
                user.DispatchMessageW(ctypes.byref(msg))
            time.sleep(.02)
        return until()
    b.attach(hwnd)
    user.SendMessageW(hwnd, taskbar.WM_COMMAND, taskbar.THBN_CLICKED << 16 | taskbar.REPEAT, 0)
    user.SendMessageW(hwnd, taskbar.WM_COMMAND, taskbar.TOGGLE, 0)  # an ordinary command isn't ours
    assert clicks == [taskbar.REPEAT]
    assert all(b._icon(n, taskbar.GREEN) for n in ("play", "pause", "repeat"))
    has_taskbar = bool(user.FindWindowW("Shell_TrayWnd", None))
    if has_taskbar:
        assert pump(lambda: b.added), f"Windows said {b.result:#x}"
        b.result = None
        threading.Thread(target=b.update, args=({"current": True, "playing": True, "repeat": "all"},)).start()
        assert pump(lambda: b.result is not None) and b.result == 0
    user.DestroyWindow(hwnd)
    assert b.hwnd is None
    if not has_taskbar:
        pytest.skip("clicks work, but this Windows has no taskbar to add the buttons to")


@pytest.mark.skipif(os.name != "nt", reason="needs Windows")
def test_the_playlists_in_the_taskbar_menu_can_be_made():
    """In a Python of its own, so nothing another test loaded helps it along."""
    pytest.importorskip("clr")
    code = "import clr; from pulsar.jumplist import WPF; clr.AddReference(WPF); from System.Windows.Shell import JumpList, JumpTask"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
