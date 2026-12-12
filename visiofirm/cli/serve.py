"""Running the server and the job worker.

The uvicorn wiring lives here rather than in a top-level ``run`` module: that
module was never copied into the container image, and shipping a module called
``run`` to PyPI puts it on every user's import path.
"""

from __future__ import annotations

import argparse
import atexit
import socket
import threading
import webbrowser

from visiofirm.cli import console

BANNER = r"""
WELCOME TO
 __      ___     _       ______ _
  \ \    / (_)   (_)     |  ____(_)
   \ \  / / _ ___ _  ___ | |__   _ _ __ _ __ ___
    \ \/ / | / __| |/ _ \|  __| | | '__| '_ ` _ \
     \  /  | \__ \ | (_) | |    | | |  | | | | | |
      \/   |_|___/_|\___/|_|    |_|_|  |_| |_| |_|

You are currently running the version:
VisioFirm v{version}

VisioFirm running on {url}
Stay updated by visiting our GitHub Repository https://github.com/OschAI/VisioFirm

If you face an error, please report the content of the json error tracker to
https://github.com/OschAI/VisioFirm/issues
"""


def _url(host: str, port: int) -> str:
    local = host in ("", "0.0.0.0", "127.0.0.1")
    return f"http://{'localhost' if local else host}:{port}"


def free_port(start: int, host: str) -> int:
    """First free port at or above ``start``."""
    for port in range(start, 65536):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind((host, port))
                return port
            except OSError:
                continue
    raise OSError(f"No free port at or above {start}")


def add_serve_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--host", help="Bind address (default: from settings, 127.0.0.1).")
    parser.add_argument(
        "--port", type=int, help="Port (default: from settings, else the first free from 8000)."
    )
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser window.")
    parser.add_argument(
        "--log-level",
        choices=["critical", "error", "warning", "info", "debug"],
        help="uvicorn log level (default: info).",
    )
    parser.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help="Ask for the address, port and browser behaviour before starting.",
    )


def serve(args: argparse.Namespace) -> int:
    from visiofirm.config import get_settings

    settings = get_settings()
    host = args.host or settings.host
    port = args.port or settings.port
    open_browser = not args.no_browser

    if args.interactive:
        if not console.interactive():
            console.error("--interactive needs a terminal.")
            return 2
        console.heading("Start VisioFirm")
        host = console.ask("Bind address", host)
        port = console.ask_int("Port (0 picks the first free one from 8000)", port)
        open_browser = console.confirm("Open a browser window", default=open_browser)

    port = port or free_port(8000, host)
    return run(host=host, port=port, open_browser=open_browser, log_level=args.log_level or "info")


def run(
    *,
    host: str,
    port: int,
    open_browser: bool = True,
    log_level: str = "info",
) -> int:
    """Build the app and serve it until interrupted."""
    import uvicorn

    import visiofirm
    from visiofirm.errortracker import VFSessionTracker

    app = visiofirm.create_app()
    print(BANNER.format(version=visiofirm.__version__, url=_url(host, port)))

    # Claimed before startup so the lifespan adopts it rather than making its
    # own, which is what lets the session summary print on exit.
    tracker = VFSessionTracker()
    tracker.start_session()
    app.state.tracker = tracker
    atexit.register(lambda: tracker.end_session(print_path=True))

    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(_url(host, port))).start()

    uvicorn.Server(
        # No reload option: uvicorn's reloader needs an import string, and
        # passing it a built app silently does nothing at all.
        uvicorn.Config(app=app, host=host, port=port, access_log=False, log_level=log_level)
    ).run()
    return 0


def worker(args: argparse.Namespace) -> int:
    """Claim and execute queued jobs."""
    from visiofirm.errors import VisioFirmError
    from visiofirm.services.queue import run_worker

    try:
        return run_worker(args.redis_url)
    except VisioFirmError as exc:
        console.error(exc.detail)
        for name, value in exc.context.items():
            console.hint(f"  {name}: {value}")
        return 1
    except KeyboardInterrupt:
        return 0
