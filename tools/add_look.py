"""Puts a look somebody shared into the gallery.

The gallery's Share button opens an issue on GitHub with the look's code in it. Copy the issue's text into a file (or
pipe it in), and this checks the code, adds it to pulsar/web/looks.json and shows what it looks like there:

    python tools/add_look.py issue.txt --name "Velvet Room" --by someone

Every Pulsar picks it up from the repository within half a day, without an update."""
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path

GALLERY = Path(__file__).resolve().parents[1] / "pulsar" / "web" / "looks.json"
CODE = re.compile(r"pulsar-look:([A-Za-z0-9+/=_-]+)")
HEX = re.compile(r"#[0-9a-f]{6}", re.I)
MOST = 6000  # the same as pulsar/looks.py: a longer one wouldn't be shown


class NotALook(Exception):
    pass


def read(text: str) -> dict:
    """The look in an issue's text, with its colors checked."""
    m = CODE.search(text)
    if not m:
        raise NotALook("There's no look code in that. It starts with pulsar-look:")
    try:
        look = json.loads(base64.b64decode(m[1].replace("-", "+").replace("_", "/") + "=" * (-len(m[1]) % 4)).decode("utf-8"))
    except ValueError:
        raise NotALook("The code is cut off or changed somewhere. Ask for it again.") from None
    if not isinstance(look, dict) or not isinstance(look.get("theme"), str):
        raise NotALook("The code opens, but there's no look in it")
    mine = look.get("mine")
    if mine is not None:
        colors = mine.get("colors") if isinstance(mine, dict) else None
        if not isinstance(colors, dict) or not all(isinstance(v, str) and HEX.fullmatch(v) for v in colors.values()) or not {"night", "star", "beam"} <= set(colors):
            raise NotALook("Its colors aren't all written like #1db954")
    if len(json.dumps(look)) >= MOST:
        raise NotALook("It's too long to be a look")
    return look


def add(text: str, name: str, by: str, gallery: Path = GALLERY) -> dict:
    look, all_ = read(text), json.loads(gallery.read_text("utf-8"))
    name, by = " ".join(name.split())[:60], " ".join(by.split())[:40]
    if not name:
        raise NotALook("Give it a name with --name")
    if any(x["name"].lower() == name.lower() for x in all_):
        raise NotALook(f"There's a {name} in the gallery already. Pick another name with --name.")
    if any(x.get("look") == look for x in all_):
        raise NotALook("That look is in the gallery already")
    entry = {"name": name, "by": by, "look": look}
    rows = [json.dumps(x, ensure_ascii=False) for x in (*all_, entry)]  # one look a line, as it is now
    gallery.write_text("[\n  " + ",\n  ".join(rows) + "\n]\n", "utf-8", newline="\n")
    return entry


def main() -> int:
    p = argparse.ArgumentParser(description="Adds a shared look to the gallery")
    p.add_argument("file", nargs="?", help="the issue's text (left out: paste it in)")
    p.add_argument("--name", default="", help="what it's called in the gallery (the issue's title says)")
    p.add_argument("--by", default="", help="who made it")
    a = p.parse_args()
    try:
        entry = add(Path(a.file).read_text("utf-8") if a.file else sys.stdin.read(), a.name, a.by)
    except NotALook as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Added {entry['name']}. Open #/looks to see it, then commit pulsar/web/looks.json.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
