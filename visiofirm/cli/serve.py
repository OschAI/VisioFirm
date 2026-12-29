"""Running the server and the job worker.

The uvicorn wiring lives here rather than in a top-level ``run`` module: that
module was never copied into the container image, and shipping a module called
``run`` to PyPI puts it on every user's import path.
"""

from __future__ import annotations

import argparse
import contextlib
import signal
import socket
import sys
import threading
import webbrowser
from contextlib import AbstractContextManager

from visiofirm.cli import console
from visiofirm.cli.arguments import Commands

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

If you face an error, `visiofirm support-bundle` writes a redacted zip to attach to
https://github.com/OschAI/VisioFirm/issues
"""


def _url(host: str, port: int) -> str:
    local = host in ("", "0.0.0.0", "127.0.0.1")
    return f"http://{'localhost' if local else host}:{port}"


def _bindable(host: str, port: int) -> bool:
    """Whether uvicorn could listen there: same family as ``host``, and SO_REUSEADDR
    like uvicorn, so connections still in TIME_WAIT don't count as taken. On Windows uvicorn
    does without: with it, the port of a server that is running could be had too."""
    try:
        family, kind, proto, _, address = socket.getaddrinfo(host or None, port, type=socket.SOCK_STREAM)[0]
    except socket.gaierror:
        return False
    with socket.socket(family, kind, proto) as probe:
        if sys.platform != "win32":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(address)
        except OSError:
            return False
    return True


def free_port(start: int, host: str) -> int:
    """First free port at or above ``start``."""
    for port in range(start, 65536):
        if _bindable(host, port):
            return port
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

    if not port:
        port = free_port(8000, host)
    elif not _bindable(host, port):
        # Checked before the banner: uvicorn would announce the server, then fail to bind.
        console.error(
            f"Port {port} on {host} is already in use: pick another with --port, or 0 for a free one."
        )
        return 1
    return run(host=host, port=port, open_browser=open_browser, log_level=args.log_level or "info")


def _end_when_the_terminal_is_closed() -> None:
    """Like ``kill``: what is being done is finished first. Left alone where it is ignored, as with nohup."""
    if sys.platform == "win32" or threading.current_thread() is not threading.main_thread():
        return
    if signal.getsignal(signal.SIGHUP) is not signal.SIG_IGN:
        signal.signal(signal.SIGHUP, lambda *_: signal.raise_signal(signal.SIGTERM))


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

    class Announced(uvicorn.Server):
        """Says last, once it answers, where to open it: uvicorn names the bind address, and no browser opens 0.0.0.0."""

        async def startup(self, sockets: list[socket.socket] | None = None) -> None:
            await super().startup(sockets)
            if self.started:
                print(BANNER.format(version=visiofirm.__version__, url=_url(host, port)), flush=True)
                if open_browser:
                    threading.Thread(target=webbrowser.open, args=[_url(host, port)], daemon=True).start()

    app = visiofirm.create_app()
    # No reload option: uvicorn's reloader needs an import string, and
    # passing it a built app silently does nothing at all.
    config = uvicorn.Config(app=app, host=host, port=port, access_log=False, log_level=log_level)
    _end_when_the_terminal_is_closed()
    with contextlib.suppress(KeyboardInterrupt):  # how a server is stopped, not a failure
        Announced(config).run()
    return 0


def worker(args: argparse.Namespace) -> int:
    """Claim and execute queued jobs; ``main`` reports a VisioFirmError."""
    import visiofirm
    from visiofirm.config import get_settings
    from visiofirm.observability.logs import configure_logging
    from visiofirm.services.jobs import JobBackend
    from visiofirm.services.worker import run_worker

    settings = get_settings()
    configure_logging(settings.logs_dir, settings.log_level)

    def plugins(jobs: JobBackend) -> AbstractContextManager[None]:
        """Their hooks take the application, so a worker has one too, which serves nobody."""
        app = visiofirm.create_app()
        from visiofirm.create_app import plugins_running  # after the function of that name was looked up

        app.state.settings, app.state.jobs, app.state.worker = settings, jobs, True
        return plugins_running(app)

    _end_when_the_terminal_is_closed()
    try:
        return run_worker(args.redis_url, pool=args.pool, around=plugins)
    except KeyboardInterrupt:  # how a worker is stopped, not a failure
        return 0


def add_commands(sub: Commands) -> None:
    serve_parser = sub.add_parser("serve", help="Start the web application.")
    add_serve_arguments(serve_parser)
    serve_parser.set_defaults(run=serve)

    worker_parser = sub.add_parser("worker", help="Claim and execute queued jobs.")
    worker_parser.add_argument("--redis-url", help="Queue URL (default: from settings).")
    worker_parser.add_argument("--pool", default="default", help="Queue to take jobs from, e.g. gpu.")
    worker_parser.set_defaults(run=worker)
