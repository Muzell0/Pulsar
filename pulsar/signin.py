"""Pulsar's own YouTube sign-in, for when YouTube asks to "confirm you're not a bot".

Two ways to get one, both ending up as a cookies.txt in Pulsar's data folder:
  - "Sign in here": the desktop app opens a small window on YouTube's sign-in
    page. Once you land back on youtube.com signed in, Pulsar copies the
    YouTube cookies out of that window and closes it (see desktop.py).
  - A cookies.txt exported from any browser with an extension, for when Google
    won't let you sign in inside an app window.

The file stays on this PC. yt-dlp gets a fresh in-memory copy for every song
(sources/tools.py), so it's never rewritten while songs load in parallel.
"""
from __future__ import annotations

import io
import logging
import time
from email.utils import parsedate_to_datetime
from pathlib import Path

log = logging.getLogger("pulsar.signin")

COOKIE_FILE = "youtube-cookies.txt"
# Cookies YouTube only sets once you're signed in (any one of them will do).
SIGNED_IN = {"LOGIN_INFO", "SID", "__Secure-1PSID", "__Secure-3PSID"}
SIGNIN_URL = "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F"
YOUTUBE_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com")


def cookie_path(data_dir: Path) -> Path:
    return Path(data_dir) / COOKIE_FILE


def signed_in(names) -> bool:
    return bool(set(names) & SIGNED_IN)


def _expires(value) -> int:
    """pywebview gives an HTTP date ("Wed, 17 Dec 2027 10:00:00 GMT"); 0 means a session cookie."""
    if not value:
        return 0
    try:
        ts = int(parsedate_to_datetime(str(value)).timestamp())
    except Exception:
        return 0
    return ts if ts > time.time() else 0


def to_netscape(cookies) -> str:
    """pywebview's cookies (a list of SimpleCookie) as a cookies.txt yt-dlp can read.

    Only YouTube's and Google's are kept: nothing from other sites goes in the file.
    """
    lines = ["# Netscape HTTP Cookie File", "# Pulsar's YouTube sign-in. Delete this file to sign out.", ""]
    for jar in cookies:
        for name, m in jar.items():
            domain = (m["domain"] or "").strip()
            if not domain.lstrip(".").endswith(("youtube.com", "google.com")):
                continue
            sub = "TRUE" if domain.startswith(".") else "FALSE"
            secure = "TRUE" if m["secure"] else "FALSE"
            lines.append("\t".join([domain, sub, m["path"] or "/", secure, str(_expires(m["expires"])), name, m.value]))
    return "\n".join(lines) + "\n"


def youtube_names(text: str) -> set[str]:
    """Names of the youtube.com cookies in a cookies.txt (yt-dlp's reader, which also
    accepts the #HttpOnly_ lines browser extensions write)."""
    from yt_dlp.cookies import YoutubeDLCookieJar

    jar = YoutubeDLCookieJar(io.StringIO(text))
    jar.load(ignore_discard=True, ignore_expires=True)
    return {c.name for c in jar if c.domain.lstrip(".").endswith("youtube.com")}


def check_text(text: str) -> tuple[bool, str]:
    if not text or not text.strip():
        return False, "That cookies file is empty."
    if len(text) > 2_000_000:
        return False, "That file is too big to be a cookies.txt."
    try:
        names = youtube_names(text)
    except Exception as e:
        return False, f"That doesn't look like a cookies.txt ({str(e)[:120]})."
    if not names:
        return False, "That cookies file has nothing from youtube.com. Export it while you're on youtube.com."
    if not signed_in(names):
        return False, "Those YouTube cookies aren't signed in. Sign in on youtube.com, then export again."
    return True, "Signed in to YouTube. Pulsar will use this sign-in when YouTube asks."


def load(data_dir: Path) -> str | None:
    p = cookie_path(data_dir)
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return None


def save(app_state, text: str) -> tuple[bool, str]:
    """Check a sign-in, keep it, and start using it right away."""
    from .config import save_settings
    from .sources import tools

    ok, msg = check_text(text)
    if not ok:
        return ok, msg
    st = app_state.settings
    p = cookie_path(st.data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(p)
    st.youtube_cookies = "pulsar"
    tools.set_cookie_text(text)
    save_settings(st)
    yt = getattr(app_state, "youtube", None)
    if hasattr(yt, "_cache"):
        yt._cache.clear()  # resolve again, signed in this time
    log.info("Saved a YouTube sign-in (%d cookies).", text.count("\n"))
    return True, msg


def sign_out(app_state) -> None:
    """Forget Pulsar's own sign-in (the file), and stop using it."""
    from .sources import tools

    try:
        cookie_path(app_state.settings.data_dir).unlink()
    except FileNotFoundError:
        pass
    tools.set_cookie_text(None)
