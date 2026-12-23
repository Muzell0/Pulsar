"""Pulsar as a desktop app: its own window, a tray icon, and the server inside.

    python -m pulsar.desktop        (or Pulsar.exe once built with build.bat)

- The window uses the system's web engine (Edge WebView2 on Windows), so there's
  no browser and no bundled copy of Chrome.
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

from . import __version__
from .app import create_app
from .config import load_settings, move_old_install, save_settings
from .diagnostics import setup_logging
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


def main() -> None:
    _dpi_aware()
    import webview  # pywebview

    moved = move_old_install()  # first run of the installed app after an install.bat copy
    settings = load_settings()
    setup_logging(settings.data_dir)
    if moved:
        log.info("Moved your library and settings over from the install.bat copy: %s", moved)  # pythonw has no console, so the log file is the only record
    if settings.path and not settings.path.exists():
        save_settings(settings)  # first run: create a settings file the app can update
    local = f"http://127.0.0.1:{settings.port}"
    server = None
    wait_for_port(settings.host, settings.port)  # after an update restart, let the old copy exit
    app = None

    if _port_free(settings.host, settings.port):
        app = create_app(settings)
        config = uvicorn.Config(app, host=settings.host, port=settings.port, log_level="warning")
        server = uvicorn.Server(config)
        threading.Thread(target=server.run, name="pulsar-server", daemon=True).start()
        for _ in range(100):  # wait up to ~10 s for the server
            if _already_running(local):
                break
            time.sleep(0.1)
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

    window.events.closing += on_closing
    window.events.shown += lambda: _set_window_icon(window)
    _own_titlebar(window, controls)

    tray = _start_tray(window, local, quitting, settings.data_dir)
    _start_taskbar(window, local, quitting, settings.data_dir, app)

    if app is not None:
        def restart():
            quitting_for_restart.set()
            if app.state.updater.status.mode != "exe":  # the installer opens the new version itself
                relaunch("pulsar.desktop")
            quitting.set()
            if tray:
                tray.stop()
            window.destroy()

        app.state.updater.restart = restart
        app.state.open_signin = _signin_opener(webview)

    webview.start(private_mode=False, storage_path=str(settings.data_dir / "webview"))
    # webview.start returns once every window is gone
    if tray:
        tray.stop()
    if server:
        server.should_exit = True
    if app is None:
        return
    up = app.state.updater
    if settings.auto_update and up.status.behind and not quitting_for_restart.is_set():
        try:  # like Singularity: a waiting update installs as Pulsar closes
            up._apply_blocking()
            log.info("Installed the waiting update on quit.")
        except Exception as e:
            log.warning("Couldn't install the update on quit: %s", e)
    # The installed app: the new version's installer runs now that Pulsar has let go of its files.
    up.run_pending_installer(reopen=quitting_for_restart.is_set())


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


def _set_window_icon(window) -> None:
    """Show Pulsar's icon (not Python's) on the window and taskbar."""
    if os.name != "nt":
        return
    try:
        from System import Action  # pythonnet, which pywebview uses on Windows
        from System.Drawing import Icon

        form = window.native
        ico = str(_asset("icons", "pulsar.ico"))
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


def _start_tray(window, local: str, quitting: threading.Event, data_dir: Path | None = None):
    try:
        import pystray
        from PIL import Image
    except Exception as e:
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
    icon.run_detached()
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
