"""Customize: saved themes, Spicetify color.ini files, share codes and the theme gallery."""
from __future__ import annotations

import asyncio
import base64
import json
import subprocess
from pathlib import Path

import httpx
import pytest

from pulsar import themes
from pulsar.themes import (
    Gallery, ThemeError, clean_theme, decode_share, from_spicetify, github_raw_url, hex_color, parse_color_ini, read_import,
)

ROOT = Path(__file__).resolve().parent.parent

SLEEK = """
[Deep]
text               = FFFFFF ; main text
subtext            = F0F0F0
main               = 0B0E14
sidebar            = 050608
player             = 0B0E14
card               = 151a24
button             = 57B6FF
button-active      = 74C5FF
[Nord]
text   = d8dee9
subtext= 8f9bb3
main   = 2e3440
button = 88c0d0

[Broken]
main = not-a-color
"""


def share(theme: dict) -> str:
    return "pulsar-theme:" + base64.urlsafe_b64encode(json.dumps(theme).encode()).decode().rstrip("=")


def test_hex_colors():
    assert hex_color("1DB954") == "#1db954" and hex_color("#fff") == "#ffffff"
    assert hex_color("${xrdb:color1}") is None and hex_color("12345") is None


def test_color_ini_becomes_pulsar_colors():
    schemes = parse_color_ini(SLEEK)
    assert list(schemes) == ["Deep", "Nord"]  # a scheme with no usable colors is dropped
    deep = from_spicetify(schemes["Deep"])
    assert deep == {"night": "#0b0e14", "star": "#ffffff", "haze": "#f0f0f0", "beam": "#57b6ff",
                    "void": "#050608", "deep": "#151a24", "heart": "#74c5ff"}
    nord = from_spicetify(schemes["Nord"])
    assert nord["night"] == "#2e3440" and "void" not in nord and "heart" not in nord


def test_scheme_without_text_gets_readable_text():
    assert from_spicetify({"main": "#303336", "button": "#0573ff"})["star"] == "#ffffff"
    assert from_spicetify({"main": "#fbf1c7", "button": "#d65d0e"})["star"] == "#000000"


def test_clean_theme_keeps_only_what_pulsar_uses():
    t = clean_theme({"name": "  Cozy   night ", "base": "hacker", "colors": {"night": "111", "star": "#eee", "beam": "f0a",
                                                                         "evil": "url(x)", "heart": "nope"}, "extra": 1})
    assert t == {"name": "Cozy night", "base": "spotify", "colors": {"night": "#111111", "star": "#eeeeee", "beam": "#ff00aa"}, "source": ""}
    with pytest.raises(ThemeError, match="background"):
        clean_theme({"colors": {"night": "#000000"}})


def test_share_codes_round_trip():
    code = share({"name": "Mine", "base": "pulsar", "colors": {"night": "#101010", "star": "#ffffff", "beam": "#ff00ff"}})
    assert decode_share(code) == {"name": "Mine", "base": "pulsar", "colors": {"night": "#101010", "star": "#ffffff", "beam": "#ff00ff"}, "source": ""}
    with pytest.raises(ThemeError, match="cut off"):
        decode_share("pulsar-theme:abc$$")


def test_only_github_links_are_fetched():
    assert github_raw_url("https://github.com/spicetify/spicetify-themes/blob/master/Sleek/color.ini") == \
        "https://raw.githubusercontent.com/spicetify/spicetify-themes/master/Sleek/color.ini"
    for bad in ("http://github.com/a/b/blob/c/d", "https://example.com/color.ini", "https://127.0.0.1/x",
                "https://github.com/spicetify/spicetify-themes"):
        with pytest.raises(ThemeError):
            github_raw_url(bad)


def test_import_paste_or_link():
    many = asyncio.run(read_import(SLEEK))
    assert [t["name"] for t in many] == ["Deep", "Nord"]
    one = asyncio.run(read_import(share({"name": "X", "colors": {"night": "#000000", "star": "#ffffff", "beam": "#00ff00"}})))
    assert one[0]["name"] == "X"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "raw.githubusercontent.com"
        return httpx.Response(200, text=SLEEK)
    linked = asyncio.run(read_import(url="https://github.com/u/r/blob/main/color.ini",
                                     client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))))
    assert linked[0]["source"] == "https://github.com/u/r/blob/main/color.ini"
    with pytest.raises(ThemeError, match="No color schemes"):
        asyncio.run(read_import("just some words"))


MANIFEST = [
    {"name": "Sleek", "description": "Cool", "preview": "Sleek/sleek.png", "schemes": "Sleek/color.ini",
     "authors": [{"name": "harbassan", "url": "x"}], "tags": ["dark"]},
    {"name": "Turntable", "schemes": "Turntable/color.ini", "preview": "t.png"},  # empty file
    {"name": "Gone", "schemes": "Gone/color.ini"},  # 404
    {"name": "No colors", "preview": "a.png"},
]


def gallery_client(calls: list):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        path = request.url.path.split("/master/", 1)[1]
        if path == "manifest.json":
            return httpx.Response(200, json=MANIFEST)
        return {"Sleek/color.ini": httpx.Response(200, text=SLEEK), "Turntable/color.ini": httpx.Response(200, text="")}.get(
            path, httpx.Response(404))
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_gallery_reads_spicetify_and_caches(tmp_path):
    calls: list = []
    g = Gallery(tmp_path, client_factory=gallery_client(calls))
    found = asyncio.run(g.themes())
    assert [t["name"] for t in found] == ["Sleek"]
    sleek = found[0]
    assert [s["name"] for s in sleek["schemes"]] == ["Deep", "Nord"] and sleek["authors"] == ["harbassan"]
    assert sleek["preview"] == themes.GALLERY_REPO + "Sleek/sleek.png" and sleek["page"].endswith("/Sleek")
    n = len(calls)
    asyncio.run(g.themes())
    assert len(calls) == n  # cached for a day


def test_gallery_offline_uses_the_old_list(tmp_path):
    g = Gallery(tmp_path, client_factory=gallery_client([]))
    asyncio.run(g.themes())

    def down(request):
        raise httpx.ConnectError("no internet")
    offline = Gallery(tmp_path, client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(down)))
    assert asyncio.run(offline.themes(refresh=True))[0]["name"] == "Sleek"
    with pytest.raises(ThemeError, match="Couldn't reach GitHub"):
        asyncio.run(Gallery(tmp_path / "new", client_factory=offline._client).themes())


def test_theme_api(client):
    assert client.get("/api/themes").json() == {"themes": []}
    r = client.post("/api/themes", json={"name": "Ocean", "colors": {"night": "#0f111a", "star": "#ffffff", "beam": "#ff4151"},
                                          "source": "spicetify:Default/Ocean"})
    assert r.status_code == 200
    t = r.json()
    assert t["id"] and t["base"] == "spotify"
    # edit: same id
    t2 = client.post("/api/themes", json={**t, "name": "Deep ocean"}).json()
    assert t2["id"] == t["id"] and [x["name"] for x in client.get("/api/themes").json()["themes"]] == ["Deep ocean"]
    assert client.post("/api/themes", json={"name": "bad", "colors": {}}).status_code == 400
    r = client.post("/api/themes/import", json={"text": SLEEK})
    assert [x["name"] for x in r.json()["themes"]] == ["Deep", "Nord"]
    assert client.post("/api/themes/import", json={"url": "https://evil.test/x.ini"}).status_code == 400
    assert client.delete(f"/api/themes/{t['id']}").json() == {"ok": True}
    assert client.delete(f"/api/themes/{t['id']}").status_code == 404


def test_page_palette_matches_the_built_in_spotify_look():
    """theme.js works out the colors a theme leaves out; check it with node."""
    script = """
      globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
      globalThis.matchMedia = () => ({ matches: true });
      globalThis.document = { documentElement: { dataset: {}, style: { setProperty() {}, removeProperty() {} } }, querySelector: () => null };
      globalThis.getComputedStyle = () => ({ getPropertyValue: () => "" });
      const t = await import(process.argv[1]);
      const dark = t.palette({ night: "#121212", star: "#ffffff", beam: "#1ed760" });
      const light = t.palette({ night: "#fbf1c7", star: "#3c3836", beam: "#d65d0e" });
      const code = t.shareCode({ name: "Café", base: "spotify", colors: { night: "#121212", star: "#ffffff", beam: "#1ed760" } });
      console.log(JSON.stringify({ dark, light, code }));
    """
    out = subprocess.run(["node", "--input-type=module", "-e", script, (ROOT / "pulsar/web/js/theme.js").resolve().as_uri()],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    r = json.loads(out.stdout)
    assert not r["dark"]["light"] and r["light"]["light"]
    assert r["dark"]["vars"]["--on-beam"] == "#000000" and r["dark"]["vars"]["--heart"] == "#1ed760"
    assert r["dark"]["vars"]["--void"] < "#121212"  # darker gaps
    assert decode_share(r["code"])["name"] == "Café"  # what the page shares, the server reads
