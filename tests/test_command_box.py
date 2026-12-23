import json, shutil, subprocess
from pathlib import Path

import pytest

JS = Path(__file__).parent.parent / "pulsar/web/js"


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_what_the_command_box_offers(tmp_path):
    src = (JS / "command.js").read_text()
    pure = src[src.index("const DO ="):src.index("export function open")]  # no page needed for this part
    f = tmp_path / "t.mjs"
    f.write_text(pure + """
const lists = [{ id: "g", name: "Gym" }, { id: "n", name: "Late Night Drive" }];
const top = (q) => { const m = matches(q, lists)[0]; return m.href ?? m.text; };
console.log(JSON.stringify({ gym: top("gym"), shuffle: top("shuffle gym"), open: top("open gym"), stats: top("stats"), sleep: top("sleep"),
  all: matches("sleep 45", lists).filter((m) => m.typed)[0].text, empty: matches("", lists).length }));""")
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert json.loads(r.stdout) == {"gym": "play Gym", "shuffle": "shuffle Gym", "open": "#/playlist/g", "stats": "#/stats", "sleep": "sleep 30",
                                    "all": "sleep 45", "empty": 7}, r.stderr
