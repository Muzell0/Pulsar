"""Updates: check, install, restart. Two kinds of Pulsar update themselves:

- The installed app (Pulsar-Setup.exe, mode "exe") reads latest.json from the
  rolling "Latest build" release on GitHub (tag "latest", rebuilt by
  .github/workflows/setup.yml). If it names a newer version, Pulsar downloads
  that release's Pulsar-Setup.exe, checks it against the SHA-256 fingerprint in
  latest.json, and runs it silently once Pulsar has closed. The setup opens the
  new version when it's done.
- A copy installed with install.bat (mode "git") is a git clone, so an update
  is `git pull` plus any new packages.

Settings, library and downloads live outside the app's own files, so updates
never touch them.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import shutil
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from . import __version__
from .config import FROZEN, PROJECT_ROOT

log = logging.getLogger("pulsar.update")

CHECK_EVERY = 6 * 60 * 60
NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # don't flash console windows on Windows
REPO = os.environ.get("PULSAR_REPO", "Muzell0/Pulsar")  # where releases come from
SETUP_NAME = "Pulsar-Setup.exe"
LATEST = f"https://github.com/{REPO}/releases/download/latest"  # the rolling "Latest build" release
HISTORY_FILE = PROJECT_ROOT / "pulsar" / "history.json"  # written at build time (installer/make_history.py)
# Silent install; Pulsar has already closed. /NOLAUNCH is added when you quit (don't reopen).
SETUP_ARGS = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"]


class UpdateError(Exception):
    pass


@dataclass
class UpdateStatus:
    mode: str = "none"          # git | exe | none
    branch: str | None = None
    commit: str | None = None
    commit_date: str | None = None
    behind: int = 0
    latest: str | None = None   # newest version on GitHub (installed app only)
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
        self._release: dict | None = None   # the newest release's installer: url, digest, version
        self.pending_installer: Path | None = None  # downloaded and checked, runs once Pulsar closes
        if FROZEN:
            self.status.mode = "exe"
            self.status.commit = f"v{__version__}"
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
        if self.status.mode not in ("git", "exe"):
            return self.status
        async with self._lock:
            self.status.checking = True
            try:
                await asyncio.to_thread(self._check_release if self.status.mode == "exe" else self._check_blocking)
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

    # ---- the installed app: GitHub releases ----------------------------------------
    def _get_json(self, url: str) -> dict:
        try:
            r = httpx.get(url, timeout=20, follow_redirects=True,
                          headers={"Accept": "application/vnd.github+json", "User-Agent": "Pulsar-updater"})
        except httpx.HTTPError:
            raise UpdateError("Couldn't reach GitHub. Check your internet connection.")
        if r.status_code == 404:
            raise UpdateError("There's no Pulsar build on GitHub yet.")
        if r.status_code in (403, 429):
            raise UpdateError("GitHub is asking Pulsar to slow down. Try again in an hour.")
        if r.status_code >= 400:
            raise UpdateError(f"GitHub answered with an error ({r.status_code}). Try again later.")
        return r.json()

    def _check_release(self) -> None:
        info = self._get_json(f"{LATEST}/latest.json")
        latest = str(info.get("version") or "").lstrip("v")
        self.status.latest = latest or None
        if not latest or not newer(latest, __version__):
            self.status.behind, self.status.incoming, self._release = 0, [], None
            return
        notes = [str(n) for n in info.get("notes") or [] if str(n).strip()]
        self._release = {"url": f"{LATEST}/{SETUP_NAME}", "digest": f"sha256:{info.get('sha256') or ''}", "version": latest}
        self.status.incoming = notes[:30] or [f"Pulsar {latest}"]
        self.status.behind = len(self.status.incoming)

    def _download_release(self) -> Path:
        rel = self._release
        if not rel:
            raise UpdateError("Check for updates first.")
        algo, _, want = rel["digest"].partition(":")
        if algo != "sha256" or not want:
            raise UpdateError("The newest build has no fingerprint to check the setup against, so Pulsar won't run it. "
                              "Download Pulsar-Setup.exe from GitHub instead.")
        dest = Path(tempfile.gettempdir()) / f"Pulsar-Setup-{rel['version']}.exe"
        part = dest.with_suffix(".part")
        h = hashlib.sha256()
        try:
            with httpx.stream("GET", rel["url"], timeout=60, follow_redirects=True,
                              headers={"User-Agent": "Pulsar-updater"}) as r:
                if r.status_code >= 400:
                    raise UpdateError(f"Downloading the update failed ({r.status_code}). Try again later.")
                with open(part, "wb") as out:
                    for chunk in r.iter_bytes(1 << 16):
                        h.update(chunk)
                        out.write(chunk)
        except httpx.HTTPError:
            part.unlink(missing_ok=True)
            raise UpdateError("The download was cut off. Check your internet connection and try again.")
        if h.hexdigest() != want.lower():
            part.unlink(missing_ok=True)
            raise UpdateError("The downloaded installer doesn't match GitHub's fingerprint, so Pulsar deleted it. Try again.")
        os.replace(part, dest)
        return dest

    def run_pending_installer(self, reopen: bool) -> bool:
        """Start the downloaded installer (call this as Pulsar exits). True if it started."""
        setup, self.pending_installer = self.pending_installer, None
        if not setup or not setup.exists():
            return False
        flags = (0x00000008 | 0x00000200) if os.name == "nt" else 0  # DETACHED_PROCESS | NEW_PROCESS_GROUP
        subprocess.Popen([str(setup), *SETUP_ARGS, *([] if reopen else ["/NOLAUNCH"])],
                         creationflags=flags, close_fds=True)
        log.info("Started the installer for the update%s.", "" if reopen else " (Pulsar stays closed)")
        return True

    def history(self, limit: int = 80) -> list[dict]:
        """What changed, newest first: one entry per update, with the version it belongs to."""
        if self.status.mode != "git":
            try:  # the installed app carries the list it was built with
                return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))[:limit]
            except (OSError, ValueError):
                return []
        try:
            return self._git_history(limit)
        except (UpdateError, OSError, subprocess.SubprocessError, ValueError):
            return []

    def _git_history(self, limit: int) -> list[dict]:
        """Each update belongs to the version main had when it landed there: a change made on a
        branch counts toward the version of the merge that brought it in, not the commit before it."""
        landed: list[str] = []          # updates, newest first, in the order they reached main
        version_of: dict[str, str | None] = {}
        # (the first commit has no parents, and str.strip() eats a trailing \x1f, so split on spaces)
        mains = [(ln.split(" ")[0], ln.split(" ")[1:]) for ln in self._run("log", "--first-parent", f"-n{limit}", "--format=%H %P").splitlines()]
        versions = self._versions_at([m[0] for m in mains])
        for sha, ps in mains:
            brought = [sha] if len(ps) < 2 else self._run("rev-list", "--no-merges", f"{ps[0]}..{ps[1]}").split()
            for c in brought:
                if c not in version_of:
                    version_of[c] = versions.get(sha)
                    landed.append(c)
            if len(landed) >= limit:
                break
        landed = landed[:limit]
        if not landed:
            return []
        raw = self._run("log", "--no-walk=unsorted", "--format=%x1e%H%x1f%h%x1f%cs%x1f%s%x1f%b", *landed)
        entries = []
        for chunk in raw.split("\x1e"):
            parts = chunk.strip("\n").split("\x1f")
            if len(parts) < 4:
                continue
            parts.append("")  # the oldest entry can lose its (empty) notes when the output is trimmed
            full, commit, date, subject, body = parts[:5]
            notes: list[str] = []
            for ln in body.splitlines():
                if ln.startswith(("- ", "* ")):
                    notes.append(ln[2:].strip())
                elif notes and ln.startswith("  ") and ln.strip():
                    notes[-1] += " " + ln.strip()  # a note that ran onto the next line
            entries.append({"commit": commit, "date": date, "subject": subject, "notes": notes, "version": version_of.get(full)})
        return entries

    def _versions_at(self, commits: list[str]) -> dict[str, str | None]:
        """The version number in pulsar/__init__.py at each commit, read in one go."""
        if not commits:
            return {}
        r = subprocess.run(
            [self.git, "cat-file", "--batch"], cwd=self.root, capture_output=True, timeout=60,
            input="".join(f"{c}:pulsar/__init__.py\n" for c in commits).encode(), creationflags=NO_WINDOW,
        )
        out, data, i = {}, r.stdout, 0
        for c in commits:
            nl = data.index(b"\n", i)
            head = data[i:nl].split()
            i = nl + 1
            if len(head) == 3 and head[1] == b"blob":
                size = int(head[2])
                m = re.search(r'__version__\s*=\s*"([^"]+)"', data[i:i + size].decode("utf-8", "replace"))
                out[c] = m.group(1) if m else None
                i += size + 1
            else:
                out[c] = None  # no version file yet
        return out

    async def apply(self) -> dict:
        if self.status.mode not in ("git", "exe"):
            raise UpdateError("This copy of Pulsar can't update itself. Install it with Pulsar-Setup.exe from GitHub.")
        async with self._lock:
            self.status.updating = True
            try:
                return await asyncio.to_thread(self._apply_blocking)
            finally:
                self.status.updating = False

    def _apply_blocking(self) -> dict:
        if self.status.mode == "exe":
            return self._apply_release()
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

    def _apply_release(self) -> dict:
        if not self._release:
            self._check_release()
        if not self._release:
            return {"updated": False, "files": 0, "installed_packages": False, "commit": self.status.commit, "will_restart": False}
        version = self._release["version"]
        self.pending_installer = self._download_release()
        # Pulsar closes, the installer runs, and it opens the new version (see desktop.py).
        return {"updated": True, "files": 0, "installed_packages": False, "commit": f"v{version}",
                "will_restart": bool(self.restart)}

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


def newer(a: str, b: str) -> bool:
    """Is version a newer than version b? ("0.12.0" > "0.11.1")"""
    def parts(v: str) -> tuple[int, ...]:
        return tuple(int(n) for n in re.findall(r"\d+", v)[:3])
    return parts(a) > parts(b)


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
    env = {**os.environ, "PULSAR_RESTARTED": "1", "PULSAR_RELAUNCHED": "1"}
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
