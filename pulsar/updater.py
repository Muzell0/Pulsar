"""Updates through git: check, pull, install new packages, restart.

Pulsar installed with install.bat is a git clone of your Pulsar repo, so an
update is just `git pull`. Nothing is downloaded from anywhere else.

Your settings, library and downloads are in %APPDATA%\\Pulsar (outside the app
folder), so updates never touch them.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import FROZEN, PROJECT_ROOT

log = logging.getLogger("pulsar.update")

CHECK_EVERY = 6 * 60 * 60
NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # don't flash console windows on Windows


class UpdateError(Exception):
    pass


@dataclass
class UpdateStatus:
    mode: str = "none"          # git | exe | none
    branch: str | None = None
    commit: str | None = None
    commit_date: str | None = None
    behind: int = 0
    incoming: list[str] = field(default_factory=list)  # commit messages you'd get
    dirty: bool = False
    checking: bool = False
    updating: bool = False
    last_checked: float | None = None
    error: str | None = None

    def public(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


class Updater:
    def __init__(self, root: Path = PROJECT_ROOT):
        self.root = root
        self.git = shutil.which("git")
        self.status = UpdateStatus()
        self.restart = None  # set by whatever launched Pulsar (desktop app or server)
        self._lock = asyncio.Lock()
        if FROZEN:
            self.status.mode = "exe"
        elif self.git and (root / ".git").exists():
            self.status.mode = "git"
            self._read_head()

    # ---- git plumbing ----------------------------------------------------------
    def _run(self, *args: str, timeout: int = 60) -> str:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        try:
            r = subprocess.run(
                [self.git, *args], cwd=self.root, capture_output=True, text=True,
                timeout=timeout, env=env, creationflags=NO_WINDOW,
            )
        except subprocess.TimeoutExpired:
            raise UpdateError("GitHub took too long to answer. Check your internet and try again.")
        if r.returncode != 0:
            msg = (r.stderr or r.stdout).strip().splitlines()
            raise UpdateError(_explain(msg[-1] if msg else f"git {args[0]} failed"))
        return r.stdout.strip()

    def _read_head(self) -> None:
        try:
            self.status.branch = self._run("rev-parse", "--abbrev-ref", "HEAD")
            self.status.commit = self._run("rev-parse", "--short", "HEAD")
            self.status.commit_date = self._run("log", "-1", "--format=%cs")
            self.status.dirty = bool(self._run("status", "--porcelain", "--untracked-files=no"))
        except UpdateError as e:
            self.status.error = str(e)

    # ---- public --------------------------------------------------------------------
    async def check(self) -> UpdateStatus:
        if self.status.mode != "git":
            return self.status
        async with self._lock:
            self.status.checking = True
            try:
                await asyncio.to_thread(self._check_blocking)
                self.status.error = None
            except UpdateError as e:
                self.status.error = str(e)
            finally:
                self.status.checking = False
                self.status.last_checked = time.time()
        return self.status

    def _check_blocking(self) -> None:
        self._run("fetch", "--quiet", "origin", timeout=90)
        self._read_head()
        upstream = "@{u}"
        try:
            self._run("rev-parse", upstream)
        except UpdateError:
            raise UpdateError("This copy isn't linked to a GitHub branch, so it can't update itself.")
        self.status.behind = int(self._run("rev-list", "--count", f"HEAD..{upstream}") or 0)
        log_lines = self._run("log", "--format=%s", f"HEAD..{upstream}") if self.status.behind else ""
        self.status.incoming = [line for line in log_lines.splitlines() if line][:30]

    def history(self, limit: int = 80) -> list[dict]:
        """What changed, newest first: one entry per update, with the version it belongs to."""
        if self.status.mode != "git":
            return []
        try:
            raw = self._run("log", "--no-merges", f"-n{limit}", "--format=%x1e%h%x1f%cs%x1f%s%x1f%b")
            bumps = self._run("log", "-p", "-U0", "--format=%x1e%h", "--", "pulsar/__init__.py")
        except UpdateError:
            return []
        version_at: dict[str, str] = {}  # commit that changed the version number -> the new number
        for chunk in bumps.split("\x1e"):
            lines = chunk.strip().splitlines()
            new = [ln.split('"')[1] for ln in lines[1:] if ln.startswith("+__version__") and ln.count('"') >= 2]
            if lines and new:
                version_at[lines[0].strip()] = new[0]
        entries = []
        for chunk in raw.split("\x1e"):
            parts = chunk.strip("\n").split("\x1f")
            if len(parts) < 3:
                continue
            parts.append("")  # the oldest entry can lose its (empty) notes when the output is trimmed
            commit, date, subject, body = parts[0], parts[1], parts[2], parts[3]
            notes: list[str] = []
            for ln in body.splitlines():
                if ln.startswith(("- ", "* ")):
                    notes.append(ln[2:].strip())
                elif notes and ln.startswith("  ") and ln.strip():
                    notes[-1] += " " + ln.strip()  # a note that ran onto the next line
            entries.append({"commit": commit, "date": date, "subject": subject, "notes": notes, "version": version_at.get(commit)})
        current = None  # oldest to newest: every update carries the version it shipped in
        for e in reversed(entries):
            current = e["version"] or current
            e["version"] = current
        return entries

    async def apply(self) -> dict:
        if self.status.mode != "git":
            raise UpdateError("This copy of Pulsar wasn't installed with install.bat, so it can't update itself.")
        async with self._lock:
            self.status.updating = True
            try:
                return await asyncio.to_thread(self._apply_blocking)
            finally:
                self.status.updating = False

    def _apply_blocking(self) -> dict:
        self._read_head()
        if self.status.dirty:
            raise UpdateError(
                "Files in the Pulsar folder were edited by hand, so git won't overwrite them. "
                "Run `git stash` in that folder (or undo the edits), then update again."
            )
        before = self._run("rev-parse", "HEAD")
        self._run("pull", "--ff-only", "--quiet", timeout=180)
        after = self._run("rev-parse", "HEAD")
        changed = self._run("diff", "--name-only", before, after).splitlines() if before != after else []
        deps = any(Path(f).name.startswith("requirements") for f in changed)
        if deps:
            self._install_requirements()
        self._read_head()
        self.status.behind, self.status.incoming = 0, []
        return {"updated": before != after, "files": len(changed), "installed_packages": deps,
                "commit": self.status.commit, "will_restart": bool(self.restart and before != after)}

    def _install_requirements(self) -> None:
        req = self.root / ("requirements-desktop.txt" if (self.root / "requirements-desktop.txt").exists() else "requirements.txt")
        python = Path(sys.executable)
        if python.name.lower() == "pythonw.exe":  # pip needs the console-less twin to report errors properly
            python = python.with_name("python.exe") if python.with_name("python.exe").exists() else python

        def pip(file: Path):
            return subprocess.run(
                [str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", str(file)],
                cwd=self.root, capture_output=True, text=True, timeout=900, creationflags=NO_WINDOW,
            )

        r = pip(req)
        if r.returncode != 0:
            tail = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["unknown error"]
            raise UpdateError(f"The code updated, but installing its new packages failed: {tail[0]}")
        whisper = self.root / "requirements-whisper.txt"
        if whisper.exists():  # optional: Whisper lyrics. Some Pythons can't have it yet; that's fine.
            w = pip(whisper)
            if w.returncode != 0:
                log.info("Whisper lyrics couldn't install on this Python: %s",
                         ((w.stderr or w.stdout).strip().splitlines() or ["unknown error"])[-1])

    async def background(self) -> None:
        """Check shortly after startup, then every few hours."""
        await asyncio.sleep(15)
        while True:
            await self.check()
            if self.status.behind:
                log.info("Update available: %d new change(s)", self.status.behind)
            await asyncio.sleep(CHECK_EVERY)


def _explain(msg: str) -> str:
    low = msg.lower()
    if "could not resolve host" in low or "unable to access" in low:
        return "Couldn't reach GitHub. Check your internet connection."
    if "authentication" in low or "terminal prompts disabled" in low or "403" in low:
        return "GitHub needs you to sign in. Open a terminal in the Pulsar folder and run `git pull` once."
    if "not possible to fast-forward" in low or "diverging" in low:
        return "This copy has its own commits that GitHub doesn't, so it can't update automatically."
    return msg.removeprefix("fatal: ").removeprefix("error: ")


def relaunch(module: str) -> None:
    """Start a fresh Pulsar that waits for this one to let go of the port."""
    env = {**os.environ, "PULSAR_RESTARTED": "1"}
    flags = (0x00000008 | 0x00000200) if os.name == "nt" else 0  # DETACHED_PROCESS | NEW_PROCESS_GROUP
    subprocess.Popen([sys.executable, "-m", module, *sys.argv[1:]], cwd=PROJECT_ROOT, env=env,
                     creationflags=flags, close_fds=True)


def wait_for_port(host: str, port: int, seconds: float = 25) -> None:
    """After an update restart, give the old Pulsar time to exit."""
    import socket

    if not os.environ.pop("PULSAR_RESTARTED", None):
        return
    end = time.time() + seconds
    while time.time() < end:
        try:  # still answering = the old Pulsar hasn't exited yet
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                pass
        except OSError:
            return
        time.sleep(0.25)
