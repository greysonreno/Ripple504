"""Desktop launcher for the Crescent HR Commission Calculator.

Starts the local web server (bound to 127.0.0.1 only) on a free port, then
opens it in a native desktop window if pywebview is available, otherwise in the
default web browser. Everything runs offline.

Usage:
    python run.py                 # launch the desktop app
    python run.py --no-window     # just run the server and print the URL
    python run.py --port 5000     # force a specific port
"""
from __future__ import annotations

import argparse
import socket
import sys
import threading
import time
from wsgiref.simple_server import make_server

from app import __app_name__
from app.server import create_app


def _free_port(preferred: int = 0) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", preferred))
        except OSError:
            s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _serve(app, host: str, port: int):
    """Run a production-grade WSGI server (waitress) if present, else stdlib."""
    try:
        from waitress import serve as waitress_serve
        # A single worker thread keeps SQLite access serial for this
        # single-user desktop tool (avoids cross-thread contention).
        waitress_serve(app, host=host, port=port, threads=1, _quiet=True)
    except Exception:
        make_server(host, port, app).serve_forever()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__app_name__)
    parser.add_argument("--port", type=int, default=0, help="port (default: auto)")
    parser.add_argument("--no-window", action="store_true",
                        help="run headless; do not open a window/browser")
    args = parser.parse_args(argv)

    host = "127.0.0.1"
    port = _free_port(args.port or 8731)
    url = f"http://{host}:{port}/"

    app = create_app()

    server_thread = threading.Thread(target=_serve, args=(app, host, port), daemon=True)
    server_thread.start()

    print(f"{__app_name__} running at {url}")
    if args.no_window:
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0

    # Give the server a moment to come up.
    time.sleep(0.6)

    # Preferred: a native desktop window via pywebview.
    try:
        import webview  # type: ignore
        webview.create_window(__app_name__, url, width=1180, height=820, min_size=(900, 640))
        webview.start()
        return 0
    except Exception:
        pass

    # Fallback: open in the default browser and keep the server alive.
    import webbrowser
    webbrowser.open(url)
    print("Opened in your browser. Close this window to quit the app.")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
