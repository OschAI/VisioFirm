"""The ``visiofirm`` command line.

    visiofirm                       start the server and open a browser
    visiofirm setup                 interactive first-run configuration
    visiofirm serve   [-i] …        start the server, with options
    visiofirm worker                run queued jobs in a separate process
    visiofirm config  show|set|path
    visiofirm users   list|add|passwd|api-key
    visiofirm workspaces list|invite
    visiofirm projects list|show|archive|unarchive|delete
    visiofirm db      status|upgrade|import
    visiofirm doctor                check the install
    visiofirm support-bundle        a redacted zip for a bug report

``serve`` and ``worker`` are the two halves of a split deployment: the
platform serves the API and the UI without a model stack, and workers execute
inference. Run neither and you get both in one process, which is what bare
``visiofirm`` has always done.
"""

from __future__ import annotations

import argparse
import sys
from typing import TypeAlias

from visiofirm.cli import accounts, console, manage, remote, work
from visiofirm.cli import serve as serve_module
from visiofirm.cli import setup as setup_module


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="visiofirm",
        description="Fast, mostly-automated annotation for computer vision datasets.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Run `visiofirm setup` the first time, then `visiofirm` to start.",
    )
    parser.add_argument("-V", "--version", action="store_true", help="Print the version and exit.")
    serve_module.add_serve_arguments(parser)
    parser.set_defaults(run=None)  # each command sets its own

    sub = parser.add_subparsers(dest="command", metavar="<command>")

    serve_parser = sub.add_parser("serve", help="Start the web application.")
    serve_module.add_serve_arguments(serve_parser)
    serve_parser.set_defaults(run=serve_module.serve)

    worker_parser = sub.add_parser("worker", help="Claim and execute queued jobs.")
    worker_parser.add_argument("--redis-url", help="Queue URL (default: from settings).")
    worker_parser.add_argument(
        "--pool",
        default="default",
        help="Queue to take jobs from, e.g. gpu.",
    )
    worker_parser.set_defaults(run=serve_module.worker)

    sub.add_parser("setup", help="Interactive first-run configuration.").set_defaults(run=setup_module.wizard)
    sub.add_parser("doctor", help="Report what is installed and reachable.").set_defaults(run=manage.doctor)
    # Talking to a server, git-style: login, clone, pull, push, log, diff, commit, tag.
    remote.add_commands(sub)
    work.add_commands(sub)
    from visiofirm.plugins import load_plugins, registry

    load_plugins()
    for add in registry.cli_commands:
        add(sub)

    _add_config(sub)
    _add_users(sub)
    _add_workspaces(sub)
    _add_projects(sub)
    _add_db(sub)
    return parser


Commands: TypeAlias = "argparse._SubParsersAction[argparse.ArgumentParser]"


def _group(sub: Commands, name: str, help_text: str) -> Commands:
    parser = sub.add_parser(name, help=help_text)
    return parser.add_subparsers(dest="action", metavar="<action>", required=True)


def _add_config(sub: Commands) -> None:
    actions = _group(sub, "config", "Read and write stored settings.")
    actions.add_parser("show", help="Every setting, its value and where it came from.").set_defaults(
        run=setup_module.show_config
    )
    set_parser = actions.add_parser("set", help="Store settings, e.g. `config set port=9000`.")
    set_parser.add_argument("assignments", nargs="+", metavar="KEY=value")
    set_parser.set_defaults(run=setup_module.set_config)
    actions.add_parser("path", help="Print the configuration file path.").set_defaults(
        run=setup_module.config_path
    )


def _add_users(sub: Commands) -> None:
    actions = _group(sub, "users", "Manage accounts.")
    actions.add_parser("list", help="Every account on this install.").set_defaults(run=accounts.list_users)

    add = actions.add_parser("add", help="Create an account and its personal workspace.")
    add.add_argument("--username")
    add.add_argument("--email")
    add.add_argument("--password", help="Omit to be prompted without echo.")
    add.add_argument("--first-name")
    add.add_argument("--last-name")
    add.add_argument("--company", default="")
    add.add_argument("--api-key", action="store_true", help="Also issue an API key.")
    add.set_defaults(run=accounts.add_user)

    passwd = actions.add_parser("passwd", help="Set an account's password and sign it out everywhere.")
    passwd.add_argument("user", help="Username or email.")
    passwd.add_argument("--password", help="Omit to be prompted without echo.")
    passwd.set_defaults(run=accounts.set_password)

    out = actions.add_parser("sign-out", help="End every browser session of an account.")
    out.add_argument("user", help="Username or email.")
    out.set_defaults(run=accounts.sign_out)

    reset = actions.add_parser(
        "reset-2fa", help="Turn two-step sign-in off for someone who lost their authenticator."
    )
    reset.add_argument("user", help="Username or email.")
    reset.set_defaults(run=accounts.reset_two_factor)

    key = actions.add_parser("api-key", help="Issue a new API key, invalidating the old one.")
    key.add_argument("user", help="Username or email.")
    key.set_defaults(run=accounts.rotate_key)


def _add_workspaces(sub: Commands) -> None:
    actions = _group(sub, "workspaces", "Manage workspaces and who belongs to them.")
    actions.add_parser("list", help="Every workspace and its members.").set_defaults(
        run=accounts.list_workspaces
    )
    invite = actions.add_parser("invite", help="Add an account to a workspace.")
    invite.add_argument("workspace", help="Workspace slug, from `workspaces list`.")
    invite.add_argument("user", help="Username or email.")
    invite.add_argument("--role", choices=["owner", "editor", "viewer"], default="editor")
    invite.set_defaults(run=accounts.invite)


def _add_projects(sub: Commands) -> None:
    actions = _group(sub, "projects", "Inspect and remove projects.")
    actions.add_parser("list", help="Every project, with its progress.").set_defaults(
        run=manage.list_projects
    )
    show = actions.add_parser("show", help="One project in detail.")
    show.add_argument("project")
    show.set_defaults(run=manage.show_project)
    for action, text in (
        ("archive", "Make a project read-only and hide it from the dashboard."),
        ("unarchive", "Make an archived project writable again."),
    ):
        archive = actions.add_parser(action, help=text)
        archive.add_argument("project")
        archive.set_defaults(run=manage.archive_project)
    delete = actions.add_parser("delete", help="Delete a project and its media.")
    delete.add_argument("project")
    delete.add_argument("-y", "--yes", action="store_true", help="Do not ask for confirmation.")
    delete.set_defaults(run=manage.delete_project)


def _add_db(sub: Commands) -> None:
    actions = _group(sub, "db", "Storage: schema state and upgrades.")
    actions.add_parser("status", help="Backend, schema revision and paths.").set_defaults(
        run=manage.db_status
    )
    actions.add_parser("upgrade", help="Apply any pending migrations.").set_defaults(run=manage.db_upgrade)
    actions.add_parser("import", help="Import a pre-1.4 install into this one.").set_defaults(
        run=manage.db_import
    )


def _first_run() -> bool:
    """No configuration and no accounts: the wizard is the right landing place."""
    from visiofirm.config import get_settings

    if get_settings().config_file.is_file():
        return False
    try:
        from visiofirm.db.accounts import get_account_store
        from visiofirm.models.user import init_db

        init_db()
        return not get_account_store().users()
    except Exception:  # noqa: BLE001 - an unreadable database is not a first run
        return False


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    if args.version:
        from visiofirm import __version__

        print(f"VisioFirm v{__version__}")
        return 0

    try:
        if args.run is not None:
            return args.run(args)

        # No subcommand: serve, after offering setup on a fresh install.
        if console.interactive() and _first_run():
            console.heading("No configuration found — let's set VisioFirm up.")
            console.hint("Skip this with Ctrl-C; `visiofirm setup` runs it again later.")
            if setup_module.wizard(args) != 0:
                return 1
            if not console.confirm("\nStart the server now", default=True):
                return 0
        return serve_module.serve(args)
    except KeyboardInterrupt:
        print()
        return 130
    except Exception as exc:  # noqa: BLE001 - the CLI reports, it does not traceback
        from visiofirm.errors import VisioFirmError

        if isinstance(exc, VisioFirmError):
            console.error(exc.detail)
            for name, value in exc.context.items():
                console.detail(f"  {name}: {value}")
            return 1
        raise


if __name__ == "__main__":
    raise SystemExit(main())
