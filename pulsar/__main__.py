"""Run Pulsar:  python -m pulsar  [--host 0.0.0.0] [--port 8765] [--open]"""
from __future__ import annotations

import argparse
import os
import webbrowser

import uvicorn

from . import helpers, safe
from .config import load_settings
from .diagnostics import setup_logging
from .updater import relaunch, wait_for_port


def main() -> None:
    parser = argparse.ArgumentParser(prog="pulsar", description="Pulsar music server")
    parser.add_argument("--host", help="address to listen on (default from pulsar.toml, else 127.0.0.1)")
    parser.add_argument("--port", type=int, help="port (default 8765)")
    parser.add_argument("--open", action="store_true", help="open the player in your browser")
    args = parser.parse_args()

    settings = load_settings()
    setup_logging(settings.data_dir)
    if safe.arrive(settings.data_dir, settings.path):  # everything from your old PC, set ready before the restart
        settings = load_settings()
    helpers.activate(settings.data_dir)  # a newer yt-dlp, before anything uses it
    from .app import create_app
    if args.host:
        settings.host = args.host
    if args.port:
        settings.port = args.port

    if settings.host not in ("127.0.0.1", "localhost", "::1") and not settings.token:
        print(
            "\n  Heads up: Pulsar is listening beyond this computer with no token set.\n"
            "  Anyone who can reach this address can control it. Set `token` in pulsar.toml.\n"
        )

    url = f"http://{'127.0.0.1' if settings.host in ('0.0.0.0', '::') else settings.host}:{settings.port}"
    print(f"\n  Pulsar is up at {url}\n")
    if args.open and not os.environ.get("PULSAR_RESTARTED"):
        webbrowser.open(url + (f"/?token={settings.token}" if settings.token else ""))
    wait_for_port(settings.host, settings.port)  # after an update restart
    app = create_app(settings)

    def restart():
        app.state.trace.closed()
        relaunch("pulsar")
        os._exit(0)

    app.state.updater.restart = restart
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="warning", log_config=None)  # its errors go to our log


if __name__ == "__main__":
    main()
