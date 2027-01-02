"""The little lines that show how far along something is (an artist's albums, trophies)."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "pulsar" / "web"


def test_only_the_player_at_the_bottom_is_called_bar():
    """They shared its name, so its place and padding pushed each one over by a different amount."""
    for f in (WEB / "js").glob("*.js"):
        if f.name != "tv.js":  # the TV page has styles of its own
            assert not re.search(r'class="bar[" ]', f.read_text("utf-8")), f.name
    assert ".part-line {" in (WEB / "more.css").read_text("utf-8")
