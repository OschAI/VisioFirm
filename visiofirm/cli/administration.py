"""The admin console's reads, for install administrators."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from typing import get_args

from pydantic import BaseModel, JsonValue

from visiofirm.cli import console
from visiofirm.cli.answers import print_json
from visiofirm.cli.arguments import Commands, UsedWrongly, common
from visiofirm.cli.server import signed_in
from visiofirm.core.actor import Via
from visiofirm.core.days import TZ_HELP
from visiofirm.domain import SignupMode


def _size(n: JsonValue) -> str:
    value = float(n) if isinstance(n, int | float) else 0.0
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return ""


def admin(args: argparse.Namespace) -> int:
    """The admin console's reads, for install administrators; anyone else exits 1 with the reason."""
    console_admin = signed_in(args).admin
    answer: BaseModel | Sequence[BaseModel]
    if args.what == "signup":
        if args.mode is None:
            raise UsedWrongly("Say the sign-up mode: open, invite or closed")
        answer = console_admin.set_signup(args.mode, require_two_factor=args.require_two_factor)
    elif args.what == "overview":
        answer = console_admin.overview(days=args.days, tz=args.tz)
    elif args.what == "users":
        answer = console_admin.users(search=args.search)
    elif args.what == "orgs":
        answer = console_admin.orgs()
    elif args.what == "projects":
        answer = console_admin.projects()
    elif args.what == "storage":
        answer = console_admin.storage()
    else:
        answer = console_admin.audit(
            days=args.days, channel=args.channel, limit=args.limit, search=args.search
        )
    if args.json or isinstance(answer, BaseModel):
        print_json(answer)
        return 0
    columns = {
        "users": ["username", "email", "admin", "disabled", "two_factor", "organisations", "last_seen_at"],
        "orgs": ["slug", "name", "members", "projects", "bytes"],
        "projects": ["name", "org", "setup_type", "images", "bytes", "archived"],
        "audit": ["ts", "username", "channel", "action", "target"],
    }[args.what]
    rows = [row.model_dump() for row in answer]
    console.table(
        columns,
        [[_size(row[c]) if c == "bytes" else row[c] for c in columns] for row in rows],
    )
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("admin", help="The admin console (install administrators): overview, users, audit...")
    common(p, project=False)
    p.add_argument("what", choices=["overview", "users", "orgs", "projects", "storage", "audit", "signup"])
    p.add_argument("mode", nargs="?", choices=get_args(SignupMode), help="signup: the new policy.")
    p.add_argument(
        "--require-two-factor",
        action=argparse.BooleanOptionalAction,
        help="signup: require two-step sign-in, or stop; left out, that stays as it is.",
    )
    p.add_argument("--days", type=int, default=30, help="overview, audit: how many days back.")
    p.add_argument("--tz", help="overview: " + TZ_HELP)
    p.add_argument("--channel", choices=get_args(Via), help="audit only.")
    p.add_argument("--search", metavar="TEXT", help="users, audit: only what matches.")
    p.add_argument("--limit", type=int, default=50, help="audit: at most this many entries.")
    p.add_argument("--json", action="store_true", help="Print the JSON the API returned.")
    p.set_defaults(run=admin)
