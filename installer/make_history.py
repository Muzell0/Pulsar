"""Build-time helper for the installer (run from the repo root, in a full git clone).

    python installer/make_history.py            writes pulsar/history.json
    python installer/make_history.py --notes    prints this version's notes (the GitHub release text)

The installed app has no git, so Settings > Version history reads history.json instead.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pulsar import __version__  # noqa: E402
from pulsar.updater import HISTORY_FILE, Updater  # noqa: E402


def main() -> None:
    up = Updater(ROOT)
    if up.status.mode != "git":
        sys.exit("Run this in a git clone of Pulsar (with full history).")
    entries = up.history(400)
    if "--notes" in sys.argv:
        notes = [n for e in entries if e["version"] == __version__ for n in (e["notes"] or [e["subject"]])]
        print("\n".join(f"- {n}" for n in notes) or f"- Pulsar {__version__}")
        print("\n**Install:** download PulsarSetup.exe below and open it. Pulsar updates itself after that.")
        return
    HISTORY_FILE.write_text(json.dumps(entries, indent=1), encoding="utf-8")
    print(f"Wrote {len(entries)} entries to {HISTORY_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
