"""The app around the page: one Pulsar at a time, closing and restarting for real, windows that stay on the screen, and
a web engine that crashes. A stand-in takes the window's place, everything else is the real thing."""
import json
import os
import socket
import sys
import threading
import time
from types import SimpleNamespace

import httpx
import pytest

from pulsar import alone, desktop, frame, pc, titlebar, webengine
from pulsar.config import Settings

posix = pytest.mark.skipif(os.name == "nt", reason="the real window is used there")


class Event:
    def __init__(self):
        self.does = []

    def __iadd__(self, f):
        self.does.append(f)
        return self

    def set(self, *a):
        return [f(*a) for f in list(self.does)]


class Window:
    def __init__(self, view, **how):
        self.view, self.how, self.said, self.gone = view, how, [], threading.Event()
        self.events = SimpleNamespace(**{n: Event() for n in ("closing", "closed", "shown", "loaded", "moved", "before_show")})

    def destroy(self):
        self.events.closing.set()
        self.events.closed.set()
        self.view.windows.remove(self)
        self.gone.set()

    def evaluate_js(self, js):
        self.said.append(js)

    show = lambda self: self.said.append("show")  # noqa: E731
    hide = lambda self: self.said.append("hide")  # noqa: E731
    restore = lambda self: self.said.append("restore")  # noqa: E731


class View:
    """webview, as far as Pulsar uses it."""

    def __init__(self):
        self.windows, self.settings, self.screens, self.all = [], {}, [], []

    def create_window(self, title, url=None, **how):
        w = Window(self, title=title, url=url, **how)
        self.windows.append(w)
        self.all.append(w)
        return w

    def start(self, **_):
        for w in list(self.windows):
            w.events.shown.set()
            w.events.loaded.set()
        while self.windows:
            time.sleep(.02)


@pytest.fixture
def pulsar(monkeypatch, tmp_path):
    """run() starts a Pulsar like a double-click does, and gives back its thread."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    view = View()
    settings = Settings(port=port, data_dir=tmp_path, music_dirs=[])
    settings.path = None
    monkeypatch.setitem(sys.modules, "webview", view)
    monkeypatch.setattr(desktop, "load_settings", lambda: settings)
    for name in ("move_old_install", "setup_logging"):
        monkeypatch.setattr(desktop, name, lambda *a: None)
    monkeypatch.setattr(desktop, "own_window", lambda: True)
    monkeypatch.setattr(desktop, "_let_it_play", lambda: None)
    monkeypatch.setattr(desktop.helpers, "activate", lambda d: None)
    monkeypatch.setattr(desktop, "_start_tray", lambda *a: None)
    monkeypatch.setattr(sys, "argv", ["Pulsar"])
    monkeypatch.delenv("PULSAR_RELAUNCHED", raising=False)
    started = []

    def run():
        t = threading.Thread(target=desktop.main, daemon=True)
        t.start()
        started.append(t)
        return t
    it = SimpleNamespace(run=run, view=view, url=f"http://127.0.0.1:{port}", dir=tmp_path, settings=settings)
    yield it
    for w in list(view.windows):
        w.destroy()
    for t in started:
        t.join(15)


def until(check, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if got := check():
                return got
        except httpx.HTTPError:
            pass
        time.sleep(.05)
    raise AssertionError("it never happened")


def ask(p, path, **k):
    return httpx.request("POST" if k else "GET", p.url + path, trust_env=False, timeout=5, **k).json()


@posix
def test_opening_it_again_brings_the_open_one_forward(pulsar):
    first = pulsar.run()
    until(lambda: ask(pulsar, "/api/pc")["app"])
    second = pulsar.run()
    second.join(15)
    assert not second.is_alive() and first.is_alive()
    assert len(pulsar.view.all) == 1 and "show" in pulsar.view.all[0].said


@posix
def test_quitting_finishes_what_it_started(pulsar):
    """The next start must not say the last one crashed."""
    t = pulsar.run()
    until(lambda: list((pulsar.dir / "debug").glob("running-*.json")) and ask(pulsar, "/api/pc")["app"])
    with httpx.stream("GET", f"{pulsar.url}/api/events?client=x&name=Phone", trust_env=False, timeout=5) as open_page:  # a phone that stays connected
        next(open_page.iter_raw())
        ask(pulsar, "/api/pc/quit", json={})
        t.join(12)
    assert not t.is_alive()
    assert not list((pulsar.dir / "debug").glob("running-*.json"))
    assert pc.load(pulsar.dir)["starts"] == 0


@posix
def test_mission_control_starts_it_and_closes_it(pulsar, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["Pulsar", "--engine"])
    monkeypatch.setenv("PULSAR_ENGINE_TOKEN", "secret")
    t = pulsar.run()
    until(lambda: ask(pulsar, "/api/ping")["mode"] == "engine")
    until(lambda: ask(pulsar, "/api/pc")["app"])
    assert ask(pulsar, "/api/quit", json={}, headers={"X-Pulsar-Engine": "wrong"})["detail"]
    assert t.is_alive()
    assert ask(pulsar, "/api/quit", json={}, headers={"X-Pulsar-Engine": "secret"}) == {"ok": True}
    t.join(12)
    assert not t.is_alive()


@posix
def test_restart_opens_a_new_one(pulsar, monkeypatch):
    started = []
    monkeypatch.setattr(desktop, "relaunch", lambda *a: started.append(a))
    t = pulsar.run()
    until(lambda: ask(pulsar, "/api/pc")["app"])
    assert ask(pulsar, "/api/restart", json={}) == {"ok": True}
    t.join(15)
    assert not t.is_alive() and started == [("pulsar.desktop", [])]


@posix
def test_a_port_someone_else_has_is_explained(pulsar):
    with socket.socket() as s:
        s.bind(("127.0.0.1", pulsar.settings.port))
        s.listen()
        pulsar.run()
        w = until(lambda: pulsar.view.all and pulsar.view.all[0])
        assert str(pulsar.settings.port) in w.how["html"] and "Another program" in w.how["html"]


@posix
def test_a_server_that_cant_start_is_explained(pulsar, monkeypatch):
    monkeypatch.setattr(desktop, "_port_free", lambda *a: True)  # it was free a moment ago
    with socket.socket() as s:
        s.bind(("127.0.0.1", pulsar.settings.port))
        s.listen()
        pulsar.run()
        w = until(lambda: pulsar.view.all and pulsar.view.all[0])
        assert "couldn't start on port" in w.how["html"]


def test_the_installed_app_starts_itself_again(monkeypatch):
    from pulsar import updater
    seen = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **k: seen.append((cmd, k["env"])))
    monkeypatch.setattr(updater, "FROZEN", True)
    updater.relaunch("pulsar.desktop", ["--tray"])
    cmd, env = seen[0]
    assert cmd == [sys.executable, "--tray"] and env["PULSAR_RESTARTED"] == "1" and env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    monkeypatch.setattr(updater, "FROZEN", False)
    updater.relaunch("pulsar.desktop", [])
    assert seen[1][0] == [sys.executable, "-m", "pulsar.desktop"]


# ---- one at a time ----
def test_only_one_holds_the_lock(tmp_path):
    a, b = alone.Alone(tmp_path), alone.Alone(tmp_path)
    assert a.take() and a.take() and not b.take() and not a.wanted()
    assert b.hand_over("http://127.0.0.1:1", wait=.3) is None  # the open one doesn't answer
    assert a.wanted()  # an update would close the one that's waiting
    assert b.hand_over("http://127.0.0.1:1", quiet=True) is True
    a.drop()
    assert b.hand_over("http://127.0.0.1:1") is False and not b.wanted()


def test_files_reach_the_open_one(tmp_path, monkeypatch):
    """Right after the start too: they wait for the page that plays them."""
    a, sent, clients = alone.Alone(tmp_path), [], [[], [], ["pc"]]
    a.take()

    def call(method, url, **k):
        path = url.split("/api/")[1]
        sent.append((path, k.get("json")))
        return SimpleNamespace(json=lambda: {"pc": {"app": True}, "player": {"clients": clients.pop(0) if path == "player" else []}, "pc/open": {"shown": True}}[path])
    monkeypatch.setattr(alone, "call", call)
    assert alone.Alone(tmp_path).hand_over("http://127.0.0.1:1", None, ["a.mp3"]) is True
    assert [p for p, _ in sent] == ["pc", "player", "player", "player", "pc/open"] and sent[-1][1] == {"paths": ["a.mp3"]}


def test_its_own_address_never_goes_through_a_proxy(monkeypatch):
    seen = {}
    monkeypatch.setattr(alone.httpx, "request", lambda m, url, trust_env, **k: seen.update({url: trust_env}))
    alone.call("GET", "http://127.0.0.1:8765/api/info")
    alone.call("GET", "http://192.168.1.5:8765/api/info")
    assert list(seen.values()) == [False, True]


def test_neither_do_the_covers_it_serves_itself(client):
    http = client.app.state.http
    import httpx as h
    assert http._transport_for_url(h.URL("http://127.0.0.1:8765/api/cover/x")) is http._transport


# ---- two starts that never showed the page ----
def test_after_two_bad_starts_it_offers_the_older_version(tmp_path, monkeypatch):
    asked, ran = [], []

    class Up:
        status = SimpleNamespace(mode="exe", back="0.9.0")

        def __init__(self, keep):
            pass
        go_back = lambda self: ran.append("back")  # noqa: E731
        run_pending_installer = lambda self, reopen: ran.append(reopen) or True  # noqa: E731
    monkeypatch.setattr(desktop, "Updater", Up)
    s, no, yes = SimpleNamespace(data_dir=tmp_path), lambda *a: asked.append(a) and False, lambda *a: True
    assert [desktop._older_instead(s, no) for _ in range(3)] == [False] * 3 and len(asked) == 1 and "0.9.0" in asked[0][0]
    assert not desktop._older_instead(s, no) and len(asked) == 1  # not at every start after that
    assert desktop._older_instead(s, yes) and ran == ["back", True]
    pc.save(tmp_path, {"starts": 0})  # the page opened
    assert not desktop._older_instead(s, yes)


# ---- where the windows are ----
MAIN = {"whole": (0, 0, 2560, 1440), "work": (0, 0, 2560, 1392), "main": True}
LEFT = {"whole": (-1920, 0, 0, 1080), "work": (-1920, 0, 0, 1080), "main": False}


def test_a_window_is_always_on_a_screen():
    assert frame.fit((100, 100, 1400, 900), [MAIN]) == (100, 100, 1400, 900)
    assert frame.fit((-1800, 50, -600, 900), [LEFT, MAIN]) == (-1800, 50, -600, 900)
    assert frame.fit((-1800, 50, -600, 900), [MAIN]) is None  # that screen is gone
    assert frame.fit((2000, 900, 3200, 1700), [MAIN]) == (1360, 592, 2560, 1392)
    assert frame.fit((0, 0, 4000, 3000), [MAIN]) == MAIN["work"]
    assert frame.fit((0, 0, 100, 100), []) is None


def test_little_lyrics_open_in_real_pixels():
    """At 150% they used to land beside the screen."""
    big = (1230, 255)
    x, y = frame.spot("lyrics", big, None, [LEFT, MAIN], 1.5)  # the main screen, wherever it is in the list
    assert x == (2560 - 1230) // 2 and y == 1392 - 255 - 60
    assert frame.spot("taskbar", (690, 72), None, [MAIN], 1.5) == (12, 1440 - 72)
    assert frame.spot("taskbar", (690, 72), [700, 1368], [MAIN]) == (700, 1368)
    assert frame.spot("lyrics", big, [-1900, 10], [MAIN], 1.5) == (x, y)  # that screen is off today
    assert frame.spot("lyrics", big, "junk", [MAIN], 1.5) == (x, y) and frame.spot("lyrics", big, None, []) is None


@pytest.mark.skipif(os.name != "nt", reason="needs Windows")
def test_the_real_screens():
    got = frame.screens()
    assert sum(s["main"] for s in got) == 1 and all(frame.fit(s["work"], got) == s["work"] for s in got)


@posix
def test_a_window_that_doesnt_answer_is_left():
    t = time.time()
    with pytest.raises(TimeoutError):
        frame.within(lambda: time.sleep(5), wait=.1)
    assert time.time() - t < 2 and frame.within(lambda a: a + 1, 1) == 2
    with pytest.raises(KeyError):
        frame.within(lambda: {}["x"])


def test_what_was_maximized_is_written_down():
    box = lambda l, t, r, b: SimpleNamespace(Left=l, Top=t, Right=r, Bottom=b, Width=r - l, Height=b - t)  # noqa: E731, E741
    w = lambda how: SimpleNamespace(native=SimpleNamespace(WindowState=how, Bounds=box(1, 2, 300, 400), RestoreBounds=box(5, 6, 700, 800)))  # noqa: E731
    assert frame.read(w("Normal")) == {"at": [1, 2, 300, 400], "max": False}
    assert frame.read(w("Maximized")) == {"at": [5, 6, 700, 800], "max": True}


def test_quitting_closes_the_sign_in_window_too():
    view, small, got = View(), {}, []
    desktop._signin_opener(view, small)(got.append)
    d = desktop.Desk(view, None, "http://here", SimpleNamespace(data_dir="."), None)
    d.small = small
    d.close_all()
    assert not view.windows and got == [None] and not small


# ---- crashes of the web engine ----
def test_the_window_comes_back_after_a_crash():
    now, said, did, kept = [1000.0], [], [], []
    m = webengine.Mender(lambda *a, **k: said.append((a, k)), lambda: did.append("reload"), lambda: did.append("restart"), None, kept.append, lambda: now[0])
    assert m.failed("RenderProcessExited", "Crashed", 5) == "reload" and said[0][0][2] == "error" and said[0][1]["reason"] == "Crashed"
    assert m.failed("GpuProcessExited") == "" and m.failed("BrowserProcessExited") == "restart" and m.failed("RenderProcessExited") == "reload"
    assert m.failed("RenderProcessExited") == "gave up" and did == ["reload", "restart", "reload"]
    again = webengine.Mender(lambda *a, **k: None, lambda: None, lambda: None, kept[-1], clock=lambda: now[0])
    assert again.failed("BrowserProcessExited") == "gave up"  # a restart doesn't make it forget
    now[0] += 600
    assert m.failed("RenderProcessExited") == "reload"
    n = len(said)
    m.failed("RenderProcessUnresponsive")
    m.failed("RenderProcessUnresponsive")
    assert len(said) == n + 1


def test_windows_can_always_shut_down():
    bar, over = titlebar.TitleBar.__new__(titlebar.TitleBar), []
    bar.hidden, bar.ending = False, lambda: over.append(1)
    assert bar._message(1, titlebar.WM_QUERYENDSESSION, 0, 0, 0, 0) == 1 and not over
    assert bar._message(1, titlebar.WM_ENDSESSION, 0, 0, 0, 0) == 0 and not over  # something else stopped it
    assert bar._message(1, titlebar.WM_ENDSESSION, 1, 0, 0, 0) == 0 and over == [1]


# ---- the server's own jobs ----
def test_a_job_that_breaks_says_so_and_starts_again():
    import asyncio

    from pulsar.app import _close, _keep
    told, tries = [], []
    trace = SimpleNamespace(caught=lambda what, e, **k: told.append(what))

    async def work():
        tries.append(1)
        if len(tries) < 2:
            raise ValueError("junk")
        return "going"

    async def go():
        assert await _keep("Updates", work, trace, wait=0) == "going"
        done = []

        async def slow():
            await asyncio.sleep(9)

        async def fine():
            done.append(1)
        await _close({"lights": slow, "wallpaper": fine}, trace, most=.05)
        assert done == [1]
    asyncio.run(go())
    assert told == ["Updates stopped", "Closing: lights"]


def test_running_says_which_version(tmp_path):
    """What the crash note of the next start is made from."""
    from pulsar.trace import Trace
    t = Trace(tmp_path / "debug", "1.0")
    t.opened()
    assert json.loads(next((tmp_path / "debug").glob("running*.json")).read_text())["version"] == "1.0"
    t.closed()
    assert not list((tmp_path / "debug").glob("running*.json"))


def test_a_full_disk_doesnt_keep_pulsar_from_opening(tmp_path, monkeypatch):
    from types import SimpleNamespace

    def no(*a):
        raise PermissionError("pc.json is in use")
    monkeypatch.setattr(desktop.pc, "save", no)
    assert desktop._older_instead(SimpleNamespace(data_dir=tmp_path)) is False
