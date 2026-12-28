"""Build-time helper for the installer (run from the repo root, in a full git clone).

    python installer/make_history.py                                writes pulsar/history.json
    python installer/make_history.py --notes                        prints this version's notes
    python installer/make_history.py --latest dist/Pulsar-Setup.exe  writes dist/latest.json

latest.json goes on the rolling "Latest build" release next to Pulsar-Setup.exe. Pulsar's
updater reads it: {"version", "sha256" of the setup, "notes": [what's new in this version]}.

The installed app has no git, so Settings > Version history reads history.json instead.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pulsar import __version__  # noqa: E402
from pulsar.updater import BUILD_FILE, HISTORY_FILE, Updater  # noqa: E402


def built() -> int:
    """When the newest change in this build was made: later builds have a higher number."""
    return int(subprocess.run(["git", "log", "-1", "--format=%ct"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip())


def main() -> None:
    up = Updater(ROOT)
    if up.status.mode != "git":
        sys.exit("Run this in a git clone of Pulsar (with full history).")
    entries = up.history(400)
    notes = [n for e in entries if e["version"] == __version__ for n in (e["notes"] or [e["subject"]])]
    if "--latest" in sys.argv:
        setup = Path(sys.argv[sys.argv.index("--latest") + 1])
        digest = hashlib.sha256(setup.read_bytes()).hexdigest()
        out = setup.with_name("latest.json")
        out.write_text(json.dumps({"version": __version__, "built": built(), "sha256": digest, "notes": notes[:30]}, indent=1), encoding="utf-8")
        print(f"Wrote {out} for Pulsar {__version__} ({digest[:12]}...)")
        return
    if "--notes" in sys.argv:
        print("\n".join(f"- {n}" for n in notes) or f"- Pulsar {__version__}")
        print("\n**Install:** download Pulsar-Setup.exe below and run it. Windows may say 'Windows protected your PC': "
              "click More info, then Run anyway. You can delete the setup file afterwards.")
        return
    HISTORY_FILE.write_text(json.dumps(entries, indent=1), encoding="utf-8")
    BUILD_FILE.write_text(json.dumps({"built": built(), "early": bool(os.environ.get("PULSAR_EARLY"))}), encoding="utf-8")
    print(f"Wrote {len(entries)} entries to {HISTORY_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
