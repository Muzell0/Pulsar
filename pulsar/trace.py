"""The flight recorder: what Pulsar was doing, so a problem can be found after it happened.

Everything lands in one list: errors with where they came from, slow answers, moments the whole app
stood still, songs starting (and how long that took), and what each phone or window reports about
itself (js/trace.js). It's kept in memory and in data/debug, a few megabytes at most, and it never
leaves this PC unless you copy a report. Keys, addresses and names are taken out as it's written.
"""
from __future__ import annotations

import asyncio
import collections
import faulthandler
import getpass
import ipaddress
import json
import logging
import os
import platform
import queue
import re
import socket
import sys
import threading
import time
import traceback
import weakref
from pathlib import Path

from . import memory

log = logging.getLogger("pulsar.trace")

KEEP = 5000                 # events in memory
FILE_SIZE, FILES = 2_000_000, 3
BEFORE, STEPS = 90, 200     # what it was doing right before a problem: this many seconds, this many things at most
SLOW_MS = 1500              # an answer this slow is written down even with Detail off
STALL, FROZEN = 0.4, 5.0    # seconds the app stood still: worth a line, and worth looking at what it was doing
LEVELS = ("debug", "info", "warn", "error")
HERE = "This PC"            # where something happened, when it wasn't a phone or a window
QUIET = ("/api/events", "/api/stream/", "/api/debug", "/api/cover/")  # open for hours, or about this page itself

_HIDE = [
    (re.compile(r"(?i)((?:token|key|secret|code|password|sig|signature|auth|session|sid|pot|authorization|cookie|bearer|verifier)[\"']?\s*[=:]\s*[\"']?)(?:bearer\s+)?[^\s\"'&,;)}]{4,}"), r"\1•••"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "•••@•••"),
    (re.compile(r"(?i)((?:[a-z]:[\\/]+|(?<![\w/])/)users[\\/]+)(?:[^\\/\n\"<>|:*?]{1,60}(?=[\\/])|[^\\/\s\"']+)"), r"\1•••"),  # a name can have a space in it
    (re.compile(r"(/home/)[^/\s\"']+"), r"\1•••"),
    (re.compile(r"[\w-]+\.[\w-]+\.ts\.net\b", re.I), "•••.ts.net"),
    (re.compile(r"(?i)\b[0-9a-f]{2}(?:[:-][0-9a-f]{2}){5}\b"), "••:••:••"),
    (re.compile(r"\b(?!127\.0\.0\.1|0\.0\.0\.0)\d{1,3}(?:\.\d{1,3}){3}\b"), "•.•.•.•"),
    (re.compile(r"\b[A-Za-z0-9_-]{40,}\b"), "•••"),
]


_V6 = re.compile(r"(?<![\w:.])(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}(?![\w:])")  # also fits a time of day, so each is looked at


def _v6(m: re.Match) -> str:
    try:
        return m[0] if ipaddress.ip_address(m[0]) in (ipaddress.ip_address("::1"), ipaddress.ip_address("::")) else "•:•:•"
    except ValueError:
        return m[0]


# ---- names: yours, this PC's and your friends' ----
PLAIN_WORDS = {"admin", "administrator", "default", "desktop", "error", "guest", "home", "iphone", "laptop", "localhost", "music", "owner", "phone", "player", "public", "pulsar", "root", "runner", "song", "system", "user", "users", "windows"}


def _ask(look) -> str:
    try:
        return str(look())
    except Exception:  # no such user, as in some containers
        return ""


def _own_names(home: str) -> set[str]:
    """What this PC calls you and itself. A Windows name is often a first and a last name."""
    yours = {re.split(r"[\\/]", home)[-1], _ask(getpass.getuser)}
    return {*yours, *(w for n in yours for w in n.split()), _ask(socket.gethostname)}


def _names_pattern(names) -> re.Pattern | None:
    found = sorted({n.strip() for n in names if n and len(n.strip()) > 2 and n.strip().lower() not in PLAIN_WORDS}, key=lambda n: (-len(n), n))
    return re.compile(rf"(?<![^\W_])(?:{'|'.join(map(re.escape, found))})(?![^\W_])", re.I) if found else None


def _home_pattern(home: str) -> re.Pattern | None:
    return re.compile(r"[\\/]+".join(map(re.escape, re.split(r"[\\/]+", home))) + r"(?!\w)", re.I) if len(home) > 3 else None


_mine = _own_names(_ask(Path.home))
_home, _names = _home_pattern(_ask(Path.home)), _names_pattern(_mine)


def know(names) -> None:
    """Names that stay out of reports too: the profiles here and your friends."""
    global _names
    _names = _names_pattern({*_mine, *names})


def unname(text: str) -> str:
    if _home:
        text = _home.sub("~", text)
    return _names.sub("•••", text) if _names else text


def hide(text: str) -> str:
    """Takes out what shouldn't be in a report: names, keys, mail addresses, your home folder, network addresses."""
    text = unname(text)
    for pat, put in _HIDE:
        text = pat.sub(put, text)
    return _V6.sub(_v6, text) if "::" in text or text.count(":") > 6 else text


def _clean(v, room=4000):
    if isinstance(v, str):
        return hide(v[:room])
    if isinstance(v, dict):
        return {str(k)[:60]: _clean(x, room) for k, x in list(v.items())[:40]}
    if isinstance(v, (list, tuple)):
        return [_clean(x, room) for x in list(v)[:40]]
    return v if isinstance(v, (int, float, bool)) or v is None else hide(str(v)[:room])


def memory_mb() -> float | None:
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [(n, ctypes.c_size_t) for n in ("peak", "now", "a", "b", "c", "d", "e", "f")]
            c = Counters()
            c.cb = ctypes.sizeof(c)
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = wintypes.HANDLE
            k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            return round(c.now / 1e6) if k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb) else None
        if sys.platform.startswith("linux"):
            m = re.search(r"VmRSS:\s+(\d+)", Path("/proc/self/status").read_text())
            return round(int(m[1]) / 1000) if m else None
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6)
    except Exception:
        return None


def _hold(f) -> None:
    """Marks a file as belonging to a running Pulsar. Windows does that by itself for every open file."""
    if os.name != "nt":
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _held(path: Path) -> bool:
    if os.name == "nt":
        return False  # deleting it says so
    import fcntl
    try:
        with path.open() as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return False


class Trace:
    def __init__(self, folder: Path, version: str = "", clock=time.time):
        self.folder, self.version, self.clock = Path(folder), version, clock
        self.events: collections.deque = collections.deque(maxlen=KEEP)
        self.n = 0
        self.detail = False
        self.started = clock()
        self.steps: list[tuple[str, float]] = []   # how starting went: (what, ms)
        self.routes: dict[str, collections.deque] = {}
        self.devices: dict[str, dict] = {}
        self.checks: dict[str, dict] = {}          # the last check-up of each device (js/checkup.js)
        self.just: collections.deque = collections.deque(maxlen=STEPS)  # small things, only written down when something goes wrong
        self.ask = None                            # tells every open window to send its own last steps
        self._asked = 0.0
        self.late = 0.0                            # the longest wait since pulse.py last looked
        self.updated: dict = {}                    # the last time another version started here
        self._groups: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._out: queue.Queue = queue.Queue()
        self._writer: threading.Thread | None = None
        self._beat = 0.0
        self._closed = True
        self._watching = False
        self._load()

    # ---- writing ----
    def note(self, kind: str, what: str, level: str = "info", /, **data) -> dict | None:
        """kind: request, error, player, device, start, stall, log, mark... `what` is one readable line."""
        return self._put(kind, what, level, data)

    def _put(self, kind: str, what: str, level: str, data: dict, at: float | None = None, keep: bool = False) -> dict | None:
        """`at`: when it happened, if that wasn't now. `keep`: also with Detail off."""
        at = round(at or self.clock(), 3)
        if level == "debug" and not self.detail and not keep:
            self.just.append((at, kind, what, data))  # as it came: nothing is spent on it unless it's needed
            return None
        what = hide(str(what)[:600])
        if kind == "mark" or level == "error" or (level == "warn" and kind in ("stall", "freeze")):
            self._steps_before(kind, what, data)
        e = {"n": 0, "at": at, "kind": kind, "level": level, "what": what}
        if data := {k: _clean(v) for k, v in data.items() if v not in (None, "", [], {})}:
            e["data"] = data
        with self._lock:
            self.n += 1
            e["n"] = self.n
            self.events.append(e)
            if level in ("warn", "error"):
                self._group(e)
        self._out.put(e)
        if not self._writer:
            self._writer = threading.Thread(target=self._write, name="pulsar-trace", daemon=True)
            self._writer.start()
        return e

    def _steps_before(self, kind: str, what: str, data: dict) -> None:
        """Something went wrong: what happened in the last minute and a half belongs to it, here and in every open window."""
        if kind != "mark" and self._groups.get(self._key(kind, what), {}).get("count", 0) >= 10:
            return  # the same thing over and over: the first ones showed it
        since = self.clock() - BEFORE
        while self.just:
            try:
                at, k, said, more = self.just.popleft()
            except IndexError:  # another thread took the last one
                break
            if at >= since:
                self._put(k, said, "debug", more, at, keep=True)
        if self.ask and (kind == "mark" or (not data.get("device") and self.clock() - self._asked > 10)):  # a window sends its own along
            self._asked = self.clock()
            try:
                self.ask()
            except Exception:  # nobody's there, or Pulsar is closing
                pass

    def caught(self, what: str, err: BaseException, /, **data) -> dict | None:
        where = traceback.extract_tb(err.__traceback__)
        mine = next((f for f in reversed(where) if "pulsar" in f.filename.replace("\\", "/").split("/")), where[-1] if where else None)
        at = f" at {Path(mine.filename).name}:{mine.lineno} ({mine.name})" if mine else ""
        try:
            err._pulsar_told = True  # it may pass a log on its way out: once is enough
        except AttributeError:
            pass
        return self.note("error", f"{what}: {type(err).__name__}: {err}{at}", "error",
                         stack="".join(traceback.format_exception(type(err), err, err.__traceback__))[-4000:], **data)

    @staticmethod
    def _key(kind: str, what: str) -> str:
        return f"{kind}|{re.sub(r'[0-9a-f]{8,}|[0-9]+|yt:[\w-]+', '#', what)[:160]}"

    def _group(self, e: dict) -> None:
        """The same problem again is one line with a count."""
        key = self._key(e["kind"], e["what"])
        g = self._groups.setdefault(key, {"key": key, "kind": e["kind"], "level": e["level"], "what": e["what"], "count": 0, "first": e["at"], "last": 0})
        g.update(count=g["count"] + 1, first=min(g["first"], e["at"]))
        if e["at"] >= g["last"]:  # a phone that was out of reach tells later what happened before
            g.update(last=e["at"], what=e["what"], data=e.get("data"), n=e["n"])
        if len(self._groups) > 300:
            self._groups.pop(min(self._groups, key=lambda k: self._groups[k]["last"]))

    @property
    def path(self) -> Path:
        return self.folder / "trace.jsonl"

    def _write(self) -> None:
        lost = False
        while True:
            batch = [self._out.get()]
            time.sleep(0.5)  # a burst is one write
            while not self._out.empty():
                batch.append(self._out.get())
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                if self.path.exists() and self.path.stat().st_size > FILE_SIZE:
                    for i in range(FILES - 1, 0, -1):
                        old = self.folder / (f"trace.{i - 1}.jsonl" if i > 1 else "trace.jsonl")
                        if old.exists():
                            old.replace(self.folder / f"trace.{i}.jsonl")
                with self.path.open("a", encoding="utf-8") as f:
                    f.writelines(json.dumps(e, ensure_ascii=False) + "\n" for e in batch)
                lost = False
            except OSError as e:  # a full disk mustn't take the music down with it. It's said once, in memory
                if not lost:
                    lost = True
                    self.note("disk", f"Pulsar couldn't write in its data folder: {e.strerror or type(e).__name__}", "error")
            for _ in batch:
                self._out.task_done()

    def _load(self) -> None:
        """What was written before the last restart is still there to look at."""
        try:
            lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()[-1500:]
        except OSError:
            return
        for line in lines:
            try:
                e = json.loads(line)
                if not (isinstance(e["at"], (int, float)) and e["level"] in LEVELS and e["kind"] and e["what"]):
                    continue
                self.n += 1
                self.events.append({**e, "n": self.n, "before": True})
            except (ValueError, TypeError, KeyError):  # half a line, from when the power went out
                continue
        for e in self.events:
            if e["level"] in ("warn", "error"):
                self._group(e)

    def clear(self) -> None:
        with self._lock:
            self.events.clear()
            self._groups.clear()
            self.routes.clear()
            self.just.clear()
        for i in range(FILES):
            (self.folder / (f"trace.{i}.jsonl" if i else "trace.jsonl")).unlink(missing_ok=True)

    # ---- starting, and stopping properly ----
    def step(self, what: str) -> None:
        """One part of starting is done."""
        at = round((time.perf_counter() - BORN) * 1000)
        self.steps.append((what, at))

    def opened(self) -> None:
        """Pulsar runs. If the last run never said goodbye, it crashed (or the PC went off): say so, with what's known.
        Each run has files of its own, so one that starts while another is still closing doesn't wipe what that one left."""
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
        except OSError:  # a full disk, or a folder that can't be written in: _write says so
            pass
        for flag in sorted(self.folder.glob("running*.json")):
            self._ended(flag)
        flag, crash = (self.folder / f"{x}-{os.getpid()}.{end}" for x, end in (("running", "json"), ("crash", "txt")))
        try:
            self._crash = crash.open("w", encoding="utf-8")
            _hold(self._crash)
            faulthandler.enable(self._crash)
        except (OSError, ValueError, RuntimeError):
            pass
        try:
            flag.write_text(json.dumps({"pid": os.getpid(), "version": self.version, "at": self.clock()}), encoding="utf-8")
        except OSError:
            pass
        self._closed = False
        self._which_version()
        self.note("start", f"Pulsar {self.version} started in {self.steps[-1][1] if self.steps else 0} ms", system=self.system(),
                  steps={k: v for k, v in self.steps})

    def _ended(self, flag: Path) -> None:
        """What an earlier run left behind, unless that one is still going."""
        crash = flag.with_name(flag.name.replace("running", "crash")).with_suffix(".txt")
        try:
            was = json.loads(flag.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            was = {}
        try:
            stack = crash.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            stack = ""
        if was.get("pid") != os.getpid() and _held(crash):
            return
        for f in (crash, flag):
            try:
                f.unlink(missing_ok=True)
            except OSError:  # Windows: still open, so still going
                return
        self.note("crash", f"Pulsar {was.get('version', '')} didn't close properly last time" + (", it crashed" if stack else ""),
                  "error" if stack else "warn", stack=stack[-4000:], started=was.get("at"))

    def _which_version(self) -> None:
        """Remembers when another version started here: trouble that began right after is the update's."""
        f = self.folder / "version.json"
        try:
            was = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            was = {}
        if was.get("to") != self.version:
            was = {"from": was.get("to"), "to": self.version, "at": self.clock()}
            try:
                f.write_text(json.dumps(was), encoding="utf-8")
            except OSError:
                pass
        self.updated = was

    def since_update(self) -> dict | None:
        """{"from", "to", "at", "new": errors that never happened before it, oldest first}"""
        u = self.updated
        if not u.get("from"):
            return None
        new = sorted((g for g in self.problems() if g["level"] == "error" and g["first"] >= u["at"]), key=lambda g: g["first"])
        return {**u, "new": [{"what": g["what"], "at": g["first"]} for g in new[:20]]}

    def closed(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.note("start", "Pulsar closed")
        self.flush()
        try:
            if getattr(self, "_crash", None):
                faulthandler.disable()
                self._crash.close()
            for name in (f"crash-{os.getpid()}.txt", f"running-{os.getpid()}.json"):
                (self.folder / name).unlink(missing_ok=True)
        except OSError:
            pass

    def flush(self, wait: float = 2) -> None:
        until = time.time() + wait
        while self._out.unfinished_tasks and time.time() < until:
            time.sleep(0.02)

    # ---- is the app standing still? ----
    async def heartbeat(self) -> None:
        """Runs in the app's loop. When it wakes up late, something held everything up."""
        loop, me = asyncio.get_running_loop(), threading.get_ident()
        loop.set_exception_handler(self._loop_error)
        self._beat, self._watching = time.monotonic(), True
        threading.Thread(target=self._watchdog, args=(me,), name="pulsar-watchdog", daemon=True).start()
        try:
            while True:
                before = time.monotonic()
                await asyncio.sleep(0.5)
                self._beat = time.monotonic()
                late = self._beat - before - 0.5
                self.late = max(self.late, late)
                if late > STALL:
                    self.note("stall", f"Everything stood still for {late:.1f} s", "warn" if late > 1.5 else "info", seconds=round(late, 2))
        finally:
            self._watching = False

    def _loop_error(self, loop, ctx) -> None:
        err = ctx.get("exception")
        if err:
            self.caught("Something in the background failed", err)
        else:
            self.note("error", ctx.get("message", "Something in the background failed"), "warn")
        loop.default_exception_handler(ctx)

    def _watchdog(self, ident: int) -> None:
        told = False
        while self._watching:
            time.sleep(1)
            stuck = time.monotonic() - self._beat
            if stuck > FROZEN and not told and self._watching:
                told = True
                frame = sys._current_frames().get(ident)
                self.note("stall", f"Pulsar has been stuck for {stuck:.0f} s", "error",
                          stack="".join(traceback.format_stack(frame))[-4000:] if frame else "")
            elif stuck < 2:
                told = False

    # ---- requests ----
    def request(self, method: str, route: str, status: int, ms: float, who: str = "", words: str = "", timed: bool = True) -> None:
        if timed:
            self.routes.setdefault(f"{method} {route}", collections.deque(maxlen=200)).append(ms)
        level = "error" if status >= 500 else "warn" if ms > SLOW_MS * 4 else "info" if status >= 400 or ms > SLOW_MS else "debug"
        self.note("request", f"{method} {route} answered {status} in {ms:.0f} ms" + (f": {words}" if words else ""), level, asked_by=who[:8])

    def speed(self) -> list[dict]:
        out = []
        for route, times in list(self.routes.items()):
            t = sorted(times)
            out.append({"route": route, "count": len(t), "usual": round(t[len(t) // 2]), "slow": round(t[min(len(t) - 1, int(len(t) * .95))]), "worst": round(t[-1])})
        return sorted(out, key=lambda r: -r["slow"])

    # ---- devices ----
    def from_device(self, who: str, name: str, about: dict, events: list[dict], now: float | None = None) -> None:
        """`now`: what the device's own clock said as it sent this, so each event lands where it happened."""
        here = self.clock()
        d = self.devices.setdefault(who, {"id": who[:8], "since": self.clock()})
        d.update(name=name, seen=self.clock(), about=_clean(about, 300))
        while len(self.devices) > 40:
            self.devices.pop(min(self.devices, key=lambda k: self.devices[k]["seen"]))
        for e in events:
            if e["kind"] == "sound":
                d.setdefault("starts", collections.deque(maxlen=60)).append(e.get("ms") or 0)
            when, late = e.get("when"), e.get("late_s")
            ago = (now - when) / 1000 if now and isinstance(when, (int, float)) else late if isinstance(late, (int, float)) else 0
            data = {k: v for k, v in e.items() if k not in ("kind", "what", "level", "when", "late_s")}
            self._put(e["kind"], e["what"], e["level"], {"device": name, **data}, here - min(max(ago, 0), 7 * 86400), keep=True)

    def device_list(self) -> list[dict]:
        out = []
        for d in sorted(self.devices.values(), key=lambda d: -d["seen"]):
            t = sorted(d.get("starts", []))
            out.append({**{k: v for k, v in d.items() if k != "starts"}, "starts": {"count": len(t), "usual": round(t[len(t) // 2]), "worst": round(t[-1])} if t else None})
        return out

    # ---- reading ----
    def problems(self) -> list[dict]:
        with self._lock:
            return sorted((dict(g) for g in self._groups.values()), key=lambda g: -g["last"])

    def rows(self) -> list[dict]:
        """Everything in the order it happened, which isn't always the order it came in."""
        with self._lock:
            return sorted(self.events, key=lambda e: e["at"])

    def find(self, after: int = 0, kind: str = "", level: str = "", q: str = "", device: str = "", limit: int = 300) -> list[dict]:
        floor, words = LEVELS.index(level) if level in LEVELS else 0, q.lower().split()
        got = [e for e in self.rows() if e["n"] > after and (not kind or e["kind"] == kind) and LEVELS.index(e["level"]) >= floor
               and (not device or (e.get("data") or {}).get("device", HERE) == device)
               and all(w in json.dumps(e, ensure_ascii=False).lower() for w in words)]
        return got[-limit:]

    def system(self) -> dict:
        return {"pulsar": self.version, "system": f"{platform.system()} {platform.release()} {platform.version()}"[:120], "python": platform.python_version(),
                "app": "installed" if getattr(sys, "frozen", False) else "source", "memory_mb": memory_mb(), "memory": memory.used(), "threads": threading.active_count(),
                "up_minutes": round((self.clock() - self.started) / 60)}

    def report(self, extra: dict | None = None) -> str:
        """Everything worth knowing as text, ready to paste to whoever's fixing it (Claude, usually)."""
        when = lambda at: time.strftime("%m-%d %H:%M:%S", time.localtime(at))
        line = lambda e: f"{when(e['at'])} {e['level'][:5]:5} {e['kind']:8} {e['what']}" + (f"  {json.dumps({k: v for k, v in e['data'].items() if k != 'stack'}, ensure_ascii=False)}" if e.get("data") and set(e["data"]) - {"stack"} else "")
        out = ["# Pulsar debug report", time.strftime("%Y-%m-%d %H:%M %z"), "", "## This PC", *[f"- {k}: {v}" for k, v in {**self.system(), **(extra or {})}.items()]]
        out += ["", "## Starting", *[f"- {k}: {v} ms" for k, v in self.steps]]
        out += ["", "## Devices", *[f"- {d['name']}: {json.dumps(d.get('about'), ensure_ascii=False)}" + (f", songs start in {d['starts']['usual']} ms (worst {d['starts']['worst']})" if d["starts"] else "") for d in self.device_list()]]
        for c in self.checks.values():
            out += ["", f"## Check-up of {c['name']}, {when(c['at'])}", *[f"- {r['state']}: {r['name']}" + (f" ({r['detail']})" if r.get("detail") else "") for r in c["results"]]]
        out += ["", "## Problems, newest first"]
        for g in self.problems()[:25]:
            out += [f"- {g['count']}x {g['what']}  (first {when(g['first'])}, last {when(g['last'])})"]
            if stack := (g.get("data") or {}).get("stack"):
                out += ["```", stack.strip()[-1800:], "```"]
        rows = self.rows()
        marks = [e for e in rows if e["kind"] == "mark"][-5:]
        for m in marks:
            near = [e for e in rows if m["at"] - 90 <= e["at"] <= m["at"] + 20]
            out += ["", f"## Marked: {m['what']} ({when(m['at'])})", "```", *[line(e) for e in near[-80:]], "```"]
        out += ["", "## Slowest answers", *[f"- {r['route']}: usually {r['usual']} ms, slow {r['slow']} ms, worst {r['worst']} ms, {r['count']} times" for r in self.speed()[:12]]]
        out += ["", "## Last events", "```", *[line(e) for e in rows[-150:]], "```"]
        return unname("\n".join(out))  # a friend's name may be in lines from before you were friends


BORN = time.perf_counter()


class LogTap(logging.Handler):
    """Warnings and errors any part of Pulsar logs, in the same list. One for the whole program; it writes to the newest Trace."""
    trace = None  # weakref to a Trace

    def emit(self, r: logging.LogRecord) -> None:
        t = LogTap.trace and LogTap.trace()
        if not t or r.name == log.name or getattr(r, "traced", False) or (r.exc_info and getattr(r.exc_info[1], "_pulsar_told", False)):
            return
        try:
            level = "error" if r.levelno >= logging.ERROR else "warn" if r.levelno >= logging.WARNING else "debug"
            if r.exc_info and r.exc_info[1]:
                t.caught(f"{r.name.removeprefix('pulsar.')}: {r.getMessage()}", r.exc_info[1])
            else:
                t.note("log", f"{r.name.removeprefix('pulsar.')}: {r.getMessage()}", level)
        except Exception:
            pass


def tap(trace: Trace) -> None:
    LogTap.trace = weakref.ref(trace)
    root = logging.getLogger()
    if not any(isinstance(h, LogTap) for h in root.handlers):
        root.addHandler(LogTap(logging.INFO))


# ---- between the visitor and the app ----
def _why(body: bytes) -> str:
    """The reason in an answer that says no, as its visitor sees it."""
    try:
        d = json.loads(body[:4000])["detail"]
        return d[:200] if isinstance(d, str) else "something in the question wasn't right"
    except (ValueError, KeyError, TypeError):
        return ""


class Watch:
    """Times every answer, and turns a crash in one into a line in the list and words on the screen."""

    def __init__(self, app, trace: Trace):
        self.app, self.trace = app, trace

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api"):
            return await self.app(scope, receive, send)
        began, status, path = time.perf_counter(), 0, scope["path"]
        who = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"x-pulsar-client"), "")

        quiet = path.startswith(QUIET)
        told = quiet and not path.startswith("/api/stream/")  # a song that can't be sent counts, a missing cover doesn't

        def tell(words=""):
            nonlocal told
            told = True
            route = getattr(scope.get("route"), "path", None) or re.sub(r"/[^/]{12,}|:[^/]+", "/…", path)
            self.trace.request(scope["method"], route, status, (time.perf_counter() - began) * 1000, who, words, timed=not quiet)

        async def out(msg):
            nonlocal status
            if msg["type"] == "http.response.start":
                status = msg["status"]
                if not told and status < 400 and not quiet:
                    tell()
            elif not told and status >= 400:
                tell(_why(msg.get("body", b"")))
            await send(msg)

        try:
            await self.app(scope, receive, out)
        except Exception as e:
            made = self.trace.caught(f"{scope['method']} {path} broke", e, asked_by=who[:8])
            log.error("%s %s broke", scope["method"], path, exc_info=e, extra={"traced": True})
            if status:
                raise
            body = json.dumps({"detail": f"Something broke inside Pulsar ({type(e).__name__}). It's number {made['n']} in Settings, Debugging."}).encode()
            await send({"type": "http.response.start", "status": 500, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
