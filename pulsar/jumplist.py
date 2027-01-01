"""Windows: right-click Pulsar in the taskbar for your pinned playlists."""
from __future__ import annotations

import logging
import os
import re
import sys

log = logging.getLogger("pulsar.jumplist")

SAFE = re.compile(r"^(liked|playlist/[\w:-]{1,80}|home|look)$")
MOST = 8
# By its full name: Windows keeps it where the short one isn't looked for
WPF = "PresentationFramework, Version=4.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35"


def entries(library: list[dict]) -> list[tuple[str, str]]:
    """[(name, page)] for the taskbar: Liked Songs, then what you pinned, then your newest playlists."""
    out = [("Liked Songs", "liked")]
    lists = [p for p in library if SAFE.match(f"playlist/{p['id']}")]
    for p in sorted(lists, key=lambda p: (not p.get("pinned_at"), -(p.get("pinned_at") or p.get("updated_at") or 0))):
        out.append((p["name"], f"playlist/{p['id']}"))
    return out[:MOST]


def page_from(argv: list[str]) -> str | None:
    """The page a taskbar entry asks for: Pulsar.exe --go playlist/abc"""
    if "--go" in argv[:-1]:
        page = argv[argv.index("--go") + 1]
        return page if SAFE.match(page) else None
    return None


def files_from(argv: list[str]) -> list[str]:
    """Music files Pulsar was asked to open: Pulsar.exe "D:\\Music\\song.flac"."""
    from .sources.local import AUDIO_EXTS
    return [os.path.abspath(a) for a in argv[1:] if not a.startswith("-") and os.path.splitext(a)[1].lower() in AUDIO_EXTS and os.path.isfile(a)][:200]


def show(items: list[tuple[str, str]]) -> None:
    if os.name != "nt":
        return
    try:
        import clr  # pythonnet, which pywebview uses on Windows
        clr.AddReference(WPF)
        from System.Windows.Shell import JumpList, JumpTask
        frozen = getattr(sys, "frozen", False)
        jl = JumpList()
        for name, page in items:
            t = JumpTask()
            t.Title, t.CustomCategory, t.Description = name, "Playlists", f"Play {name}"
            t.ApplicationPath = sys.executable
            t.Arguments = f"{'' if frozen else '-m pulsar.desktop '}--go {page}"
            t.IconResourcePath = sys.executable
            jl.JumpItems.Add(t)
        jl.Apply()
    except Exception as e:
        log.info("No playlists in the taskbar menu: %s", e)
