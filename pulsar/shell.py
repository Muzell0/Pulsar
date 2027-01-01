"""Opening fast. Pulsar's page is over a hundred small files. Each has the version in its address (/v/<stamp>/js/main.js),
so a browser keeps them and doesn't ask again until something changed, and the page names every script up front,
so they're all fetched at once instead of each one being found in the last."""
from __future__ import annotations

import base64
import hashlib
import re
import time
from pathlib import Path

KINDS = {".js", ".css"}
IMPORT = re.compile(r"""^\s*(?:import|export)\b(?:[^;'"()]*?\bfrom)?\s*["'](\./[\w./-]+\.js)["']""", re.M)

# The scripts written inside a page itself, which are only let in by their fingerprint.
INLINE = re.compile(r"<script>(.*?)</script>", re.S)


def policy(html: str) -> str:
    """What a page of Pulsar's may run, so a song title or a message with code in it stays words.

    Its own files, the scripts written in the page, and YouTube's player for music videos. Pictures, sound and styles come
    from anywhere, as covers and themes do. eval stays allowed because the PC app's window talks to the page with it (pywebview)."""
    own = " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()}'" for s in INLINE.findall(html))
    return f"script-src 'self' 'unsafe-eval' blob: https://www.youtube.com https://s.ytimg.com {own}".rstrip() + "; object-src 'none'; base-uri 'self'"


class Shell:
    def __init__(self, folder: Path):
        self.folder = folder
        self._made: tuple[str, str] | None = None  # the stamp and the page it was made for
        self._seen = ("", 0.0)  # the stamp, and when it was worked out

    def stamp(self) -> str:
        """Changes when any file does (also while someone works on Pulsar with it open)."""
        if time.monotonic() - self._seen[1] < 1:  # one opening asks for every file at once
            return self._seen[0]
        h = hashlib.sha256()
        for f in sorted(self.folder.rglob("*")):
            if f.suffix in KINDS or f.name == "index.html":
                s = f.stat()
                h.update(f"{f.relative_to(self.folder).as_posix()} {s.st_mtime_ns} {s.st_size}\n".encode())
        self._seen = (h.hexdigest()[:12], time.monotonic())
        return self._seen[0]

    def scripts(self, first: str = "js/main.js") -> list[str]:
        """Every script the page needs to start, the first one first. Those only loaded when asked for aren't in it."""
        out, todo = [first], [first]
        while todo:
            f = todo.pop(0)
            for name in IMPORT.findall((self.folder / f).read_text("utf-8")):
                other = (Path(f).parent / name).as_posix()
                if other not in out:
                    out.append(other)
                    todo.append(other)
        return out

    def page(self) -> tuple[str, str]:
        """(stamp, index.html with stamped addresses)."""
        stamp = self.stamp()
        if self._made and self._made[0] == stamp:
            return self._made
        html = (self.folder / "index.html").read_text("utf-8")
        html = re.sub(r'(<link rel="stylesheet" href="|<script type="module" src=")(?!https?:|/)', rf"\g<1>v/{stamp}/", html)
        early = "".join(f'<link rel="modulepreload" href="v/{stamp}/{f}">' for f in self.scripts()[1:])
        self._made = (stamp, html.replace("</head>", f"  {early}\n</head>", 1))
        return self._made
