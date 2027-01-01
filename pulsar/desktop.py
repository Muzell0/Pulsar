"""Pulsar as a desktop app: its own window, a tray icon, and the server inside.

    python -m pulsar.desktop        (or Pulsar.exe once built with build.bat)

- The window uses the system's web engine (Edge WebView2 on Windows, WebKit on a Mac and on Linux),
  so there's no browser and no bundled copy of Chrome. A Linux without WebKitGTK gets a browser window.
- Closing the window hides it to the tray and the music keeps playing. Quit from
  the tray menu.
- Your phone and Stella keep working while the app is open, same as before.
"""
from __future__ import annotations

import html
import logging
import os
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn

from . import __version__, frame, helpers, jumplist, memory, safe, webengine
from .alone import Alone, call
from .config import load_settings, move_old_install, save_settings
from . import pc
from .diagnostics import setup_logging
from .hotkeys import Hotkeys
from .sync import PeerStore
from .titlebar import WindowApi
from .updater import Updater, UpdateError, relaunch, wait_for_port

log = logging.getLogger("pulsar.desktop")

BG = "#0e0b20"
GOODBYE = 8.0  # seconds the server gets to put the lights, the speakers and the wallpaper back


def _asset(*parts: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    p = base / "pulsar" / "web" / Path(*parts)
    return p if p.exists() else Path(__file__).resolve().parent / "web" / Path(*parts)


def _port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name != "nt":  # a port that was just closed rests for a minute, but it's free (on Windows this means something else)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host if host != "0.0.0.0" else "127.0.0.1", port))
            return True
        except OSError:
            return False


def _already_running(url: str, token: str = "") -> bool:
    try:
        headers = {"x-pulsar-token": token} if token else {}
        return call("GET", f"{url}/api/info", timeout=1.5, headers=headers).json().get("name") == "Pulsar"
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
    """Web engines keep a page silent until it's clicked. Pulsar starts songs by itself all the time (an alarm, a
    playlist from the taskbar, your phone), so its window is allowed to. Before the first window opens."""
    if os.name == "nt":
        flags, ours = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", ""), "--autoplay-policy=no-user-gesture-required"
        if ours not in flags:
            os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"{flags} {ours}".strip()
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
    alone = Alone(settings.data_dir)
    for _ in range(100):
        if _already_running(local):
            return _browser_window(url)
        if alone.take():
            break
        time.sleep(.25)  # it's just starting, or just closing
    from .app import create_app
    app = create_app(settings)
    server = uvicorn.Server(uvicorn.Config(app, host=settings.host, port=settings.port, log_level="warning", log_config=None, timeout_graceful_shutdown=2))  # open pages don't hold it up

    def restart():
        relaunch("pulsar.desktop")
        server.should_exit = True

    app.state.updater.restart = restart
    app.state.quit = lambda: setattr(server, "should_exit", True)
    if not os.environ.get("PULSAR_RELAUNCHED"):  # after an update its page is still open
        threading.Timer(1.5, _browser_window, (url,)).start()
    server.run()


def _mac_manners(window, ending) -> None:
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
            ending()
            return 1  # NSTerminateNow

        def applicationShouldHandleReopen_hasVisibleWindows_(self, app, visible):
            window.show()
            return True

        objc.classAddMethods(BrowserView.AppDelegate, [applicationShouldTerminate_, applicationShouldHandleReopen_hasVisibleWindows_])
    except Exception as e:
        log.warning("Mac window manners: %s", e)


def _say(text: str, ask: bool = False) -> bool:
    """A plain message box, for when there's no window to say it in. True when the answer was yes."""
    log.warning("%s", text)
    if os.name != "nt":
        return False
    import ctypes
    look = (0x4 | 0x20) if ask else 0x30  # yes and no with a question mark, or OK with a warning sign
    return ctypes.windll.user32.MessageBoxW(None, text, "Pulsar", look | 0x10000 | 0x40000) == 6  # in front of everything


def _starts(settings, n: int) -> None:
    """Writes down how many starts in a row didn't get anywhere. Never in the way: the disk may be full."""
    try:
        pc.save(settings.data_dir, {"starts": n})
    except OSError as e:
        log.warning("Couldn't count this start: %s", e)


def _older_instead(settings, ask=_say) -> bool:
    """Counts the starts that never got as far as the page. After two in a row it offers the version from before,
    if that's still on this PC. True when that one is being put back."""
    failed = pc.load(settings.data_dir).get("starts")
    failed = failed if isinstance(failed, int) else 0
    _starts(settings, failed + 1)
    if failed < 2:
        return False
    up = Updater(keep=settings.data_dir / "versions")
    if up.status.mode != "exe" or not up.status.back:
        return False
    _starts(settings, 1)  # asked: not again at the very next start
    if not ask(f"Pulsar {__version__} didn't open properly the last {failed} times.\n\nGo back to version {up.status.back}? "
               "Your library, playlists and settings stay as they are.", True):
        return False
    try:
        up.go_back()
        return up.run_pending_installer(reopen=True)
    except (UpdateError, OSError) as e:
        ask(f"That didn't work. {e}\n\nDownload Pulsar-Setup.exe from GitHub and run it: your library stays.", False)
        return False


def _cant_start(webview, settings, what: str, fix: str) -> None:
    """A window that says what's wrong, instead of one that stays empty."""
    log.error("Pulsar couldn't start: %s", what)
    webview.create_window("Pulsar", width=620, height=400, background_color=BG, text_select=True, html=(
        f"<body style='background:{BG};color:#eeeaff;font:15px/1.5 \"Segoe UI\",system-ui,sans-serif;padding:28px 32px'><h1 style='font-size:22px;margin:0 0 12px'>Pulsar can't start</h1>"
        f"<p>{html.escape(what, False)}</p><p>{html.escape(fix, False)}</p>"
        f"<p style='opacity:.7;font-size:13px'>More about what happened: {html.escape(str(settings.data_dir / 'pulsar.log'))}</p></body>"))
    webview.start()


def _serve(app, settings) -> tuple[uvicorn.Server, threading.Thread]:
    """The server, in its own thread. Up, or its thread has ended, by the time this returns."""
    server = uvicorn.Server(uvicorn.Config(app, host=settings.host, port=settings.port, log_level="warning", log_config=None, timeout_graceful_shutdown=2))  # open pages don't hold it up

    def run():
        try:
            server.run()
        except SystemExit:  # how it says it couldn't start: the log has why
            pass
    thread = threading.Thread(target=run, name="pulsar-server", daemon=True)
    thread.start()
    end = time.monotonic() + 60
    while not server.started and thread.is_alive() and time.monotonic() < end:
        time.sleep(0.01)
    return server, thread


def _goodbye(app, server, thread, wait: float = GOODBYE) -> None:
    """Stop the server and give it a moment: it puts the wallpaper, the lights and the speakers back and writes down
    that Pulsar closed the normal way."""
    server.should_exit = True
    thread.join(wait)
    if thread.is_alive():
        log.warning("Closing took longer than %d seconds", wait)
        app.state.trace.closed()


def _surely_gone(after: float = 10) -> None:
    """Something that never finishes (a download, a web engine that hangs) can't keep a closed Pulsar in memory."""
    def end():
        time.sleep(after)
        os._exit(0)
    threading.Thread(target=end, name="pulsar-end", daemon=True).start()


def _engine() -> bool:
    """--engine: Mission Control started this one. Only the tray icon at first, and no update as it closes."""
    return "--engine" in sys.argv


def _hidden() -> bool:
    return "--tray" in sys.argv or _engine()


def main() -> None:
    _dpi_aware()

    moved = move_old_install()  # first run of the installed app after an install.bat copy
    settings = load_settings()
    setup_logging(settings.data_dir)
    local = f"http://127.0.0.1:{settings.port}"
    if "--quit" in sys.argv:
        try:
            call("POST", f"{local}/api/pc/quit", timeout=5)
        except Exception:
            pass  # it isn't running
        return
    windowed = own_window()
    page, files = jumplist.page_from(sys.argv), jumplist.files_from(sys.argv)
    wait_for_port(settings.host, settings.port)  # after an update restart, let the old copy exit
    alone = Alone(settings.data_dir)
    if windowed:
        taken = alone.hand_over(local, page, files, quiet=_hidden() and not os.environ.get("PULSAR_RELAUNCHED"))
        if taken is None:
            _say("Pulsar is already open, but it doesn't answer. Restart your PC, or end Pulsar in Task Manager, and open it again.")
        if taken is not False:
            return
        if _older_instead(settings):
            return
    if safe.arrive(settings.data_dir, settings.path):  # everything from your old PC, set ready before the restart
        settings = load_settings()
    helpers.activate(settings.data_dir)  # a newer yt-dlp, before anything uses it
    if moved:
        log.info("Moved your library and settings over from the install.bat copy: %s", moved)  # pythonw has no console, so the log file is the only record
    if settings.path and not settings.path.exists():
        save_settings(settings)  # first run: create a settings file the app can update
    if not windowed:
        return _in_browser(settings, local)
    _let_it_play()
    import webview  # pywebview
    server = app = None

    def sorry(what: str, fix: str) -> None:
        alone.drop()  # so opening it again tries again
        _cant_start(webview, settings, what, fix)
    change_port = f"open {settings.path or 'pulsar.toml'} in Notepad, change port to another number, like {settings.port + 1}, and open Pulsar again."
    if _port_free(settings.host, settings.port):
        try:
            from .app import create_app
            app = create_app(settings)
        except Exception as e:
            log.exception("Starting")
            return sorry(f"Something went wrong while opening your library ({type(e).__name__}: {e}).",
                         "Restart your PC and try again. If it stays like this, run Pulsar-Setup.exe from GitHub again: your library stays as it is.")
        server, thread = _serve(app, settings)
        if not thread.is_alive():
            return sorry(f"Its own server couldn't start on port {settings.port}.", f"Restart your PC and try again. If it stays like this, {change_port}")
    elif not _already_running(local):
        return sorry(f"Another program is using port {settings.port}, which Pulsar needs to talk to its window and your phone.",
                     f"Close that program, or restart your PC. If it stays like this, {change_port}")
    else:  # a Pulsar that was started in a terminal: this is a window on it
        for path, body in (("open", {"paths": files} if files else None), ("show", {"page": page, "play": True} if page else None)):
            if body:
                try:
                    call("POST", f"{local}/api/pc/{path}", json=body, timeout=15)
                except Exception as e:
                    log.info("Couldn't reach the open Pulsar: %s", e)

    start_url = f"{local}/?device=This%20PC#/home"
    peer = PeerStore(settings.data_dir).load()
    if peer.paired and peer.remote:  # Settings > Your other PCs: use the main PC's Pulsar here
        start_url = peer.open_url(local) if _already_running(peer.url, peer.token) else f"{local}/?mainoff=1#/home"
    # --tray: started with Windows (the setup's "Start Pulsar with Windows"): only the tray icon at first.
    controls = WindowApi()
    window = webview.create_window(
        "Pulsar", start_url, width=1360, height=860, min_size=(420, 560), background_color=BG, text_select=False,
        hidden=_hidden() and _has_tray(), js_api=controls,
    )

    quitting = threading.Event()
    quitting_for_restart = threading.Event()
    tray = None

    def on_closing():
        _remember_place(window, settings.data_dir)
        if quitting.is_set() or not _has_tray():
            return True
        window.hide()  # keep playing in the tray
        return False

    def opened():
        if pc.load(settings.data_dir).get("starts"):
            _starts(settings, 0)

    window.events.closing += on_closing
    window.events.loaded += opened
    window.events.shown += lambda: _set_window_icon(window, pc.load(settings.data_dir).get("icon") or "")
    _where_it_was(window, settings.data_dir)

    def leave(restart: bool = False):
        """Every way out goes through here: the tray, the apps menu, an update, a restart."""
        if quitting.is_set():
            return
        quitting.set()
        if tray:
            tray.stop()
        if app is not None:
            if restart:
                quitting_for_restart.set()
                if not app.state.updater.pending_installer:  # a waiting setup opens the new version itself
                    relaunch("pulsar.desktop", ["--engine"] if _engine() else [] if _in_sight(window) else ["--tray"])
            desk, app.state.desktop = app.state.desktop, None  # opening Pulsar now waits for this one to be gone
            desk.close_all()
        window.destroy()

    def shutting_down():
        """The PC is shutting down (or Cmd+Q on a Mac): this program ends any moment. Windows gives it about five seconds."""
        quitting.set()
        _remember_place(window, settings.data_dir)
        _starts(settings, 0)
        if server:
            _goodbye(app, server, thread, 4)

    _own_titlebar(window, controls, shutting_down)
    if app is not None:
        app.state.desktop = desk = Desk(webview, window, local, settings, app)
        window.events.shown += lambda: desk.ready(page, files)
        app.state.updater.restart = lambda: threading.Thread(target=leave, args=(True,), name="pulsar-restart").start()  # the server itself asks: it has to keep going until the window is gone
        app.state.open_signin = _signin_opener(webview, desk.small)
        app.state.quit = leave
        app.state.mode = "engine" if _engine() else "window"
        _mind_the_engine(window, app.state.trace, settings.data_dir, quitting, controls, restart=lambda: leave(restart=True))
    tray = _start_tray(window, local, settings.data_dir, leave)
    if app is not None:
        desk.tray = tray
    _start_taskbar(window, local, quitting, settings.data_dir, app)
    _mac_manners(window, shutting_down)

    try:
        webview.settings["ALLOW_DOWNLOADS"] = True  # saving a picture, a spreadsheet or the file for a new PC asks where
    except (AttributeError, KeyError, TypeError):
        pass  # an older pywebview has no such setting
    webview.start(private_mode=False, storage_path=str(settings.data_dir / "webview"))
    # webview.start returns once every window is gone
    quitting.set()
    if tray:
        tray.stop()
    if app is None:
        return
    app.state.desktop = None
    desk.hotkeys.stop()
    _goodbye(app, server, thread)
    up, again = app.state.updater, quitting_for_restart.is_set()
    if not again and alone.wanted():
        log.info("Pulsar was opened again, so the update waits for the next time.")
        return
    # Like Singularity: a waiting update installs as Pulsar closes. Mission Control asks you first, so not there.
    if settings.auto_update and not again and not _engine():
        try:
            up.install_waiting()
        except Exception as e:
            log.warning("Couldn't install the update on quit: %s", e)
    # The installed app: the new version's installer runs now that Pulsar has let go of its files.
    up.run_pending_installer(reopen=again)


class Desk:
    """What the app's own windows can do for the page and the routes: the mini player, hotkeys, coming
    forward, and the playlists in the taskbar menu."""

    def __init__(self, webview, window, local: str, settings, app):
        self.webview, self.window, self.local, self.app = webview, window, local, app
        self.data_dir = settings.data_dir
        self.hotkeys = Hotkeys(self.press)
        self.small: dict[str, object] = {}  # the open little windows, by name
        self.tray = None  # the icon by the clock, when there is one
        self._listed = None
        self._started = False

    def ready(self, page: str | None, files: list[str] = ()) -> None:
        if self._started:
            return
        self._started = True
        self.hotkeys.set(pc.load(self.data_dir).get("hotkeys") or {})
        if page:
            call("POST", f"{self.local}/api/pc/show", json={"page": page, "play": True}, timeout=10)
        if files:
            def play():
                for _ in range(40):  # once the page is there to play it
                    if self.app.state.player.clients:
                        break
                    time.sleep(.25)
                call("POST", f"{self.local}/api/pc/open", json={"paths": list(files)}, timeout=20)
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
        frame.forward(self.window)
        if page:
            try:
                frame.within(self.window.evaluate_js, f"location.hash = '#/{page}'")
            except TimeoutError as e:
                log.warning("Couldn't open %s: %s", page, e)

    def offer(self, title: str, text: str, do: str) -> None:
        """A notification by the clock. Clicking it does `do`: "resume" the music, or "show" the window."""
        if not self.tray:
            return
        self.tray.on_offer = self.show if do == "show" else lambda: call("POST", f"{self.local}/api/player/{do}", timeout=5)

        def go():
            try:
                self.tray.notify(text[:200], title[:60])
            except Exception as e:  # not every desktop shows them
                log.debug("No notification: %s", e)
        threading.Thread(target=go, name="pulsar-notice", daemon=True).start()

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
        call("POST", f"{self.local}/api/{f'player/{path}' if path else 'say'}", json=body, timeout=3)

    def mini(self) -> None:
        self.toggle("mini", "Pulsar mini player", "mini.html", width=340, height=132, min_size=(260, 110))

    def wall(self) -> None:
        """Huge lyrics: all of the second screen, or a window you can make big yourself."""
        screens = list(getattr(self.webview, "screens", None) or [])
        other = next((s for s in screens if (getattr(s, "x", 0), getattr(s, "y", 0)) != (0, 0)), screens[-1:] and screens[-1])  # your main screen is the one that starts at 0, 0
        big = {"screen": other, "fullscreen": True} if len(screens) > 1 else {"width": 1280, "height": 720}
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
        where, moved = "spots" if os.name == "nt" else "windows", {}  # "spots" are in real pixels, which the older "windows" weren't
        if os.name == "nt":
            try:
                frame.put(w, name, (pc.load(self.data_dir).get(where) or {}).get(name))
            except Exception as e:
                log.warning("The lyrics stay where Windows put them: %s", e)
        w.events.moved += lambda x, y: moved.update(at=list(frame.box_of(w)[:2]) if os.name == "nt" else [int(x), int(y)])
        w.events.closed += lambda: moved and pc.save(self.data_dir, {where: {**(pc.load(self.data_dir).get(where) or {}), name: moved["at"]}})
        if name == "taskbar" and os.name == "nt":
            threading.Thread(target=self._stay_over, args=(name, w), name="pulsar-taskbar-lyrics", daemon=True).start()

    def _place(self, name: str, width: int, height: int) -> dict:
        """Where it was, if that's still on a screen. Otherwise the bottom of the first one. On Windows frame.py does this."""
        if os.name == "nt":
            return {}
        screens = [s for s in getattr(self.webview, "screens", None) or [] if hasattr(s, "width")]
        if not screens:
            return {}
        at = (pc.load(self.data_dir).get("windows") or {}).get(name)
        if isinstance(at, list) and len(at) == 2 and any(s.x - 40 <= at[0] < s.x + s.width - 80 and s.y - 10 <= at[1] < s.y + s.height - 20 for s in screens):
            return {"x": at[0], "y": at[1]}
        s = screens[0]
        return {"x": s.x + (8 if name == "taskbar" else (s.width - width) // 2), "y": s.y + s.height - height - (0 if name == "taskbar" else 90)}

    def _stay_over(self, name: str, window) -> None:
        """The taskbar comes to the front when you click it, so this goes back over it. A game has the screen to itself."""
        while self.small.get(name) is window:
            try:
                frame.stay_on_top(window, hidden=self.app.state.watch.gaming)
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


def _signin_opener(webview, small: dict | None = None):
    """Settings > YouTube sign-in > Sign in here: a small window on YouTube's sign-in page.

    Once it's back on youtube.com with a signed-in cookie, the YouTube cookies are
    copied out (signin.to_netscape keeps only YouTube's and Google's), handed to
    `done`, and the window closes itself. Closing it early calls done(None).
    The window shares the app's WebView2 profile, so signing in again later is
    usually just one click. `small` is where the open little windows are kept, so quitting closes this one too.
    """
    from urllib.parse import urlparse

    from .signin import SIGNIN_URL, YOUTUBE_HOSTS, signed_in, to_netscape

    current, small = {"window": None}, {} if small is None else small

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
        current["window"] = small["signin"] = w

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
            small.pop("signin", None)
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


def _where_it_was(window, data_dir: Path) -> None:
    """Open at the size and place the window was closed with."""
    if os.name != "nt":
        return

    def put():
        try:
            frame.place(window, pc.load(data_dir).get("window"))
        except Exception as e:
            log.warning("The window opens in the middle: %s", e)
    try:
        window.events.before_show += put
    except AttributeError:
        pass  # an older pywebview


def _remember_place(window, data_dir: Path) -> None:
    """On the window's own thread."""
    if os.name != "nt":
        return
    try:
        if (now := frame.read(window)) and now != pc.load(data_dir).get("window"):
            pc.save(data_dir, {"window": now})
    except Exception as e:
        log.debug("Where the window is: %s", e)


def _in_sight(window) -> bool:
    try:
        return os.name != "nt" or bool(window.native.Visible)
    except Exception:
        return True


def _mind_the_engine(window, trace, data_dir: Path, quitting: threading.Event, controls: WindowApi, restart) -> None:
    """A crash of the web engine is written down, and the window comes back (webengine.py)."""
    if os.name != "nt":
        return

    def reload():
        from System import Action
        if controls._bar:
            controls._bar.hide(False)  # no page, no close button of its own
        window.native.BeginInvoke(Action(lambda: window.native.webview.CoreWebView2.Reload()))

    minded = threading.Event()

    def mind():
        if not minded.is_set():
            minded.set()
            from System import Action
            window.native.Invoke(Action(lambda: webengine.look_after(window, mender, quitting)))

    mender = webengine.Mender(trace.note, reload, restart, pc.load(data_dir).get("mended"), lambda times: pc.save(data_dir, {"mended": times}))
    window.events.loaded += mind


def _own_titlebar(window, controls: WindowApi, ending=None) -> None:
    """Pulsar's top bar is the title bar (titlebar.py). `ending` runs when Windows shuts down."""
    if os.name != "nt":
        return
    from . import titlebar

    def shown():
        try:
            from System import Action  # pythonnet, which pywebview uses on Windows
            form, bar = window.native, controls._bar or titlebar.TitleBar()
            bar.ending = ending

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
        return call("GET", f"{base}/api/player", timeout=3, headers=headers).json()

    def click(button: int) -> None:
        def run():
            base, headers = where()
            try:
                if button == taskbar.REPEAT:
                    call("POST", f"{base}/api/player/repeat", timeout=3, headers=headers, json={"mode": taskbar.NEXT_REPEAT[buttons.state.get("repeat", "off")]})
                else:
                    call("POST", f"{base}/api/player/{('previous', 'toggle', 'next')[button]}", timeout=3, headers=headers)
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


def _hear_clicks(icon) -> None:
    """pystray can show a notification, but doesn't say when it's clicked."""
    icon.on_offer = None
    if os.name != "nt":
        return
    try:
        from pystray._util import win32
        usual = icon._message_handlers[win32.WM_NOTIFY]

        def heard(wparam, lparam):
            if lparam == 0x405 and icon.on_offer:  # NIN_BALLOONUSERCLICK
                do, icon.on_offer = icon.on_offer, None
                threading.Thread(target=do, name="pulsar-offer", daemon=True).start()
            return usual(wparam, lparam)
        icon._message_handlers[win32.WM_NOTIFY] = heard
    except Exception as e:
        log.info("Notifications can't be clicked: %s", e)


def _start_tray(window, local: str, data_dir: Path | None, leave):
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
                call("POST", f"{base}/api/player/{path}", timeout=3, headers=headers)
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
        frame.forward(window)
        icon.update_menu()

    def show(*_):
        frame.forward(window)

    def mark(icon, *_):
        """Something's wrong right now: the report gets the minute before this, without the window in the way."""
        p = peer()
        base, headers = (p.url, {"x-pulsar-token": p.token}) if on_main() else (local, {})
        try:
            call("POST", f"{base}/api/debug/mark", timeout=5, headers=headers, json={"text": "Marked from the icon by the clock"}).raise_for_status()
            said = "Marked. Copy the report in Settings, Updates and help, whenever you like."
        except Exception as e:
            log.info("Couldn't mark this moment: %r", e)
            said = "Pulsar didn't answer, so this couldn't be marked."
        try:
            icon.notify(said, "Pulsar")
        except Exception:  # some Linux desktops have no notifications
            pass

    menu = pystray.Menu(
        pystray.MenuItem("Open Pulsar", show, default=True),
        pystray.MenuItem("Play / pause", cmd("toggle")),
        pystray.MenuItem("Next", cmd("next")),
        pystray.MenuItem("Previous", cmd("previous")),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Use main PC's Pulsar", toggle_main, checked=lambda _: on_main(),
                         visible=lambda _: bool(peer() and peer().paired)),
        pystray.MenuItem("Something's wrong: mark this moment", mark),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit Pulsar", lambda *_: leave()),
    )
    icon = pystray.Icon("Pulsar", Image.open(_asset("icons", "tray.png")), f"Pulsar {__version__}", menu)
    _hear_clicks(icon)
    try:
        icon.run_detached()
    except Exception as e:
        log.warning("No tray icon: %s", e)
        return None
    return icon


def run() -> None:
    if os.name == "nt":
        try:  # Pulsar's own taskbar icon
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Pulsar.Player")
        except Exception:
            pass
    try:
        main()
    finally:
        _surely_gone()


if __name__ == "__main__":
    run()
