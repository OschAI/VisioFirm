"""The commands put together, and one of them run."""

from __future__ import annotations

import argparse
import io
import sys

from visiofirm.cli import (
    accounts,
    administration,
    analytics,
    clones,
    comments,
    console,
    database,
    depth,
    doctor,
    failures,
    fields,
    images,
    incidents,
    ocr,
    preferences,
    projects,
    responses,
    runs,
    schema,
    serve,
    sets,
    setup,
    sign_in,
    suggestions,
    tasks,
    templates,
    uploads,
    versions,
    videos,
    webhooks,
    workflow,
)
from visiofirm.cli.arguments import CommandParser
from visiofirm.cli.whole import ending_like_ctrl_c
from visiofirm.config import get_settings
from visiofirm.errors import InvalidSettings
from visiofirm.plugins import load_plugins, registry

# In the order in which `visiofirm --help` lists their commands.
FEATURES = (
    serve,
    setup,
    doctor,
    database,
    accounts,
    projects,
    sign_in,
    clones,
    versions,
    uploads,
    tasks,
    schema,
    fields,
    responses,
    templates,
    workflow,
    images,
    comments,
    sets,
    suggestions,
    runs,
    analytics,
    ocr,
    videos,
    depth,
    webhooks,
    preferences,
    administration,
    incidents,
)


def build_parser(*, plugins: bool = True) -> argparse.ArgumentParser:
    parser: argparse.ArgumentParser = CommandParser(
        prog="visiofirm",
        description="Fast, mostly-automated annotation for computer vision datasets.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Run `visiofirm setup` the first time, then `visiofirm` to start.",
    )
    parser.add_argument("-V", "--version", action="store_true", help="Print the version and exit.")
    serve.add_serve_arguments(parser)
    parser.set_defaults(run=None)  # each command sets its own

    sub = parser.add_subparsers(dest="command", metavar="<command>")
    for feature in FEATURES:
        feature.add_commands(sub)
    if plugins:
        load_plugins()
        for add in registry.cli_commands:
            add(sub)
    return parser


def _first_run() -> bool:
    """No configuration and no accounts: the wizard is the right landing place."""
    if get_settings().config_file.is_file():
        return False
    try:
        from visiofirm.accounts.user import init_db
        from visiofirm.db.users import get_account_store

        init_db()
        return not get_account_store().users()
    except Exception:  # an unreadable database is not a first run
        return False


def main(argv: list[str] | None) -> int:
    """Run a command, whatever ends it; see :func:`visiofirm.cli.main`."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")  # a tick that a terminal cannot show is no failure
    with ending_like_ctrl_c():
        try:
            return _run_words(sys.argv[1:] if argv is None else argv)
        except (KeyboardInterrupt, Exception) as exc:
            return failures.explain(exc)


def _run_words(words: list[str]) -> int:
    # The one command that puts a wrong setting right; plugins may read the settings as they load.
    repairs = words[:2] == ["config", "set"]
    if not repairs:
        _need_settings(words)
    code = _run(build_parser(plugins=not repairs).parse_args(words))
    sys.stdout.flush()  # here, where a reader that is gone can be told from a failure
    return code


def _need_settings(words: list[str]) -> None:
    """Refuse a setting that cannot be used, or only tell of it to who asks for help: the way out is there."""
    try:
        get_settings()
    except InvalidSettings as exc:
        if not {"-h", "--help", "-V", "--version"}.intersection(words):
            raise
        for problem in exc.problems:
            console.warn(problem)


def _run(args: argparse.Namespace) -> int:
    if args.version:
        from visiofirm.version import __version__

        print(f"VisioFirm v{__version__}")
        return 0
    if args.run is not None:
        code: int = args.run(args)
        return code

    # No subcommand: serve, after offering setup on a fresh install.
    if console.interactive() and _first_run():
        console.heading("No configuration found — let's set VisioFirm up.")
        console.hint("Skip this with Ctrl-C; `visiofirm setup` runs it again later.")
        if setup.wizard(args) != 0:
            return 1
        if not console.confirm("\nStart the server now", default=True):
            return 0
    return serve.serve(args)
