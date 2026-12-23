"""What you're playing on your Discord profile, with the cover.

Discord on this PC listens on a named pipe; the message goes to it and nowhere else. It wants to know
which app is talking, so you make one (free, a minute) at discord.com/developers and paste its
Application ID. A private session shows nothing.
"""
from __future__ import annotations

import json
import logging
import os
import re
import socket
import struct
import sys
import threading
import time
import uuid

log = logging.getLogger("pulsar.discord")

HELLO, FRAME, CLOSE = 0, 1, 2
APP_ID = re.compile(r"^\d{17,20}$")
RETRY = 20


def pack(op: int, body: dict) -> bytes:
    data = json.dumps(body).encode()
    return struct.pack("<II", op, len(data)) + data


def activity(state: dict, now: float | None = None) -> dict | None:
    """What Discord shows for this moment, or None for nothing."""
    t = state.get("current")
    if not t or not state.get("playing") or state.get("private"):
        return None
    now = now or time.time()
    fit = lambda s: (s if len(s) > 1 else s + " ")[:128]  # noqa: E731  Discord wants 2 to 128 letters
    out = {"type": 2, "details": fit(t["title"]), "state": fit(", ".join(t.get("artists") or []) or "Unknown artist"), "instance": False}
    start = now - (state.get("position") or 0) / (state.get("speed") or 1)
    out["timestamps"] = {"start": int(start * 1000)}
    if t.get("duration"):
        out["timestamps"]["end"] = int((start + t["duration"] / (state.get("speed") or 1)) * 1000)
    if str(t.get("cover") or "").startswith("https://"):
        out["assets"] = {"large_image": t["cover"][:256], "large_text": fit(t.get("album") or t["title"])}
    return out


class _Pipe:
    def __init__(self):
        if sys.platform == "win32":
            for i in range(10):
                try:
                    self.f = open(rf"\\?\pipe\discord-ipc-{i}", "r+b", buffering=0)
                    self.write, self.read, self.close = self.f.write, self.f.read, self.f.close
                    return
                except OSError:
                    continue
        else:
            base = next((os.environ[k] for k in ("XDG_RUNTIME_DIR", "TMPDIR") if os.environ.get(k)), "/tmp")
            for i in range(10):
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                try:
                    s.settimeout(5)
                    s.connect(f"{base}/discord-ipc-{i}")
                    self.write, self.read, self.close = s.sendall, s.recv, s.close
                    return
                except OSError:
                    s.close()
        raise ConnectionError("Discord isn't open")


class Discord:
    def __init__(self, read_state, pipe=_Pipe):
        """read_state() -> the player's state"""
        self.read_state, self._open = read_state, pipe
        self.app_id = ""
        self.words = "Off"
        self._stop: threading.Event | None = None

    def set(self, on: bool, app_id: str) -> None:
        if self._stop:
            self._stop.set()
            self._stop = None
        self.app_id, self.words = app_id, "Off"
        if on and APP_ID.match(app_id or ""):
            self.words = "Looking for Discord"
            self._stop = threading.Event()
            threading.Thread(target=self._run, args=(self._stop, app_id), name="pulsar-discord", daemon=True).start()

    def _answer(self, pipe) -> dict:
        head = b""
        while len(head) < 8:
            got = pipe.read(8 - len(head))
            if not got:
                raise ConnectionError("Discord closed")
            head += got
        op, n = struct.unpack("<II", head)
        body = b""
        while len(body) < n:
            got = pipe.read(n - len(body))
            if not got:
                raise ConnectionError("Discord closed")
            body += got
        d = json.loads(body or b"{}")
        if op == CLOSE or d.get("evt") == "ERROR":
            raise ConnectionError(d.get("message") or (d.get("data") or {}).get("message") or "Discord said no")
        return d

    def _run(self, stop: threading.Event, app_id: str) -> None:
        while not stop.is_set():
            pipe = None
            try:
                pipe = self._open()
                pipe.write(pack(HELLO, {"v": 1, "client_id": app_id}))
                self._answer(pipe)
                self.words = "Connected"
                last = ("nothing yet",)
                while not stop.is_set():
                    a = activity(self.read_state())
                    # the same song at the same pace isn't news; a jump in the song is
                    key = a and (a["details"], a["state"], round(a["timestamps"]["start"] / 4000))
                    if key != last:
                        pipe.write(pack(FRAME, {"cmd": "SET_ACTIVITY", "nonce": uuid.uuid4().hex, "args": {"pid": os.getpid(), "activity": a}}))
                        self._answer(pipe)
                        last = key
                        stop.wait(4)  # Discord takes one of these every few seconds
                    stop.wait(1.5)
                pipe.write(pack(FRAME, {"cmd": "SET_ACTIVITY", "nonce": uuid.uuid4().hex, "args": {"pid": os.getpid()}}))
            except Exception as e:
                if self.app_id == app_id and not stop.is_set():
                    self.words = str(e) if isinstance(e, ConnectionError) else "Discord isn't open"
            finally:
                if pipe:
                    try:
                        pipe.close()
                    except Exception:
                        pass
            stop.wait(RETRY)
