"""Unexpected errors, and the bundle to report them with."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import get_args

from visiofirm.cli import console
from visiofirm.cli.answers import print_json
from visiofirm.cli.arguments import Commands, UsedWrongly, common
from visiofirm.cli.server import signed_in
from visiofirm.cli.whole import written_whole
from visiofirm.domain import IncidentSource, IncidentStatus
from visiofirm.errors import VisioFirmError

STATUS_AFTER: dict[str, IncidentStatus] = {"resolve": "resolved", "ignore": "ignored", "reopen": "open"}


def incidents(args: argparse.Namespace) -> int:
    """List, show, resolve, ignore or reopen incidents; install administrators only."""
    console_admin = signed_in(args).admin
    if args.action == "list":
        found = console_admin.incidents(
            status=args.status, source=args.source, search=args.search, limit=args.limit
        )
        if args.json:
            print_json(found)
            return 0
        columns = ["id", "status", "source", "count", "people", "last_seen", "title", "culprit"]
        rows = [row.model_dump() for row in found]
        console.table(columns, [[row[column] for column in columns] for row in rows])
        return 0
    if not args.incident:
        raise UsedWrongly("Say which incident, by the id `visiofirm incidents list` shows")
    if args.action == "show":
        shown = console_admin.incident(args.incident)
    else:
        shown = console_admin.set_incident_status(args.incident, STATUS_AFTER[args.action])
    if args.json or args.action != "show":
        print_json(shown)
        return 0
    console.heading(f"{shown.title} · {shown.status} · {shown.source}")
    print(f"{shown.message}\n{shown.culprit} · {shown.count} events · last {shown.last_seen}")
    if shown.latest:
        print(f"\nLatest: request {shown.latest.request_id} at {shown.latest.ts}\n")
        print(shown.latest.traceback)
    return 0


def support_bundle(args: argparse.Namespace) -> int:
    """Write the redacted support zip: from this machine's install, or from --server's."""
    from visiofirm.observability import bundle

    target = Path(args.output or bundle.default_name())
    if target.is_dir():
        raise UsedWrongly(f"{target} is a folder: name the zip to write in it")
    if target.exists() and not args.force:
        raise VisioFirmError(f"{target} exists: --force replaces it")
    if args.server:
        console_admin = signed_in(args).admin
        with written_whole(target) as partial:
            console_admin.support_bundle(partial)
    else:
        from visiofirm.config import get_settings
        from visiofirm.db.schema import migrate

        migrate()
        with written_whole(target) as partial:
            bundle.write(partial, get_settings())
    console.success(f"Wrote {target}")
    console.hint(
        "Tokens, passwords, e-mails, folders and file names are removed; read it before you share it."
    )
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser(
        "incidents", help="Unexpected errors, grouped (install administrators): list, show, resolve..."
    )
    common(p, project=False)
    p.add_argument("action", choices=["list", "show", "resolve", "ignore", "reopen"])
    p.add_argument("incident", nargs="?", help="The incident's id, for show, resolve, ignore and reopen.")
    p.add_argument("--status", choices=get_args(IncidentStatus), help="list: only these.")
    p.add_argument("--source", choices=get_args(IncidentSource), help="list: only from here.")
    p.add_argument("--search", help="list: match the type, message, place or a request id.")
    p.add_argument("--limit", type=int, default=50, help="list: at most this many.")
    p.add_argument("--json", action="store_true", help="Print the JSON the API returned.")
    p.set_defaults(run=incidents)

    p = sub.add_parser(
        "support-bundle",
        help="Write a redacted zip of versions, settings, incidents and logs for a bug report.",
    )
    p.add_argument("-o", "--output", help="The zip to write (default: visiofirm-support-<time>.zip here).")
    p.add_argument(
        "--server", help="Fetch it from this server (an administrator's sign-in) instead of this install."
    )
    p.add_argument("--force", action="store_true", help="Replace the zip if it exists.")
    p.set_defaults(run=support_bundle)
