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
    tools.set_cookie_text(None)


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
    main = src[src.index("def main()"):]
    assert 0 < main.index("    _dpi_aware()\n") < main.index("import webview")
    assert "import webview" not in src[:src.index("def main()")].replace("from webview.platforms.cocoa import", "")


# ---- Pulsar's own sign-in: the Sign in here window and cookies files --------------------
from http.cookies import SimpleCookie

from pulsar import signin

SIGNED_IN_TXT = (
    "# Netscape HTTP Cookie File\n"
    ".youtube.com\tTRUE\t/\tTRUE\t1893456000\tLOGIN_INFO\tabc\n"
    "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t1893456000\t__Secure-3PSID\tdef\n"
    ".youtube.com\tTRUE\t/\tFALSE\t0\tPREF\tf1=1\n"
)


def _morsel(name, value, domain, expires="Wed, 01 Jan 2031 00:00:00 GMT", secure=True):
    c = SimpleCookie()
    c[name] = value
    c[name]["domain"], c[name]["path"], c[name]["expires"], c[name]["secure"] = domain, "/", expires, secure
    return c


def test_window_cookies_become_a_cookies_file_with_only_youtube_and_google():
    text = signin.to_netscape([_morsel("LOGIN_INFO", "abc", ".youtube.com"), _morsel("SID", "s", ".google.com"),
                               _morsel("PREF", "x", "www.youtube.com", expires="", secure=False),
                               _morsel("tracker", "t", ".example.com")])
    assert "example.com" not in text and "tracker" not in text
    assert ".google.com\tTRUE\t/\tTRUE\t1924992000\tSID\ts" in text
    assert "www.youtube.com\tFALSE\t/\tFALSE\t0\tPREF\tx" in text  # session cookie, host-only
    assert signin.youtube_names(text) == {"LOGIN_INFO", "PREF"}
    assert signin.check_text(text)[0]


def test_check_cookies_file():
    assert signin.check_text(SIGNED_IN_TXT)[0]  # #HttpOnly_ lines from browser extensions count
    assert "empty" in signin.check_text("  ")[1]
    assert "nothing from youtube.com" in signin.check_text("# Netscape HTTP Cookie File\n.google.com\tTRUE\t/\tTRUE\t0\tSID\tx\n")[1]
    assert "aren't signed in" in signin.check_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tFALSE\t0\tPREF\tx\n")[1]


def test_cookies_file_signs_in_and_out(client, settings):
    s = client.get("/api/settings").json()["youtube_signin"]
    assert s == {"saved": False, "window": False}
    assert client.put("/api/settings", json={"youtube_cookies": "pulsar"}).status_code == 400  # nothing saved yet
    assert client.put("/api/settings/youtube-cookies", json={"text": "hello"}).status_code == 400

    r = client.put("/api/settings/youtube-cookies", json={"text": SIGNED_IN_TXT})
    assert r.status_code == 200 and "Signed in" in r.json()["message"]
    assert signin.cookie_path(settings.data_dir).read_text() == SIGNED_IN_TXT
    assert load_settings(settings.path).youtube_cookies == "pulsar"
    assert client.get("/api/settings").json()["youtube_signin"]["saved"] is True
    assert tools.signin_name() == "Pulsar" and "Settings > YouTube sign-in" in _short(BOT)

    a, b = tools.ydl_base_options()["cookiefile"], tools.ydl_base_options()["cookiefile"]
    assert a is not b and a.read() == SIGNED_IN_TXT  # a fresh in-memory copy for every yt-dlp call
    assert "cookiesfrombrowser" not in tools.ydl_base_options()

    # switching to a browser leaves the file but stops using it; switching back works
    import pulsar.sources.tools as t
    orig = t.check_cookies
    t.check_cookies = lambda b: (True, "ok")
    try:
        client.put("/api/settings", json={"youtube_cookies": "firefox"})
        assert "cookiefile" not in tools.ydl_base_options() and tools.cookies_browser() == "firefox"
    finally:
        t.check_cookies = orig
    client.put("/api/settings", json={"youtube_cookies": "pulsar"})
    assert tools.signin_name() == "Pulsar"

    assert client.delete("/api/settings/youtube-signin").status_code == 200
    assert not signin.cookie_path(settings.data_dir).exists()
    assert tools.signin_name() == "" and load_settings(settings.path).youtube_cookies == ""


def test_signin_survives_a_restart(settings):
    from pulsar.app import create_app
    from tests.conftest import FakeSoundCloud, FakeYouTube

    signin.cookie_path(settings.data_dir).parent.mkdir(parents=True)
    signin.cookie_path(settings.data_dir).write_text(SIGNED_IN_TXT)
    settings.youtube_cookies = "pulsar"
    create_app(settings, youtube=FakeYouTube(), soundcloud=FakeSoundCloud(), scan_on_start=False)
    assert tools.ydl_base_options()["cookiefile"].read() == SIGNED_IN_TXT


def test_sign_in_here_window_reports_back(client, settings):
    import asyncio

    assert client.post("/api/settings/youtube-signin").status_code == 409  # not the desktop app
    c = client.app.state.player.connect("pc", "PC")
    while not c.queue.empty():
        c.queue.get_nowait()
    opened = []
    client.app.state.open_signin = lambda done: (opened.append(done), done(SIGNED_IN_TXT))
    assert client.get("/api/settings").json()["youtube_signin"]["window"] is True
    assert client.post("/api/settings/youtube-signin").json() == {"ok": True}
    client.get("/api/settings")  # let the event loop run the broadcast
    msgs = []
    while not c.queue.empty():
        msgs.append(c.queue.get_nowait())
    assert {"type": "signin", "ok": True, "message": signin.check_text(SIGNED_IN_TXT)[1]} in msgs
    assert tools.signin_name() == "Pulsar"

    client.app.state.open_signin = lambda done: done(None)  # closed early
    client.post("/api/settings/youtube-signin")
    client.get("/api/settings")
    msgs = []
    while not c.queue.empty():
        msgs.append(c.queue.get_nowait())
    assert any(m.get("type") == "signin" and m["ok"] is False and "closed" in m["message"] for m in msgs)


class _Event:
    def __init__(self):
        self.fns = []

    def __iadd__(self, fn):
        self.fns.append(fn)
        return self

    def fire(self):
        for f in self.fns:
            f()


class _FakeWindow:
    def __init__(self, url):
        self.url, self.cookies, self.destroyed = url, [], False
        self.events = type("E", (), {})()
        self.events.loaded, self.events.closed, self.events.shown = _Event(), _Event(), _Event()

    def get_current_url(self):
        return self.url

    def get_cookies(self):
        return self.cookies

    def destroy(self):
        self.destroyed = True
        self.events.closed.fire()


class _FakeWebview:
    def __init__(self):
        self.windows = []

    def create_window(self, title, url, **kw):
        w = _FakeWindow(url)
        self.windows.append(w)
        return w


def test_sign_in_window_closes_itself_once_signed_in():
    wv = _FakeWebview()
    open_ = desktop._signin_opener(wv)
    got = []
    open_(got.append)
    w = wv.windows[0]
    assert "accounts.google.com" in w.url
    w.events.loaded.fire()  # still on Google's page: nothing yet
    w.url = "https://www.youtube.com/"
    w.cookies = [_morsel("PREF", "x", ".youtube.com")]
    w.events.loaded.fire()  # on YouTube but not signed in yet
    assert got == [] and not w.destroyed
    open_(got.append)  # pressing it again doesn't open a second window
    assert len(wv.windows) == 1
    w.cookies.append(_morsel("LOGIN_INFO", "abc", ".youtube.com"))
    w.events.loaded.fire()
    w.events.loaded.fire()
    assert len(got) == 1 and "LOGIN_INFO\tabc" in got[0] and w.destroyed

    open_(got.append)  # a new window once the last one closed
    w2 = wv.windows[1]
    w2.events.closed.fire()  # closed before signing in
    assert got[-1] is None


def test_warning_comes_before_every_sign_in():
    views = open("pulsar/web/js/views.js", encoding="utf-8").read()
    assert "const WARN_SECONDS = 5;" in views and "x.disabled = false" in views
    assert "spare Google account" in views
    for fn in ('$("#yt-signin")', '$("#yt-cookies")', '$$("[data-cookies]"'):
        handler = views[views.index(fn):views.index(fn) + 400]
        assert "await signinWarning()" in handler, fn
    css = open("pulsar/web/styles.css", encoding="utf-8").read()
    assert "@keyframes warn-drain" in css and "animation: warn-drain 5s linear" in css


def test_every_web_module_parses(tmp_path):
    """A syntax error in one module blanks the whole app, and only shows in a browser."""
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    if not node:
        pytest.skip("node isn't installed")
    for f in sorted(Path("pulsar/web/js").glob("*.js")):
        copy = tmp_path / (f.stem + ".mjs")  # .mjs so node checks it as an ES module
        copy.write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
        r = subprocess.run([node, "--check", str(copy)], capture_output=True, text=True)
        assert r.returncode == 0, f"{f.name}: {r.stderr.strip()[:300]}"
