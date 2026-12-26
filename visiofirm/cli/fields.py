"""Item fields, and the columns made of them."""

from __future__ import annotations

import argparse
import json

from pydantic import BaseModel

from visiofirm.cli import console
from visiofirm.cli.answers import print_json, report
from visiofirm.cli.arguments import Commands, common, key_of, read_json
from visiofirm.cli.server import handle


def fields(args: argparse.Namespace) -> int:
    """A project's item fields: list, add or replace from a JSON file, or remove one."""
    project = handle(args)
    changed: BaseModel | None = None
    if args.add_file:
        changed = project.fields.add(
            read_json(args.add_file), position=args.position, confirm=args.confirm, strategy=args.strategy
        )
    elif args.remove is not None:
        changed = project.fields.remove(key_of(args.remove), confirm=args.confirm, strategy=args.strategy)
    if args.json and changed is not None:
        print_json(changed, exclude_none=True)
        return 0
    listed = project.fields.list()
    if args.json:
        print_json(listed, exclude_none=True)
        return 0
    console.table(
        ["Key", "Type", "Required", "Group", "Options", "Default"],
        [
            [
                item.key,
                item.type,
                "yes" if item.required else "",
                item.group or "",
                ", ".join(item.options or []),
                json.dumps(item.default) if item.default is not None else "",
            ]
            for item in listed
        ],
    )
    return 0


def columns(args: argparse.Namespace) -> int:
    """A project's custom grid columns: list, add from a JSON file, or remove one."""
    project = handle(args)
    if args.add_file:
        data = read_json(args.add_file)
        created = project.columns.add(data)
        if args.json:
            print_json(created)
            return 0
        console.success(f"Added column {created.key} ({created.name}); values are being computed")
        return 0
    if args.remove is not None:
        project.columns.remove(key_of(args.remove))
        return report(args, None, f"Removed column {args.remove}")
    listed = project.columns.list()
    if args.json:
        print_json(listed)
        return 0
    console.table(
        ["Key", "Name", "Source", "Format", "Editor", "Grid"],
        [
            [
                item.key,
                item.name,
                item.source.type,
                item.format,
                "yes" if item.show_in_editor else "",
                "yes" if item.show_in_grid else "",
            ]
            for item in listed
        ],
    )
    console.info(f"{len(listed)} of 10 custom columns")
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("fields", help="A project's item fields: list, add or replace, remove.")
    common(p)
    p.add_argument("--add", dest="add_file", metavar="FILE", help="Add or replace one field from JSON.")
    p.add_argument("--remove", metavar="KEY", help="Remove an item field.")
    p.add_argument("--position", type=int, help="--add: its place, from 0 (default: last).")
    p.add_argument("--confirm", action="store_true", help="Replace or remove a field that has data.")
    p.add_argument("--strategy", choices=["archive", "map"], default="archive")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=fields)

    p = sub.add_parser("columns", help="A project's custom grid columns: list, add, or remove.")
    common(p)
    p.add_argument("--add", dest="add_file", metavar="FILE", help="Add a custom column from JSON.")
    p.add_argument("--remove", metavar="KEY", help="Remove a custom column.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=columns)
