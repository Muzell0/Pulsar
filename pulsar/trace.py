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
SLOW_MS = 1500              # an answer this slow is written down even with Detail off
STALL, FROZEN = 0.4, 5.0    # seconds the app stood still: worth a line, and worth looking at what it was doing
LEVELS = ("debug", "info", "warn", "error")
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
        self._groups: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._out: queue.Queue = queue.Queue()
        self._writer: threading.Thread | None = None
        self._beat = 0.0
        self._watching = False
        self._load()

    # ---- writing ----
    def note(self, kind: str, what: str, level: str = "info", **data) -> dict | None:
        """kind: request, error, player, device, start, stall, log, mark... `what` is one readable line."""
        if level == "debug" and not self.detail:
            return None
        e = {"n": 0, "at": round(self.clock(), 3), "kind": kind, "level": level, "what": hide(str(what)[:600])}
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

    def caught(self, what: str, err: BaseException, **data) -> dict | None:
        where = traceback.extract_tb(err.__traceback__)
        mine = next((f for f in reversed(where) if "pulsar" in f.filename.replace("\\", "/").split("/")), where[-1] if where else None)
        at = f" at {Path(mine.filename).name}:{mine.lineno} ({mine.name})" if mine else ""
        return self.note("error", f"{what}: {type(err).__name__}: {err}{at}", "error",
                         stack="".join(traceback.format_exception(type(err), err, err.__traceback__))[-4000:], **data)

    def _group(self, e: dict) -> None:
        """The same problem again is one line with a count."""
        key = f"{e['kind']}|{re.sub(r'[0-9a-f]{8,}|[0-9]+|yt:[\w-]+', '#', e['what'])[:160]}"
        g = self._groups.setdefault(key, {"key": key, "kind": e["kind"], "level": e["level"], "what": e["what"], "count": 0, "first": e["at"]})
        g.update(count=g["count"] + 1, last=e["at"], what=e["what"], data=e.get("data"), n=e["n"])
        if len(self._groups) > 300:
            self._groups.pop(min(self._groups, key=lambda k: self._groups[k]["last"]))

    @property
    def path(self) -> Path:
        return self.folder / "trace.jsonl"

    def _write(self) -> None:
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
            except OSError:
                pass  # a full disk mustn't take the music down with it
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
                self.n += 1
                self.events.append({**e, "n": self.n, "before": True})
            except (ValueError, TypeError):
                continue
        for e in self.events:
            if e["level"] in ("warn", "error"):
                self._group(e)

    def clear(self) -> None:
        with self._lock:
            self.events.clear()
            self._groups.clear()
            self.routes.clear()
        for i in range(FILES):
            (self.folder / (f"trace.{i}.jsonl" if i else "trace.jsonl")).unlink(missing_ok=True)

    # ---- starting, and stopping properly ----
    def step(self, what: str) -> None:
        """One part of starting is done."""
        at = round((time.perf_counter() - BORN) * 1000)
        self.steps.append((what, at))

    def opened(self) -> None:
        """Pulsar runs. If the last run never said goodbye, it crashed (or the PC went off): say so, with what's known."""
        self.folder.mkdir(parents=True, exist_ok=True)
        flag, crash = self.folder / "running.json", self.folder / "crash.txt"
        try:
            was = json.loads(flag.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            was = None
        try:
            stack = crash.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            stack = ""
        if was:
            self.note("crash", f"Pulsar {was.get('version', '')} didn't close properly last time" + (", it crashed" if stack else ""),
                      "error" if stack else "warn", stack=stack[-4000:], started=was.get("at"))
        flag.write_text(json.dumps({"pid": os.getpid(), "version": self.version, "at": self.clock()}), encoding="utf-8")
        try:
            self._crash = crash.open("w", encoding="utf-8")
            faulthandler.enable(self._crash)
        except (OSError, ValueError, RuntimeError):
            pass
        self.note("start", f"Pulsar {self.version} started in {self.steps[-1][1] if self.steps else 0} ms", system=self.system(),
                  steps={k: v for k, v in self.steps})

    def closed(self) -> None:
        self.note("start", "Pulsar closed")
        self.flush()
        (self.folder / "running.json").unlink(missing_ok=True)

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
                if (late := self._beat - before - 0.5) > STALL:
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
    def request(self, method: str, route: str, status: int, ms: float, who: str = "") -> None:
        self.routes.setdefault(f"{method} {route}", collections.deque(maxlen=200)).append(ms)
        level = "error" if status >= 500 else "warn" if ms > SLOW_MS * 4 else "info" if status >= 400 or ms > SLOW_MS else "debug"
        self.note("request", f"{method} {route} answered {status} in {ms:.0f} ms", level, device=who[:8])

    def speed(self) -> list[dict]:
        out = []
        for route, times in list(self.routes.items()):
            t = sorted(times)
            out.append({"route": route, "count": len(t), "usual": round(t[len(t) // 2]), "slow": round(t[min(len(t) - 1, int(len(t) * .95))]), "worst": round(t[-1])})
        return sorted(out, key=lambda r: -r["slow"])

    # ---- devices ----
    def from_device(self, who: str, name: str, about: dict, events: list[dict]) -> None:
        d = self.devices.setdefault(who, {"id": who[:8], "since": self.clock()})
        d.update(name=name, seen=self.clock(), about=_clean(about, 300))
        while len(self.devices) > 40:
            self.devices.pop(min(self.devices, key=lambda k: self.devices[k]["seen"]))
        for e in events:
            if e["kind"] == "sound":
                d.setdefault("starts", collections.deque(maxlen=60)).append(e.get("ms") or 0)
            data = {k: v for k, v in e.items() if k not in ("kind", "what", "level", "at")}
            if e["level"] != "debug" or self.detail:
                self.note(e["kind"], e["what"], e["level"], device=name, **data)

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

    def find(self, after: int = 0, kind: str = "", level: str = "", q: str = "", limit: int = 300) -> list[dict]:
        floor, words = LEVELS.index(level) if level in LEVELS else 0, q.lower().split()
        with self._lock:
            rows = list(self.events)
        got = [e for e in rows if e["n"] > after and (not kind or e["kind"] == kind) and LEVELS.index(e["level"]) >= floor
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
        marks = [e for e in self.events if e["kind"] == "mark"][-5:]
        for m in marks:
            near = [e for e in self.events if m["at"] - 90 <= e["at"] <= m["at"] + 20]
            out += ["", f"## Marked: {m['what']} ({when(m['at'])})", "```", *[line(e) for e in near[-80:]], "```"]
        out += ["", "## Slowest answers", *[f"- {r['route']}: usually {r['usual']} ms, slow {r['slow']} ms, worst {r['worst']} ms, {r['count']} times" for r in self.speed()[:12]]]
        out += ["", "## Last events", "```", *[line(e) for e in list(self.events)[-150:]], "```"]
        return unname("\n".join(out))  # a friend's name may be in lines from before you were friends


BORN = time.perf_counter()


class LogTap(logging.Handler):
    """Warnings and errors any part of Pulsar logs, in the same list. One for the whole program; it writes to the newest Trace."""
    trace = None  # weakref to a Trace

    def emit(self, r: logging.LogRecord) -> None:
        t = LogTap.trace and LogTap.trace()
        if not t or r.name == log.name or getattr(r, "traced", False):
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


# ---- who Pulsar talks to ----
WHO = [("googlevideo.com", "YouTube", "The songs themselves"), ("music.youtube.com", "YouTube Music", "Searching, artists, albums and radio"), ("youtube.com", "YouTube", "Looking songs up"),
       ("ytimg.com", "YouTube", "Covers"), ("googleusercontent.com", "YouTube Music", "Covers"), ("ggpht.com", "YouTube", "Pictures of artists"), ("sndcdn.com", "SoundCloud", "Songs and covers"), ("soundcloud.com", "SoundCloud", "Searching and songs"),
       ("spotify.com", "Spotify", "Your playlists and the Spotify app"), ("scdn.co", "Spotify", "Covers"), ("lrclib.net", "LRCLIB", "Lyrics"), ("musicbrainz.org", "MusicBrainz", "Credits, labels and dates"),
       ("coverartarchive.org", "Cover Art Archive", "Covers"), ("ntfy.sh", "ntfy", "Locked notes between you and your friends"), ("github.com", "GitHub", "Pulsar's own updates"), ("githubusercontent.com", "GitHub", "Pulsar's own updates"),
       ("pypi.org", "PyPI", "YouTube helper updates"), ("pythonhosted.org", "PyPI", "YouTube helper updates"), ("audioscrobbler.com", "Last.fm", "Saving your plays"), ("listenbrainz.org", "ListenBrainz", "Saving your plays"),
       ("setlist.fm", "setlist.fm", "Setlists"), ("bandsintown.com", "Bandsintown", "Concerts"), ("ticketmaster.com", "Ticketmaster", "Concerts"), ("itunes.apple.com", "Apple", "Finding podcasts and dates"), ("deezer.com", "Deezer", "Bringing in playlists"),
       ("push.apple.com", "Apple", "Notifications to your iPhone"), ("fcm.googleapis.com", "Google", "Notifications to your phone"), ("open-meteo.com", "Open-Meteo", "The weather"), ("huggingface.co", "Hugging Face", "The lyrics maker, once"),
       ("api.anthropic.com", "Claude", "What you asked, with your own key"), ("wikipedia.org", "Wikipedia", "About artists"), ("tidal.com", "TIDAL", "Your TIDAL library"), ("shazam.com", "Shazam", "Naming a song it heard")]


class Calls:
    """Counts each connection Pulsar opens to somewhere else, by asking Python itself, so nothing is missed."""

    def __init__(self):
        self.hosts: dict[str, dict] = {}
        self.since = time.time()

    def seen(self, host: str) -> None:
        if not host or host in ("localhost", "0.0.0.0", "::") or host.startswith(("127.", "::1", "192.168.", "10.", "fe80")) or "." not in host:
            return
        h = self.hosts.setdefault(host, {"count": 0, "first": time.time()})
        h["count"] += 1
        h["last"] = time.time()
        if len(self.hosts) > 500:
            self.hosts.pop(min(self.hosts, key=lambda k: self.hosts[k]["last"]))

    def list(self) -> list[dict]:
        out: dict[tuple, dict] = {}
        for host, h in list(self.hosts.items()):
            _, who, why = next((w for w in WHO if host == w[0] or host.endswith("." + w[0])), (None, host, ""))
            g = out.setdefault((who, why), {"who": who, "why": why, "count": 0, "last": 0, "hosts": []})
            g["count"] += h["count"]
            g["last"] = max(g["last"], h["last"])
            g["hosts"].append(host)
        return sorted(out.values(), key=lambda g: -g["last"])


CALLS = Calls()
_hooked = False


def watch_calls() -> None:
    global _hooked
    if _hooked:
        return
    _hooked = True

    def hook(event, args):
        if event == "socket.getaddrinfo":
            try:
                host = args[0]
                CALLS.seen((host.decode() if isinstance(host, bytes) else host or "").lower())
            except Exception:
                pass
    sys.addaudithook(hook)


# ---- between the visitor and the app ----
class Watch:
    """Times every answer, and turns a crash in one into a line in the list and words on the screen."""

    def __init__(self, app, trace: Trace):
        self.app, self.trace = app, trace

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api"):
            return await self.app(scope, receive, send)
        began, status, path = time.perf_counter(), 0, scope["path"]
        who = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"x-pulsar-client"), "")

        async def out(msg):
            nonlocal status
            if msg["type"] == "http.response.start":
                status = msg["status"]
                if not path.startswith(QUIET):
                    route = getattr(scope.get("route"), "path", None) or re.sub(r"/[^/]{12,}|:[^/]+", "/…", path)
                    self.trace.request(scope["method"], route, status, (time.perf_counter() - began) * 1000, who)
            await send(msg)

        try:
            await self.app(scope, receive, out)
        except Exception as e:
            made = self.trace.caught(f"{scope['method']} {path} broke", e, device=who[:8])
            log.error("%s %s broke", scope["method"], path, exc_info=e, extra={"traced": True})
            if status:
                raise
            body = json.dumps({"detail": f"Something broke inside Pulsar ({type(e).__name__}). It's number {made['n']} in Settings, Debugging."}).encode()
            await send({"type": "http.response.start", "status": 500, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
