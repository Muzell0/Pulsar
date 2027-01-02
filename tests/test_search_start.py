"""The Search page before you type: what you searched for and played last."""
from pathlib import Path

from tests.conftest import yt_track

VIEWS = (Path(__file__).resolve().parents[1] / "pulsar/web/js/views.js").read_text("utf-8")


def test_recently_played_lists_each_song_once_newest_first(client):
    a, b = yt_track("a" * 11, "A", "Band"), yt_track("b" * 11, "B", "Band")
    for t in (a, b, a):
        assert client.post("/api/player/play", json={"tracks": [t.model_dump()]}).status_code == 200
    assert [t["title"] for t in client.get("/api/recent?limit=6").json()["tracks"]] == ["A", "B"]


def test_searches_and_plays_come_before_the_help():
    page = VIEWS[VIEWS.index("  async search(main, asked, alive)"):VIEWS.index("  async library(main)")]
    order = [page.index(f'id="{x}"') for x in ("recent-searches", "recent-plays", "search-help", "what-song", "genres")]
    assert order == sorted(order) and "drawRecentPlays(alive)" in page
