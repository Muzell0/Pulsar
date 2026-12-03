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
from .config import load_settings, save_settings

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


def _already_running(url: str) -> bool:
    try:
        return httpx.get(f"{url}/api/info", timeout=1.5).json().get("name") == "Pulsar"
    except Exception:
        return False


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    import webview  # pywebview

    settings = load_settings()
    if settings.path and not settings.path.exists():
        save_settings(settings)  # first run: create a settings file the app can update
    local = f"http://127.0.0.1:{settings.port}"
    server = None

    if _port_free(settings.host, settings.port):
        config = uvicorn.Config(create_app(settings), host=settings.host, port=settings.port, log_level="warning")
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
    window = webview.create_window(
        "Pulsar", start_url, width=1360, height=860, min_size=(420, 560), background_color=BG, text_select=False,
    )

    quitting = threading.Event()

    def on_closing():
        if quitting.is_set():
            return True
        window.hide()  # keep playing in the tray
        return False

    window.events.closing += on_closing

    tray = _start_tray(window, local, quitting)

    webview.start(private_mode=False, storage_path=str(settings.data_dir / "webview"))
    # webview.start returns once every window is gone
    if tray:
        tray.stop()
    if server:
        server.should_exit = True


def _start_tray(window, local: str, quitting: threading.Event):
    try:
        import pystray
        from PIL import Image
    except Exception as e:
        log.info("No tray icon (%s); closing the window will quit Pulsar.", e)
        return None


    def cmd(path):
        def run(*_):
            try:
                httpx.post(f"{local}/api/player/{path}", timeout=3)
            except Exception:
                pass
        return run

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
