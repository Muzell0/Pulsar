"""Pulsar as a desktop app: its own window, a tray icon, and the server inside.

    python -m pulsar.desktop        (or Pulsar.exe once built with build.bat)

- The window uses the system's web engine (Edge WebView2 on Windows, WebKit on a Mac and on Linux),
  so there's no browser and no bundled copy of Chrome. A Linux without WebKitGTK gets a browser window.
- Closing the window hides it to the tray and the music keeps playing. Quit from
  the tray menu.
- Your phone and Stella keep working while the app is open, same as before.
"""
from __future__ import annotations

import logging
import os
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import uvicorn

from . import __version__, helpers, jumplist, memory, safe
from .config import load_settings, move_old_install, save_settings
from . import pc
from .diagnostics import setup_logging
from .hotkeys import Hotkeys
from .sync import PeerStore
from .titlebar import WindowApi
from .updater import relaunch, wait_for_port

log = logging.getLogger("pulsar.desktop")

BG = "#0e0b20"


def _asset(*parts: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    p = base / "pulsar" / "web" / Path(*parts)
    return p if p.exists() else Path(__file__).resolve().parent / "web" / Path(*parts)


def _port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host if host != "0.0.0.0" else "127.0.0.1", port))
            return True
        except OSError:
            return False


def _already_running(url: str, token: str = "") -> bool:
    try:
        headers = {"x-pulsar-token": token} if token else {}
        return httpx.get(f"{url}/api/info", timeout=1.5, headers=headers).json().get("name") == "Pulsar"
    except Exception:
        return False


def _dpi_aware() -> None:
    """Make Windows draw the title bar at the screen's real scale.

    pywebview asks for "system" DPI awareness, which sizes the title bar for the
    scale Windows had when you signed in (or your main screen's). The page itself
    is drawn by WebView2 at the right scale, so on a 150-200% screen the title
    bar came out tiny next to it. Per-monitor v2 has Windows scale the title bar,
    buttons and borders to whichever screen the window is on. It has to be set
    before any window exists; pywebview's own call afterwards is then ignored.
    """
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except Exception as e:  # Windows older than 10 (1703)
        log.debug("Couldn't turn on per-monitor DPI: %s", e)


def own_window() -> bool:
    """Can Pulsar open a window here? On Linux that takes WebKitGTK, which comes from the system."""
    if not sys.platform.startswith("linux"):
        return True
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        try:
            gi.require_version("WebKit2", "4.1")
        except ValueError:
            gi.require_version("WebKit2", "4.0")
        from gi.repository import Gtk, WebKit2  # noqa: F401
        return bool(Gtk.init_check()[0])
    except Exception as e:
        log.info("No window of its own here: %s", e)
        return False


def _let_it_play() -> None:
    """WebKitGTK keeps a page silent until it's clicked, and each click only counts for a moment. Pulsar starts
    songs by itself all the time, so its window is allowed to."""
    if not sys.platform.startswith("linux"):
        return
    try:
        from webview.platforms import gtk

        kit = gtk.webkit

        class Kit:
            def __getattr__(self, name):
                return getattr(kit, name)

            @staticmethod
            def WebView(**how):
                return kit.WebView(website_policies=kit.WebsitePolicies(autoplay=kit.AutoplayPolicy.ALLOW), **how)

        gtk.webkit = Kit()
    except Exception as e:
        log.warning("Songs may need a click to start: %s", e)


def _browser_window(url: str) -> None:
    """A browser window without tabs when there's a browser that can, otherwise a normal tab."""
    import shutil
    import subprocess
    import webbrowser
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "microsoft-edge"):
        if exe := shutil.which(name):
            subprocess.Popen([exe, f"--app={url}", "--class=Pulsar"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return
    webbrowser.open(url)


def _in_browser(settings, local: str) -> None:
    """Pulsar with its page in the browser: it keeps going when the page is closed, until Quit Pulsar."""
    url = f"{local}/?device=This%20PC#/home"
    if _already_running(local):
        return _browser_window(url)
    from .app import create_app
    app = create_app(settings)
    server = uvicorn.Server(uvicorn.Config(app, host=settings.host, port=settings.port, log_level="warning", timeout_graceful_shutdown=2))  # open pages don't hold it up

    def restart():
        relaunch("pulsar.desktop")
        server.should_exit = True

    app.state.updater.restart = restart
    app.state.quit = lambda: setattr(server, "should_exit", True)
    if not os.environ.get("PULSAR_RELAUNCHED"):  # after an update its page is still open
        threading.Timer(1.5, _browser_window, (url,)).start()
    server.run()


def _mac_manners(window, quitting: threading.Event) -> None:
    """What a Mac app does: its own name and icon in the Dock, Cmd+Q quits, and clicking the Dock icon brings the window back."""
    if sys.platform != "darwin":
        return
    try:
        import AppKit
        import objc
        from webview.platforms.cocoa import BrowserView

        info = AppKit.NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = "Pulsar"
        if icon := AppKit.NSImage.alloc().initWithContentsOfFile_(str(_asset("icons", "icon-512.png"))):
            AppKit.NSApplication.sharedApplication().setApplicationIconImage_(icon)

        def applicationShouldTerminate_(self, app):
            quitting.set()
            return 1  # NSTerminateNow

        def applicationShouldHandleReopen_hasVisibleWindows_(self, app, visible):
            window.show()
            return True

        objc.classAddMethods(BrowserView.AppDelegate, [applicationShouldTerminate_, applicationShouldHandleReopen_hasVisibleWindows_])
    except Exception as e:
        log.warning("Mac window manners: %s", e)


def main() -> None:
    _dpi_aware()

    moved = move_old_install()  # first run of the installed app after an install.bat copy
    settings = load_settings()
    setup_logging(settings.data_dir)
    if "--quit" in sys.argv:
        try:
            httpx.post(f"http://127.0.0.1:{settings.port}/api/pc/quit", timeout=5)
        except httpx.HTTPError:
            pass  # it isn't running
        return
    if safe.arrive(settings.data_dir, settings.path):  # everything from your old PC, set ready before the restart
        settings = load_settings()
    helpers.activate(settings.data_dir)  # a newer yt-dlp, before anything uses it
    from .app import create_app
    if moved:
        log.info("Moved your library and settings over from the install.bat copy: %s", moved)  # pythonw has no console, so the log file is the only record
    if settings.path and not settings.path.exists():
        save_settings(settings)  # first run: create a settings file the app can update
    local = f"http://127.0.0.1:{settings.port}"
    server = None
    wait_for_port(settings.host, settings.port)  # after an update restart, let the old copy exit
    app = None
    if not own_window():
        return _in_browser(settings, local)
    import webview  # pywebview
    _let_it_play()
    page, files = jumplist.page_from(sys.argv), jumplist.files_from(sys.argv)
    if files and not _port_free(settings.host, settings.port):  # a song was opened from its folder while Pulsar is open
        try:
            if httpx.post(f"{local}/api/pc/open", json={"paths": files}, timeout=15).json().get("shown"):
                return
        except Exception as e:
            log.info("Couldn't reach the open Pulsar: %s", e)
    if page and not _port_free(settings.host, settings.port):  # a playlist picked from the taskbar while Pulsar is open
        try:
            if httpx.post(f"{local}/api/pc/show", json={"page": page, "play": True}, timeout=5).json().get("shown"):
                return
        except Exception as e:
            log.info("Couldn't reach the open Pulsar: %s", e)

    if os.name != "nt" and app is None and _already_running(local):  # clicked again: bring the open one forward
        try:
            if httpx.post(f"{local}/api/pc/show", json={}, timeout=5).json().get("shown"):
                return
        except Exception as e:
            log.info("Couldn't reach the open Pulsar: %s", e)

    if _port_free(settings.host, settings.port):
        app = create_app(settings)
        config = uvicorn.Config(app, host=settings.host, port=settings.port, log_level="warning")
        server = uvicorn.Server(config)
        threading.Thread(target=server.run, name="pulsar-server", daemon=True).start()
        for _ in range(1000):  # wait up to ~10 s for the server
            if server.started or server.should_exit:
                break
            time.sleep(0.01)
    elif not _already_running(local):
        webview.create_window("Pulsar", html=f"<body style='background:{BG};color:#eeeaff;font-family:sans-serif;padding:24px'>"
                              f"Port {settings.port} is used by another program. Change <b>port</b> in pulsar.toml.</body>")
        webview.start()
        return

    start_url = f"{local}/?device=This%20PC#/home"
    peer = PeerStore(settings.data_dir).load()
    if peer.paired and peer.remote:  # Settings > Your other PCs: use the main PC's Pulsar here
        start_url = peer.open_url(local) if _already_running(peer.url, peer.token) else f"{local}/?mainoff=1#/home"
    # --tray: started with Windows (the setup's "Start Pulsar with Windows"): only the tray icon at first.
    controls = WindowApi()
    window = webview.create_window(
        "Pulsar", start_url, width=1360, height=860, min_size=(420, 560), background_color=BG, text_select=False,
        hidden="--tray" in sys.argv and _has_tray(), js_api=controls,
    )

    quitting = threading.Event()
    quitting_for_restart = threading.Event()

    def on_closing():
        if quitting.is_set():
            return True
        window.hide()  # keep playing in the tray
        return False

    if _has_tray():
        window.events.closing += on_closing
    window.events.shown += lambda: _set_window_icon(window, pc.load(settings.data_dir).get("icon") or "")
    _own_titlebar(window, controls)

    if app is not None:
        app.state.desktop = desk = Desk(webview, window, local, settings, app)
        window.events.shown += lambda: desk.ready(page, files)
    tray = _start_tray(window, local, quitting, settings.data_dir, on_quit=lambda: app and app.state.desktop.close_all())
    _start_taskbar(window, local, quitting, settings.data_dir, app)

    if app is not None:
        def restart():
            quitting_for_restart.set()
            if app.state.updater.status.mode != "exe":  # the installer opens the new version itself
                relaunch("pulsar.desktop")
            quitting.set()
            if tray:
                tray.stop()
            app.state.desktop.close_all()
            window.destroy()

        app.state.updater.restart = restart
        app.state.open_signin = _signin_opener(webview)

        def quit_app():
            quitting.set()
            if tray:
                tray.stop()
            app.state.desktop.close_all()
            window.destroy()

        app.state.quit = quit_app

    _mac_manners(window, quitting)

    try:
        webview.settings["ALLOW_DOWNLOADS"] = True  # saving a picture, a spreadsheet or the file for a new PC asks where
    except (AttributeError, KeyError, TypeError):
        pass  # an older pywebview has no such setting
    webview.start(private_mode=False, storage_path=str(settings.data_dir / "webview"))
    # webview.start returns once every window is gone
    if app is not None:
        app.state.desktop.hotkeys.stop()
    if tray:
        tray.stop()
    if server:
        server.should_exit = True
    if app is None:
        return
    up = app.state.updater
    if settings.auto_update and up.status.behind and not up.status.held and not quitting_for_restart.is_set():
        try:  # like Singularity: a waiting update installs as Pulsar closes
            up._apply_blocking()
            log.info("Installed the waiting update on quit.")
        except Exception as e:
            log.warning("Couldn't install the update on quit: %s", e)
    # The installed app: the new version's installer runs now that Pulsar has let go of its files.
    up.run_pending_installer(reopen=quitting_for_restart.is_set())


class Desk:
    """What the app's own windows can do for the page and the routes: the mini player, hotkeys, coming
    forward, and the playlists in the taskbar menu."""

    def __init__(self, webview, window, local: str, settings, app):
        self.webview, self.window, self.local, self.app = webview, window, local, app
        self.data_dir = settings.data_dir
        self.hotkeys = Hotkeys(self.press)
        self.small: dict[str, object] = {}  # the open little windows, by name
        self._listed = None
        self._started = False

    def ready(self, page: str | None, files: list[str] = ()) -> None:
        if self._started:
            return
        self._started = True
        self.hotkeys.set(pc.load(self.data_dir).get("hotkeys") or {})
        if page:
            httpx.post(f"{self.local}/api/pc/show", json={"page": page, "play": True}, timeout=10)
        if files:
            def play():
                for _ in range(40):  # once the page is there to play it
                    if self.app.state.player.clients:
                        break
                    time.sleep(.25)
                httpx.post(f"{self.local}/api/pc/open", json={"paths": list(files)}, timeout=20)
            threading.Thread(target=play, name="pulsar-open", daemon=True).start()
        threading.Thread(target=self._keep_list, name="pulsar-jumplist", daemon=True).start()

    def _keep_list(self) -> None:
        while True:
            try:
                db = self.app.state.db
                meta = db.library_meta()
                items = jumplist.entries([{**p, "pinned_at": (meta.get(f"playlist:{p['id']}") or {}).get("pinned_at")} for p in db.playlists()])
                if items != self._listed:
                    self._listed = items
                    jumplist.show(items)
            except Exception as e:
                log.debug("Taskbar playlists: %s", e)
            time.sleep(60)

    def show(self, page: str = "") -> None:
        self.window.show()
        self.window.restore()
        if page:
            self.window.evaluate_js(f"location.hash = '#/{page}'")

    def press(self, action: str) -> None:
        """A hotkey."""
        if action == "show":
            return self.show()
        if action == "mini":
            return self.mini()
        if action == "words":
            return self.float("lyrics")
        p = self.app.state.player
        path, body = {"toggle": ("toggle", None), "next": ("next", None), "previous": ("previous", None), "like": ("", {"text": "like"}),
                      "louder": ("volume", {"value": min(1, p.volume + .05)}), "quieter": ("volume", {"value": max(0, p.volume - .05)})}[action]
        httpx.post(f"{self.local}/api/{f'player/{path}' if path else 'say'}", json=body, timeout=3)

    def mini(self) -> None:
        self.toggle("mini", "Pulsar mini player", "mini.html", width=340, height=132, min_size=(260, 110))

    def wall(self) -> None:
        """Huge lyrics: all of the second screen, or a window you can make big yourself."""
        screens = list(getattr(self.webview, "screens", None) or [])
        big = {"screen": screens[1], "fullscreen": True} if len(screens) > 1 else {"width": 1280, "height": 720}
        self.toggle("wall", "Pulsar lyrics", "wall.html", on_top=False, frameless=False, easy_drag=False, **big)

    def float(self, name: str) -> None:
        """Words without a window around them: "lyrics" anywhere on the desktop, "taskbar" over the taskbar.
        They open where you left them."""
        size = {"lyrics": (820, 170), "taskbar": (460, 48)}[name]
        self.toggle(name, f"Pulsar {name}", f"float.html?as={name}", width=size[0], height=size[1], min_size=(200, 40), transparent=True,
                    **self._place(name, *size))
        w = self.small.get(name)
        if w is None:
            return
        moved = {}
        w.events.moved += lambda x, y: moved.update(at=[int(x), int(y)])
        w.events.closed += lambda: moved and pc.save(self.data_dir, {"windows": {**(pc.load(self.data_dir).get("windows") or {}), name: moved["at"]}})
        if name == "taskbar":
            threading.Thread(target=self._stay_over, args=(name, w), name="pulsar-taskbar-lyrics", daemon=True).start()

    def _place(self, name: str, width: int, height: int) -> dict:
        """Where it was, if that's still on a screen. Otherwise the bottom of the first one."""
        screens = [s for s in getattr(self.webview, "screens", None) or [] if hasattr(s, "width")]
        if not screens:
            return {}
        at = (pc.load(self.data_dir).get("windows") or {}).get(name)
        if isinstance(at, list) and len(at) == 2 and any(s.x - 40 <= at[0] < s.x + s.width - 80 and s.y - 10 <= at[1] < s.y + s.height - 20 for s in screens):
            return {"x": at[0], "y": at[1]}
        s = screens[0]
        return {"x": s.x + (8 if name == "taskbar" else (s.width - width) // 2), "y": s.y + s.height - height - (0 if name == "taskbar" else 90)}

    def _stay_over(self, name: str, window) -> None:
        """The taskbar comes to the front when you click it, so this goes back over it."""
        while self.small.get(name) is window:
            try:
                import ctypes
                ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(window.native.Handle.ToInt64()), ctypes.c_void_p(-1), 0, 0, 0, 0, 0x13)  # on top, same place and size, no focus
            except Exception as e:
                log.debug("Lyrics on the taskbar: %s", e)
            time.sleep(1.5)

    def icon(self, name: str) -> None:
        _set_window_icon(self.window, name)

    def toggle(self, name: str, title: str, path: str, **how) -> None:
        """Open one of the little always-on-top windows, or close it when it's open."""
        if name in self.small:
            return self.small.pop(name).destroy()
        w = self.webview.create_window(title, f"{self.local}/{path}", **{"on_top": True, "frameless": True, "easy_drag": True, "background_color": "#121212", **how})
        self.small[name] = w
        w.events.closed += lambda: self.small.pop(name, None)

    def close_all(self) -> None:
        for w in list(self.small.values()):
            try:
                w.destroy()
            except Exception:
                pass


def _signin_opener(webview):
    """Settings > YouTube sign-in > Sign in here: a small window on YouTube's sign-in page.

    Once it's back on youtube.com with a signed-in cookie, the YouTube cookies are
    copied out (signin.to_netscape keeps only YouTube's and Google's), handed to
    `done`, and the window closes itself. Closing it early calls done(None).
    The window shares the app's WebView2 profile, so signing in again later is
    usually just one click.
    """
    from urllib.parse import urlparse

    from .signin import SIGNIN_URL, YOUTUBE_HOSTS, signed_in, to_netscape

    current = {"window": None}

    def open_(done):
        if current["window"] is not None:  # already open: bring it forward
            try:
                current["window"].restore()
                current["window"].show()
            except Exception:
                pass
            return
        finished = threading.Event()
        w = webview.create_window("Sign in to YouTube", SIGNIN_URL, width=520, height=720,
                                  min_size=(420, 560), background_color=BG)
        current["window"] = w

        lock = threading.Lock()  # the loaded event and the watcher can both check at once

        def check():
            with lock:
                _check()

        def _check():
            if finished.is_set():
                return
            try:
                if (urlparse(w.get_current_url() or "").hostname or "") not in YOUTUBE_HOSTS:
                    return
                cookies = w.get_cookies() or []
            except Exception as e:
                log.debug("Sign-in check failed: %s", e)
                return
            if not signed_in({name for jar in cookies for name in jar.keys()}):
                return
            finished.set()
            done(to_netscape(cookies))
            w.destroy()

        def watch():  # YouTube can set its sign-in cookies a moment after the page loads
            while not finished.wait(1.5):
                check()

        def closed():
            current["window"] = None
            if not finished.is_set():
                finished.set()
                done(None)

        w.events.loaded += check
        w.events.closed += closed
        w.events.shown += lambda: _set_window_icon(w)
        threading.Thread(target=watch, name="pulsar-signin", daemon=True).start()

    return open_


def _set_window_icon(window, name: str = "") -> None:
    """Show Pulsar's icon (not Python's) on the window and taskbar."""
    if os.name != "nt":
        return
    try:
        from System import Action  # pythonnet, which pywebview uses on Windows
        from System.Drawing import Icon

        form = window.native
        ico = _asset("icons", name, "pulsar.ico") if name else None
        ico = str(ico if ico and ico.is_file() else _asset("icons", "pulsar.ico"))
        form.Invoke(Action(lambda: setattr(form, "Icon", Icon(ico))))
    except Exception as e:
        log.debug("Couldn't set the window icon: %s", e)


def _own_titlebar(window, controls: WindowApi) -> None:
    """Pulsar's top bar is the title bar (titlebar.py)."""
    if os.name != "nt":
        return
    from . import titlebar

    def shown():
        try:
            from System import Action  # pythonnet, which pywebview uses on Windows
            form, bar = window.native, controls._bar or titlebar.TitleBar()

            def on_its_thread():
                bar.attach(int(form.Handle.ToInt64()))
                if not getattr(controls, "_resting", False):
                    controls._resting = True
                    try:  # out of sight, it needs less memory
                        memory.look_after(window)
                    except Exception as e:
                        log.debug("The window keeps its memory while hidden: %s", e)
                try:  # lets the page mark where the window can be dragged (app-region in styles.css)
                    form.webview.CoreWebView2.Settings.IsNonClientRegionSupportEnabled = True
                except Exception as e:
                    log.debug("Dragging goes through the page: %s", e)
            form.Invoke(Action(on_its_thread))
            first, controls._bar = controls._bar is None, bar
            if first:
                titlebar.fit(window, bar)  # the page may have been loaded for a while (started in the tray)
        except Exception as e:
            log.warning("Kept the normal title bar: %s", e)

    def loaded():
        if controls._bar:
            titlebar.fit(window, controls._bar)

    window.events.shown += shown
    window.events.loaded += loaded


def _start_taskbar(window, local: str, quitting: threading.Event, data_dir: Path, app) -> None:
    """Previous, play/pause, next and repeat under Pulsar's picture in the taskbar (taskbar.py)."""
    if os.name != "nt":
        return
    from . import taskbar

    store = PeerStore(data_dir)

    def where() -> tuple[str, dict]:
        """The Pulsar this window shows: the main PC's or this one."""
        p = store.load()
        return (p.url, {"x-pulsar-token": p.token}) if p.paired and p.remote else (local, {})

    def read() -> dict:
        base, headers = where()
        if base == local and app is not None:
            p = app.state.player
            return {"current": p.current, "playing": p.playing, "repeat": p.repeat}
        return httpx.get(f"{base}/api/player", timeout=3, headers=headers).json()

    def click(button: int) -> None:
        def run():
            base, headers = where()
            try:
                if button == taskbar.REPEAT:
                    httpx.post(f"{base}/api/player/repeat", timeout=3, headers=headers, json={"mode": taskbar.NEXT_REPEAT[buttons.state.get("repeat", "off")]})
                else:
                    httpx.post(f"{base}/api/player/{('previous', 'toggle', 'next')[button]}", timeout=3, headers=headers)
            except Exception as e:
                log.info("Taskbar button: %s", type(e).__name__)
        threading.Thread(target=run, daemon=True).start()  # never hold up the window

    try:
        buttons = taskbar.Buttons(click)
    except Exception as e:
        log.info("No taskbar buttons: %s", e)
        return

    def attach(*_):
        try:
            from System import Action  # pythonnet, which pywebview uses on Windows
            form = window.native

            def on_its_thread():
                try:
                    buttons.attach(int(form.Handle.ToInt64()))
                except Exception as e:
                    log.warning("No taskbar buttons: %s", e)
            form.Invoke(Action(on_its_thread))
        except Exception as e:
            log.warning("No taskbar buttons: %s", e)

    window.events.shown += attach
    threading.Thread(target=taskbar.follow, args=(read, buttons.update, quitting), name="pulsar-taskbar", daemon=True).start()


def _has_tray() -> bool:
    try:
        import pystray  # noqa: F401
        from PIL import Image  # noqa: F401
        return True
    except Exception:
        return False


def _start_tray(window, local: str, quitting: threading.Event, data_dir: Path | None = None, on_quit=None):
    try:
        import pystray
        from PIL import Image
    except Exception as e:  # not installed, or a Linux desktop without a place for one
        log.info("No tray icon (%s); closing the window will quit Pulsar.", e)
        return None

    store = PeerStore(data_dir) if data_dir else None
    peer = lambda: store.load() if store else None  # noqa: E731

    def on_main() -> bool:
        p = peer()
        return bool(p and p.paired and p.remote)

    def cmd(path):
        def run(*_):
            p = peer()
            # The music plays wherever the window is: the main PC's Pulsar or this one.
            base, headers = (p.url, {"x-pulsar-token": p.token}) if on_main() else (local, {})
            try:
                httpx.post(f"{base}/api/player/{path}", timeout=3, headers=headers)
            except Exception:
                pass
        return run

    def toggle_main(icon, *_):
        p = peer()
        if not (p and p.paired):
            return
        p.remote = not p.remote
        store.save(p)
        if p.remote and _already_running(p.url, p.token):
            window.load_url(p.open_url(local))
        else:
            p.remote = False
            store.save(p)
            window.load_url(f"{local}/?device=This%20PC#/settings")
        window.show()
        icon.update_menu()

    def show(*_):
        window.show()
        window.restore()

    def quit_app(icon, *_):
        quitting.set()
        if on_quit:
            on_quit()
        icon.stop()
        window.destroy()

    menu = pystray.Menu(
        pystray.MenuItem("Open Pulsar", show, default=True),
        pystray.MenuItem("Play / pause", cmd("toggle")),
        pystray.MenuItem("Next", cmd("next")),
        pystray.MenuItem("Previous", cmd("previous")),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Use main PC's Pulsar", toggle_main, checked=lambda _: on_main(),
                         visible=lambda _: bool(peer() and peer().paired)),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit Pulsar", quit_app),
    )
    icon = pystray.Icon("Pulsar", Image.open(_asset("icons", "tray.png")), f"Pulsar {__version__}", menu)
    try:
        icon.run_detached()
    except Exception as e:
        log.warning("No tray icon: %s", e)
        return None
    return icon


def run() -> None:
    if os.name == "nt":
        try:  # crisp text on high-DPI screens and Pulsar's own taskbar icon
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Pulsar.Player")
        except Exception:
            pass
    main()


if __name__ == "__main__":
    run()
