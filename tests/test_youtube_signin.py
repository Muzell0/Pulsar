"""YouTube sign-in (cookies from a browser) for "Sign in to confirm you're not a bot", and the DPI fix."""
from http.cookiejar import Cookie, CookieJar

import pytest

from pulsar import desktop
from pulsar.config import load_settings
from pulsar.sources import tools
from pulsar.sources.youtube import _short

BOT = Exception("ERROR: [youtube] n46WIOAwqy4: Sign in to confirm you're not a bot. This helps protect our "
                "community. Use --cookies-from-browser or --cookies for the authentication.")


@pytest.fixture(autouse=True)
def _reset():
    yield
    tools.set_cookies_browser("")


def _jar(*names, domain=".youtube.com"):
    jar = CookieJar()
    for n in names:
        jar.set_cookie(Cookie(0, n, "x", None, False, domain, True, True, "/", True, True, None, False, None, None, {}))
    return jar


def test_bot_check_says_how_to_fix_it():
    msg = _short(BOT)
    assert "not a bot" in msg and "Settings > YouTube sign-in" in msg and "--cookies" not in msg
    tools.set_cookies_browser("firefox")
    msg = _short(BOT)
    assert "Firefox sign-in" in msg and "Settings" not in msg


def test_yt_dlp_gets_the_browser_only_when_turned_on():
    assert "cookiesfrombrowser" not in tools.ydl_base_options()
    tools.set_cookies_browser("firefox")
    assert tools.ydl_base_options()["cookiesfrombrowser"] == ("firefox",)


def test_check_cookies(monkeypatch):
    import yt_dlp.cookies as yc

    monkeypatch.setattr(yc, "extract_cookies_from_browser", lambda b: _jar("LOGIN_INFO", "PREF"))
    assert tools.check_cookies("firefox") == (True, "Found your YouTube sign-in in Firefox.")

    monkeypatch.setattr(yc, "extract_cookies_from_browser", lambda b: _jar("PREF"))
    ok, msg = tools.check_cookies("firefox")
    assert not ok and "isn't signed in" in msg

    monkeypatch.setattr(yc, "extract_cookies_from_browser", lambda b: _jar("SID", domain=".google.com"))
    assert tools.check_cookies("firefox")[0] is False  # a Google sign-in alone isn't YouTube's

    def locked(b):
        raise RuntimeError("Failed to decrypt with DPAPI")
    monkeypatch.setattr(yc, "extract_cookies_from_browser", locked)
    ok, msg = tools.check_cookies("chrome")
    assert not ok and "Firefox works best" in msg


def test_setting_saves_and_turns_on(client, settings, monkeypatch):
    assert client.get("/api/settings").json()["youtube_cookies"] == ""
    assert client.put("/api/settings", json={"youtube_cookies": "netscape"}).status_code == 400

    monkeypatch.setattr(tools, "check_cookies", lambda b: (False, "Firefox isn't signed in to YouTube."))
    r = client.put("/api/settings", json={"youtube_cookies": "firefox"})
    assert r.status_code == 400 and "isn't signed in" in r.json()["detail"]
    assert tools.cookies_browser() == ""

    monkeypatch.setattr(tools, "check_cookies", lambda b: (True, "Found your YouTube sign-in in Firefox."))
    r = client.put("/api/settings", json={"youtube_cookies": "firefox"}).json()
    assert r["message"] == "Found your YouTube sign-in in Firefox."
    assert tools.cookies_browser() == "firefox"
    assert load_settings(settings.path).youtube_cookies == "firefox"
    assert client.get("/api/settings").json()["youtube_cookies"] == "firefox"

    client.put("/api/settings", json={"youtube_cookies": ""})
    assert tools.cookies_browser() == "" and load_settings(settings.path).youtube_cookies == ""


def test_settings_page_and_player_stop_on_bot_check():
    views = open("pulsar/web/js/views.js", encoding="utf-8").read()
    assert "YouTube sign-in" in views and 'data-cookies="${v}"' in views
    main = open("pulsar/web/js/main.js", encoding="utf-8").read()
    assert "/not a bot/.test(reason)" in main


def test_dpi_fix_is_harmless_off_windows():
    desktop._dpi_aware()  # no-op here; on Windows it asks for per-monitor v2 before pywebview starts
    src = open("pulsar/desktop.py", encoding="utf-8").read()
    assert src.index("_dpi_aware()\n    import webview") > 0
