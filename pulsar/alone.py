"""One Pulsar at a time: opening it again brings the open one forward, with whatever you wanted to play.

Whoever starts first holds a lock until it's completely gone. Anyone after that asks the open Pulsar to take
over, and if that one is just closing, waits for its turn. Two at once would fight over the library.
"""
from __future__ import annotations

import hashlib
import logging
import os
import time
from pathlib import Path

import httpx

log = logging.getLogger("pulsar.alone")

NO_WINDOW = 5.0  # seconds a Pulsar may answer without having a window: after that it's one that runs in a terminal


def call(method: str, url: str, **how) -> httpx.Response:
    """Ask a Pulsar something. This PC's own address never goes through the proxy Windows is set to."""
    return httpx.request(method, url, trust_env=not url.startswith("http://127.0.0.1"), **how)


class Alone:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir)
        self._wanted = self.dir / "pulsar.wanted"
        self._held = None

    def take(self) -> bool:
        """Be the one. Windows (or the file system) lets go of it by itself when this program ends, however it ends."""
        if self._held is None:
            self._held = self._mutex() if os.name == "nt" else self._file()
        if self._held is None:
            return False
        self._wanted.unlink(missing_ok=True)
        return True

    def _mutex(self):
        import ctypes
        from ctypes import wintypes as w
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype, k.CreateMutexW.argtypes = w.HANDLE, [w.LPVOID, w.BOOL, w.LPCWSTR]
        k.CloseHandle.argtypes = [w.HANDLE]
        held = k.CreateMutexW(None, False, "Local\\Pulsar.Player-" + hashlib.sha256(str(self.dir.resolve()).lower().encode()).hexdigest()[:16])
        why = ctypes.get_last_error()
        if held and why != 183:  # ERROR_ALREADY_EXISTS
            return held
        if held:
            k.CloseHandle(held)
        return None if why in (5, 183) else 0  # 5: the open one runs as administrator. Anything else: better two than none

    def _file(self):
        import fcntl
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            f = (self.dir / "pulsar.lock").open("w")
        except OSError:
            return 0
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            f.close()
            return None
        except OSError as e:  # a folder on another computer may not do locks
            log.info("No lock here: %s", e)
        return f

    def drop(self) -> None:
        held, self._held = self._held, None
        if not held:
            return
        if os.name == "nt":
            import ctypes
            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(held))
        else:
            held.close()

    def wanted(self) -> bool:
        """Someone opened Pulsar again while this one was closing."""
        try:
            return time.time() - self._wanted.stat().st_mtime < 5
        except OSError:
            return False

    def hand_over(self, local: str, page: str | None = None, files: list[str] = (), quiet: bool = False, wait: float = 25) -> bool | None:
        """True: the open Pulsar has it from here. False: it's this one's turn. None: there's one that doesn't answer.
        quiet: started with Windows, so nothing has to come forward."""
        end, since = time.monotonic() + wait, None
        while not self.take():
            if quiet:
                return True
            try:
                there = call("GET", f"{local}/api/pc", timeout=3).json()
                since = since or time.monotonic()
                if there.get("app"):
                    self._let_it_come_forward()
                    if self._ask(local, page, files):
                        return True
                elif time.monotonic() - since > NO_WINDOW:
                    return False
            except (httpx.HTTPError, ValueError, AttributeError):
                since = None  # still starting, or closing
            try:
                self._wanted.touch()
            except OSError:
                pass
            if time.monotonic() > end:
                return None
            time.sleep(.25)
        return False

    @staticmethod
    def _ask(local: str, page: str | None, files: list[str]) -> bool:
        if not files:
            return bool(call("POST", f"{local}/api/pc/show", json={"page": page or "", "play": bool(page)}, timeout=15).json().get("shown"))
        for _ in range(40):  # it may have opened a second ago: once its page is there to play them
            if call("GET", f"{local}/api/player", timeout=3).json().get("clients"):
                break
            time.sleep(.25)
        return bool(call("POST", f"{local}/api/pc/open", json={"paths": list(files)}, timeout=20).json().get("shown"))

    @staticmethod
    def _let_it_come_forward() -> None:
        """Windows only lets the program you just clicked take the front, which is this one: pass that on."""
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
