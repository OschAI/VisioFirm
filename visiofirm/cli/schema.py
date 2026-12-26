"""What a class carries, and the whole of project.json."""

from __future__ import annotations

import argparse

from pydantic import JsonValue, TypeAdapter
from typing_extensions import TypedDict

from visiofirm.cli import console
from visiofirm.cli.answers import print_json
from visiofirm.cli.arguments import Commands, UsedWrongly, common, read_as, read_json
from visiofirm.cli.server import handle
from visiofirm.core.keys import label


class Carried(TypedDict, total=False):
    """What --set replaces; what the file leaves out stays."""

    attributes: list[JsonValue] | dict[str, JsonValue] | None
    skeleton: JsonValue
    hotkey: str | None


CARRIED = TypeAdapter(Carried)


def schema(args: argparse.Namespace) -> int:
    """A class's attribute schema and skeleton; --set FILE replaces them from a JSON file."""
    if args.if_match and not args.set_file:
        raise UsedWrongly("--if-match goes with --set: without it nothing is changed")
    project = handle(args)
    found = project.class_schema(
        args.class_name,
        **(read_as(args.set_file, CARRIED) if args.set_file else {}),
        task=args.task,
        if_match=args.if_match,
    )
    if args.json:
        print_json(found)
        return 0
    if found.attributes:
        rows = [
            [
                attr.key,
                attr.type,
                ", ".join(attr.options or []),
                "yes" if attr.required else "",
                f"Alt+{attr.hotkey}" if attr.hotkey else "",
            ]
            for attr in found.attributes
        ]
        console.table(["Attribute", "Type", "Options", "Required", "Hotkey"], rows)
    else:
        console.info("No attributes on this class.")
    if found.skeleton:
        console.info(f"Skeleton {found.skeleton.name}: {len(found.skeleton.points)} points")
    if found.hotkey:
        console.info(f"Key in the editors: {label(found.hotkey)}")
    return 0


def document(args: argparse.Namespace) -> int:
    """The project's project.json: print it (or an older version), list versions, or apply a file."""
    project = handle(args)
    if args.versions:
        found = project.schema_versions()
        if args.json:
            print_json(found)
            return 0
        rows = []
        for item in found:
            version = f"{item.version} (current)" if item.current else str(item.version)
            counts = [item.tasks, item.fields, item.columns]
            rows.append([version, item.created_at or "", *counts, item.note or ""])
        console.table(["Version", "Created", "Tasks", "Fields", "Columns", "Note"], rows)
        return 0
    if args.apply is None:
        print_json(project.schema(args.at_version))
        return 0
    result = project.set_schema(
        read_json(args.apply),
        dry_run=args.dry_run,
        confirm=args.confirm,
        strategy=args.strategy,
        note=args.note,
        if_match=args.if_match,
    )
    if args.json:
        print_json(result)
        return 0
    for change in result.impact:
        console.warn(change.message)
    if result.applied:
        console.success(f"project.json is at version {result.schema_version}")
        return 0
    console.info("Nothing was changed: this was a dry run")
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("schema", help="A class's attributes and keypoint skeleton.")
    common(p)
    p.add_argument("class_name", help="The class.")
    p.add_argument("--task", help="Task key holding the class (default: the first task).")
    p.add_argument("--set", dest="set_file", metavar="FILE", help="Replace them: {attributes, skeleton}.")
    p.add_argument("--if-match", metavar="VERSION", help="--set: only if project.json is still at it.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=schema)

    p = sub.add_parser("document", help="project.json: print it, list its versions, or apply a file.")
    common(p)
    p.add_argument("--version", type=int, dest="at_version", help="Print this version.")
    p.add_argument("--versions", action="store_true", help="List the versions.")
    p.add_argument("--apply", metavar="FILE", help="Replace it with this file.")
    p.add_argument("--dry-run", action="store_true", help="--apply: only say what would change.")
    p.add_argument("--confirm", action="store_true", help="--apply: go ahead when answers would be lost.")
    p.add_argument("--strategy", choices=["archive", "map"], default="archive")
    p.add_argument("--note", help="--apply: what this version is for.")
    p.add_argument("--if-match", metavar="VERSION", help="--apply: only if this is its version still.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=document)
