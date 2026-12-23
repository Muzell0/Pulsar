"""Windows: keys that work in any app or game (Settings > Shortcuts everywhere).

Windows hands a hotkey to the thread that asked for it, so they live in a small thread of their own.
Off until you turn them on, because a key Pulsar takes isn't there for anything else.
"""
from __future__ import annotations

import logging
import os
import threading

log = logging.getLogger("pulsar.hotkeys")

ACTIONS = {"toggle": "Play or pause", "next": "Next song", "previous": "Previous song", "like": "Like this song",
           "louder": "Louder", "quieter": "Quieter", "show": "Show Pulsar", "mini": "Mini player",
           "words": "Lyrics on the desktop"}
DEFAULTS = {"toggle": "Ctrl+Alt+Space", "next": "Ctrl+Alt+Right", "previous": "Ctrl+Alt+Left", "like": "Ctrl+Alt+L",
            "louder": "Ctrl+Alt+Up", "quieter": "Ctrl+Alt+Down", "show": "Ctrl+Alt+P", "mini": "Ctrl+Alt+M",
            "words": "Ctrl+Alt+W"}
MODS = {"Ctrl": 0x2, "Alt": 0x1, "Shift": 0x4, "Win": 0x8}
KEYS = {"Space": 0x20, "Left": 0x25, "Up": 0x26, "Right": 0x27, "Down": 0x28, "PageUp": 0x21, "PageDown": 0x22, "End": 0x23,
        "Home": 0x24, "Insert": 0x2D, "Delete": 0x2E, "Comma": 0xBC, "Period": 0xBE, "Minus": 0xBD, "Equal": 0xBB,
        **{f"F{n}": 0x6F + n for n in range(1, 13)}, **{c: ord(c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
        **{f"Num{n}": 0x60 + n for n in range(10)}}


def parse(combo: str) -> tuple[int, int] | None:
    """(modifiers, key) for "Ctrl+Alt+Right". One that would take over normal typing isn't allowed."""
    *mods, key = [x.strip() for x in str(combo).split("+")]
    if key not in KEYS or not all(m in MODS for m in mods):
        return None
    bits = 0
    for m in mods:
        bits |= MODS[m]
    if not bits & ~MODS["Shift"] and not (key.startswith("F") and key[1:].isdigit()):
        return None
    return bits, KEYS[key]


def clean(raw: dict | None) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    keys = {**DEFAULTS, **{k: v for k, v in (raw.get("keys") or {}).items() if k in ACTIONS and (v == "" or parse(v))}}
    return {"on": bool(raw.get("on")), "keys": keys}


class Hotkeys:
    def __init__(self, press):
        """press(action) is called from the hotkeys' own thread."""
        self.press = press
        self.taken: list[str] = []  # the ones another program already has
        self._thread: threading.Thread | None = None
        self._id = 0

    def set(self, settings: dict) -> None:
        self.stop()
        s = clean(settings)
        self.taken = []
        if os.name != "nt" or not s["on"]:
            return
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(s["keys"], ready), name="pulsar-hotkeys", daemon=True)
        self._thread.start()
        ready.wait(3)

    def stop(self) -> None:
        if self._thread and self._thread.is_alive():
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._id, 0x12, 0, 0)  # WM_QUIT
            self._thread.join(3)
        self._thread = None

    def _run(self, keys: dict, ready: threading.Event) -> None:
        import ctypes
        from ctypes import wintypes as w
        user = ctypes.windll.user32
        self._id = ctypes.windll.kernel32.GetCurrentThreadId()
        actions = []
        for action, combo in keys.items():
            if not combo or not (k := parse(combo)):
                continue
            repeat = 0 if action in ("louder", "quieter") else 0x4000  # MOD_NOREPEAT
            if user.RegisterHotKey(None, len(actions) + 1, k[0] | repeat, k[1]):
                actions.append(action)
            else:
                self.taken.append(action)
        msg = w.MSG()
        user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # makes this thread's message queue before anyone posts to it
        ready.set()
        while user.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x312 and 0 < msg.wParam <= len(actions):
                try:
                    self.press(actions[msg.wParam - 1])
                except Exception as e:
                    log.info("Hotkey: %s", e)
        for i in range(len(actions)):
            user.UnregisterHotKey(None, i + 1)
