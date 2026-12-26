"""Your preferences and keyboard shortcuts."""

from __future__ import annotations

import argparse
import json

from visiofirm.cli import console
from visiofirm.cli.arguments import Commands, UsedWrongly, assignments, common
from visiofirm.cli.server import signed_in
from visiofirm.core.keys import label
from visiofirm.sdk import Client


def _shortcuts(remote: Client, assignments: list[str]) -> int:
    """The editors' actions with your keys; ``tool.rect=x,shift+x`` sets some, ``tool.rect=`` resets one."""
    changes: dict[str, list[str] | None] = {}
    for text in assignments:
        action, sep, keys = text.partition("=")
        if not sep:
            raise UsedWrongly("Write each shortcut as ACTION=key,key", got=text)
        changes[action.strip()] = [key for key in keys.split(",") if key.strip()] or None
    found = remote.me.shortcuts.set(changes) if changes else remote.me.shortcuts.get()
    console.table(
        ["Action", "What it does", "Keys", ""],
        [
            [
                action.id,
                action.label,
                ", ".join(map(label, action.keys)) or "-",
                "yours" if action.id in found.custom else "",
            ]
            for action in found.actions
            if not action.gesture
        ],
    )
    for warning in found.warnings:
        console.warn(warning.message)
    return 0


def prefs(args: argparse.Namespace) -> int:
    remote = signed_in(args)
    if args.action == "shortcuts":
        return _shortcuts(remote, args.assignments)
    if args.action == "set":
        found = remote.set_preferences(**assignments(args.assignments))
    elif args.action == "reset":
        found = remote.reset_preferences()
    else:
        found = remote.preferences()
    rows = found.model_dump(mode="json").items()
    console.table(["Preference", "Value"], [[key, json.dumps(value)] for key, value in rows])
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("prefs", help="Your preferences: show, set KEY=value..., reset, or shortcuts.")
    common(p, project=False)
    p.add_argument("action", nargs="?", choices=["show", "set", "reset", "shortcuts"], default="show")
    p.add_argument(
        "assignments",
        nargs="*",
        metavar="KEY=value",
        help="e.g. prediction_opacity=0.5; with shortcuts, ACTION=keys: tool.rect=x,shift+x (empty: default)",
    )
    p.set_defaults(run=prefs)
