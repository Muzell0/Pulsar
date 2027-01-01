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
EARLY = f"https://github.com/{REPO}/releases/download/early"    # test builds, for whoever turns them on
KEEP_VERSIONS = 2  # setups kept on this PC: the one that's running and the one before it
BUILD_FILE = PROJECT_ROOT / "pulsar" / "build.json"  # {"built": when, "early": bool}, written at build time
HISTORY_FILE = PROJECT_ROOT / "pulsar" / "history.json"  # written at build time (installer/make_history.py)
# Silent install; Pulsar has already closed. /NOLAUNCH is added when you quit (don't reopen).
SETUP_ARGS = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"]


class UpdateError(Exception):
    pass


class WrongFingerprint(UpdateError):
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
    back: str | None = None     # the version Go back leads to
    early: bool = False         # test builds too
    held: bool = False          # you went back from this one: it doesn't install by itself

    def public(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


class Updater:
    def __init__(self, root: Path = PROJECT_ROOT, keep: Path | None = None):
        self.root = root
        self.keep = keep  # where older versions wait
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
        self.build = _read_json(BUILD_FILE)
        self.status.early = bool(self._notes().get("early"))
        self.status.back = self._back_to()

    # ---- git plumbing ----------------------------------------------------------
    def _run(self, *args: str, timeout: int = 60) -> str:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        try:
            r = subprocess.run(
                [self.git, *args], cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace",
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
        self.status.held = bool(self.status.behind) and self._notes().get("held") == self._run("rev-parse", upstream)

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
        try:
            d = r.json()
        except ValueError:
            d = None
        if not isinstance(d, dict):  # a hotel's sign-in page, for one
            raise UpdateError("Something answered in GitHub's place. Check that your internet works, and try again.")
        return d

    def _check_release(self) -> None:
        info, where = self._get_json(f"{LATEST}/latest.json"), LATEST
        mine = int(self.build.get("built") or 0)
        if self.status.early:
            try:
                test = self._get_json(f"{EARLY}/latest.json")
                if int(test.get("built") or 0) > int(info.get("built") or 0):
                    info, where = test, EARLY
            except UpdateError:
                pass  # no test build right now
        latest = str(info.get("version") or "").lstrip("v")
        if latest == __version__ and int(info.get("built") or 0) == mine:
            self._keep_own(info, where)
        self.status.latest = latest or None
        # A test build can have the same number as what you have: then the later one is the newer one.
        later = latest == __version__ and int(info.get("built") or 0) > mine and (where == EARLY or self.build.get("early"))
        if not latest or not (newer(latest, __version__) or later):
            self.status.behind, self.status.incoming, self._release = 0, [], None
            return
        notes = [str(n) for n in info.get("notes") or [] if str(n).strip()]
        self._release = {"url": f"{where}/{SETUP_NAME}", "digest": f"sha256:{info.get('sha256') or ''}", "version": latest, "built": info.get("built")}
        self.status.held = self._notes().get("held") == self._name(self._release)
        self.status.incoming = notes[:30] or [f"Pulsar {latest}"]
        self.status.behind = len(self.status.incoming)

    def _download_release(self, rel: dict | None = None) -> Path:
        rel = rel or self._release
        if not rel:
            raise UpdateError("Check for updates first.")
        algo, _, want = rel["digest"].partition(":")
        if algo != "sha256" or not want:
            raise UpdateError("The newest build has no fingerprint to check the setup against, so Pulsar won't run it. "
                              "Download Pulsar-Setup.exe from GitHub instead.")
        dest = self._setup_of(rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if self._is_here(dest, want):  # it came in earlier, ready for when you quit
            dest.with_suffix(".sha256").write_text(want.lower())
            return dest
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
            raise WrongFingerprint("The downloaded installer doesn't match GitHub's fingerprint, so Pulsar deleted it. Try again.")
        os.replace(part, dest)
        dest.with_suffix(".sha256").write_text(want.lower())
        self._tidy_versions()
        return dest

    @staticmethod
    def _is_here(setup: Path, want: str) -> bool:
        try:
            return hashlib.sha256(setup.read_bytes()).hexdigest() == want.lower()
        except OSError:
            return False

    async def fetch_ahead(self) -> None:
        """Install updates when I quit: the download happens now, while Pulsar runs, so closing it is quick."""
        async with self._lock:
            if self.status.mode != "exe" or not self._release or self.status.held:
                return
            try:
                await asyncio.to_thread(self._download_release)
            except (UpdateError, OSError) as e:
                log.info("The update couldn't be downloaded ahead: %s", e)

    def install_waiting(self) -> bool:
        """As Pulsar closes: the update that's already on this PC, without asking the internet for anything."""
        if not self.status.behind or self.status.held or self.pending_installer:
            return False
        if self.status.mode == "git":
            return self._apply_blocking(fetched=True)["updated"]
        if not self._release:
            return False
        setup = self._setup_of(self._release)
        if not self._is_here(setup, self._release["digest"].partition(":")[2]):
            return False
        self._note(ran_before=self._mine())
        self.pending_installer = setup
        return True

    def _setup_of(self, rel: dict) -> Path:
        return (self.keep or Path(tempfile.gettempdir())) / f"Pulsar-Setup-{self._name(rel)}.exe"

    # ---- going back ----------------------------------------------------------------
    @staticmethod
    def _name(rel: dict) -> str:
        return f"{rel['version']}-{rel['built']}" if rel.get("built") else str(rel["version"])

    def _mine(self) -> str:
        return self._name({"version": __version__, "built": self.build.get("built")})

    def _notes(self) -> dict:
        return _read_json(self.keep / "notes.json") if self.keep else {}

    def _note(self, **changes) -> None:
        if self.keep:
            self.keep.mkdir(parents=True, exist_ok=True)
            (self.keep / "notes.json").write_text(json.dumps({**self._notes(), **changes}), encoding="utf-8")

    def _setups(self) -> list[Path]:
        """Kept setups older than this version: the one that ran before it first, then the newest. None you went back from."""
        if not self.keep or not self.keep.is_dir():
            return []
        notes = self._notes()
        before, no = notes.get("ran_before"), notes.get("rejected") or []
        mine, out = (_parts(__version__), int(self.build.get("built") or 0)), []
        for p in self.keep.glob("Pulsar-Setup-*.exe"):
            name = p.stem.removeprefix("Pulsar-Setup-")
            v, _, built = name.partition("-")
            if (at := (_parts(v), int(built or 0))) < mine and name not in no and p.with_suffix(".sha256").is_file():
                out.append((name == before, at, p))
        return [p for *_, p in sorted(out, reverse=True)]

    def _back_to(self) -> str | None:
        if self.status.mode == "git":
            return (self._notes().get("before") or {}).get("version")
        found = self._setups()
        return found[0].stem.removeprefix("Pulsar-Setup-").partition("-")[0] if found else None

    def _keep_own(self, info: dict, where: str) -> None:
        """Keeps the setup of the version that's running, so the next one can be undone."""
        rel = {"url": f"{where}/{SETUP_NAME}", "digest": f"sha256:{info.get('sha256') or ''}", "version": __version__, "built": info.get("built")}
        if not self.keep or (self.keep / f"Pulsar-Setup-{self._name(rel)}.exe").exists():
            return
        try:
            self._download_release(rel)
        except (UpdateError, OSError) as e:
            log.info("Couldn't keep this version's setup: %s", e)

    def forget_setups(self) -> None:
        """Frees the space older versions take. Which ones you went back from is still known."""
        for p in self.keep.glob("Pulsar-Setup-*") if self.keep else []:
            if p != self.pending_installer:
                p.unlink(missing_ok=True)
        self.status.back = self._back_to()

    def _tidy_versions(self) -> None:
        if not self.keep:
            return
        no = self._notes().get("rejected") or []
        # The one that's running always stays, however old its file is: after an update it's the way back.
        worth = lambda p: (p.stem.removeprefix("Pulsar-Setup-") == self._mine(), p.stem.removeprefix("Pulsar-Setup-") not in no, p.stat().st_mtime)  # noqa: E731
        kept = sorted(self.keep.glob("Pulsar-Setup-*.exe"), key=worth, reverse=True)
        # An update that waits until you quit doesn't count: the way back from this version stays too.
        waiting = self._setup_of(self._release) if self._release else None
        for p in [p for p in kept if p != waiting][KEEP_VERSIONS:]:
            p.unlink(missing_ok=True)
            p.with_suffix(".sha256").unlink(missing_ok=True)
        self.status.back = self._back_to()

    def set_early(self, on: bool) -> None:
        self._note(early=on)
        self.status.early = on

    def go_back(self) -> dict:
        """The version from before the last update. Your library stays as it is: older versions leave alone what they don't know."""
        if self.status.mode == "git":
            before = self._notes().get("before")
            if not before:
                raise UpdateError("There's no earlier version to go back to yet.")
            self._read_head()
            if self.status.dirty:
                raise UpdateError("Files in the Pulsar folder were edited by hand, so git won't overwrite them.")
            held = self._run("rev-parse", "HEAD")
            changed = self._run("diff", "--name-only", before["commit"], held).splitlines()
            self._run("reset", "--keep", before["commit"])
            if any(Path(f).name.startswith("requirements") for f in changed):
                self._install_requirements()
            self._note(before=None, held=held)
        else:
            setups = self._setups()
            if not setups:
                raise UpdateError("There's no earlier version kept on this PC yet. From the next update on, there will be.")
            setup = setups[0]
            if hashlib.sha256(setup.read_bytes()).hexdigest() != setup.with_suffix(".sha256").read_text().strip():
                raise UpdateError("The older version's setup got damaged, so Pulsar won't run it.")
            self._note(held=self._mine(), rejected=[*(r for r in self._notes().get("rejected") or [] if r != self._mine()), self._mine()][-20:])
            self.pending_installer = setup
        return {"version": self.status.back, "will_restart": bool(self.restart)}

    def run_pending_installer(self, reopen: bool) -> bool:
        """Start the downloaded installer (call this as Pulsar exits). True if it started."""
        setup, self.pending_installer = self.pending_installer, None
        if not setup or not setup.exists():
            return False
        flags = (0x00000008 | 0x00000200) if os.name == "nt" else 0  # DETACHED_PROCESS | NEW_PROCESS_GROUP
        # /OLDPID: a Pulsar with another number was opened while this one closed, so the setup opens it again after.
        subprocess.Popen([str(setup), *SETUP_ARGS, f"/LOG={setup.with_name('setup.log')}", f"/OLDPID={os.getpid()}", *([] if reopen else ["/NOLAUNCH"])],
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

    def _apply_blocking(self, fetched: bool = False) -> dict:
        if self.status.mode == "exe":
            return self._apply_release()
        self._read_head()
        if self.status.dirty:
            raise UpdateError(
                "Files in the Pulsar folder were edited by hand, so git won't overwrite them. "
                "Run `git stash` in that folder (or undo the edits), then update again."
            )
        before = self._run("rev-parse", "HEAD")
        self._run(*(("merge", "--ff-only", "--quiet", "@{u}") if fetched else ("pull", "--ff-only", "--quiet")), timeout=180)
        after = self._run("rev-parse", "HEAD")
        if before != after:
            self._note(before={"commit": before, "version": self._versions_at([before]).get(before)}, held=None)
        changed = self._run("diff", "--name-only", before, after).splitlines() if before != after else []
        deps = any(Path(f).name.startswith("requirements") for f in changed)
        if deps:
            self._install_requirements()
        self._read_head()
        self.status.behind, self.status.incoming = 0, []
        return {"updated": before != after, "files": len(changed), "installed_packages": deps,
                "commit": self.status.commit, "will_restart": bool(self.restart and before != after)}

    def _apply_release(self) -> dict:
        self._check_release()  # always: a newer build may have replaced the one that was found hours ago
        if not self._release:
            return {"updated": False, "files": 0, "installed_packages": False, "commit": self.status.commit, "will_restart": False}
        # You're choosing this one, also when you went back from it before.
        self._note(ran_before=self._mine(), rejected=[r for r in self._notes().get("rejected") or [] if r != self._name(self._release)])
        try:
            self.pending_installer = self._download_release()
        except WrongFingerprint:  # a new build went up in the middle of this: look again, once
            old = self._release["digest"]
            self._check_release()
            if not self._release or self._release["digest"] == old:
                raise
            self.pending_installer = self._download_release()
        version = self._release["version"]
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

    async def background(self, ahead=lambda: False) -> None:
        """Check shortly after startup, then every few hours. `ahead`: whether updates install when you quit."""
        await asyncio.sleep(15)
        while True:
            await self.check()
            if self.status.behind:
                log.info("Update available: %d new change(s)", self.status.behind)
                if ahead():
                    await self.fetch_ahead()
            await asyncio.sleep(CHECK_EVERY)


def _parts(v: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", v)[:3])


def newer(a: str, b: str) -> bool:
    """Is version a newer than version b? ("0.12.0" > "0.11.1")"""
    return _parts(a) > _parts(b)


def _read_json(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _explain(msg: str) -> str:
    low = msg.lower()
    if "could not resolve host" in low or "unable to access" in low:
        return "Couldn't reach GitHub. Check your internet connection."
    if "authentication" in low or "terminal prompts disabled" in low or "403" in low:
        return "GitHub needs you to sign in. Open a terminal in the Pulsar folder and run `git pull` once."
    if "not possible to fast-forward" in low or "diverging" in low:
        return "This copy has its own commits that GitHub doesn't, so it can't update automatically."
    return msg.removeprefix("fatal: ").removeprefix("error: ")


def relaunch(module: str, args: list[str] | None = None) -> None:
    """Start a fresh Pulsar that waits for this one to let go of the port. The installed app is a program of its own (no
    Python to hand a module to), and its starter has to know this isn't one of its helpers."""
    env = {**os.environ, "PULSAR_RESTARTED": "1", "PULSAR_RELAUNCHED": "1", **({"PYINSTALLER_RESET_ENVIRONMENT": "1"} if FROZEN else {})}
    flags = (0x00000008 | 0x00000200) if os.name == "nt" else 0  # DETACHED_PROCESS | NEW_PROCESS_GROUP
    subprocess.Popen([sys.executable, *([] if FROZEN else ["-m", module]), *(sys.argv[1:] if args is None else args)],
                     cwd=Path(sys.executable).parent if FROZEN else PROJECT_ROOT, env=env, creationflags=flags, close_fds=True)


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
