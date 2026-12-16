"""Find in a song list, and sort it. js/listview.js runs under Node (skipped without Node)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "pulsar" / "web" / "js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="Node.js needed to run the app's JavaScript")


def run_js(tmp_path, body: str) -> str:
    script = tmp_path / "check.mjs"
    script.write_text(body.replace("@WEB@", WEB.as_uri()), encoding="utf-8")
    r = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr or r.stdout
    return r.stdout


SONGS = """[
  { title: "Blinding Lights", artists: ["The Weeknd"], album: "After Hours", duration: 200, added_at: 30 },
  { title: "Crazy in Love", artists: ["Beyoncé", "JAY-Z"], album: "Dangerously in Love", duration: 236, added_at: 10 },
  { title: "Alone", artists: ["Marshmello"], duration: 199 },
  { title: "Halo", artists: ["Beyoncé"], album: "I Am... Sasha Fierce", duration: 261, added_at: 20 },
]"""


@needs_node
def test_find_matches_every_word_without_case_or_accents(tmp_path):
    out = run_js(tmp_path, f"""
      import {{ view }} from "@WEB@/listview.js";
      const s = {SONGS};
      console.log(JSON.stringify({{
        beyonce: view(s, {{ q: "beyonce" }}), two: view(s, {{ q: "love jay" }}), album: view(s, {{ q: "after" }}),
        none: view(s, {{ q: "polka" }}), blank: view(s, {{ q: "   " }}),
      }}));
    """)
    r = json.loads(out)
    assert r["beyonce"] == [1, 3] and r["two"] == [1] and r["album"] == [0]
    assert r["none"] == [] and r["blank"] == [0, 1, 2, 3]


@needs_node
def test_sorts_ignore_the_and_put_blanks_last(tmp_path):
    out = run_js(tmp_path, f"""
      import {{ view, isPlain }} from "@WEB@/listview.js";
      const s = {SONGS};
      console.log(JSON.stringify({{
        title: view(s, {{ sort: "title" }}), titleDesc: view(s, {{ sort: "title", desc: true }}),
        artist: view(s, {{ sort: "artist" }}), album: view(s, {{ sort: "album" }}),
        added: view(s, {{ sort: "added", desc: true }}), duration: view(s, {{ sort: "duration" }}),
        customDesc: view(s, {{ desc: true }}), filteredSorted: view(s, {{ q: "beyonce", sort: "duration", desc: true }}),
        plain: [isPlain(view(s), 4), isPlain(view(s, {{ sort: "title" }}), 4), isPlain(view(s, {{ q: "halo" }}), 4)],
      }}));
    """)
    r = json.loads(out)
    assert r["title"] == [2, 0, 1, 3] and r["titleDesc"] == [3, 1, 0, 2]
    assert r["artist"] == [1, 3, 2, 0]           # Beyonce, Beyonce, Marshmello, (The) Weeknd
    assert r["album"] == [0, 1, 3, 2]            # no album goes last
    assert r["added"] == [0, 3, 1, 2]            # newest first, no date last
    assert r["duration"] == [2, 0, 1, 3]
    assert r["customDesc"] == [3, 2, 1, 0] and r["filteredSorted"] == [3, 1]
    assert r["plain"] == [True, False, False]


def test_pages_use_find_and_sort(client):
    views = (WEB / "views.js").read_text(encoding="utf-8")
    for key in ('"liked"', '"downloads"', '"local"', "`playlist.${id}`"):
        assert f"wireListTools(main, list, {key}" in views
    assert client.get("/js/listview.js").status_code == 200
