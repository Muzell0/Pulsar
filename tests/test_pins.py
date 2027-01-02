"""Pins in the order you want. js/library.js's pure part runs under Node (skipped without Node)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "pulsar" / "web"
LIBRARY = (WEB / "js/library.js").read_text("utf-8")


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_a_pin_can_go_before_or_after_any_other(tmp_path):
    start = LIBRARY.index("export function placePin")
    f = tmp_path / "t.mjs"
    f.write_text(LIBRARY[start:LIBRARY.index("\n}\n", start) + 3] + """
const k = ["a", "b", "c"];
console.log(JSON.stringify([placePin(k, "c", "a"), placePin(k, "a", "c", true), placePin(k, "a", "c"), placePin(k, "b", "b"), placePin(k, "x", "a"), k]));""", "utf-8")
    r = subprocess.run(["node", str(f)], capture_output=True, text=True, timeout=60)
    assert json.loads(r.stdout) == [["c", "a", "b"], ["b", "c", "a"], ["b", "a", "c"], ["a", "b", "c"], ["a", "b", "c"], ["a", "b", "c"]], r.stderr


def test_reordering_works_by_mouse_finger_and_keys():
    assert '"Reorder pins"' in LIBRARY and "ArrowDown" in LIBRARY and "pointercancel" in LIBRARY
    css = (WEB / "styles.css").read_text("utf-8")
    assert "touch-action: none" in css[css.index(".pin-grip {"):].split("}")[0]  # else a finger scrolls the list instead
