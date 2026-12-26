"""Templates to start a project from."""

from __future__ import annotations

import argparse

from visiofirm.cli import console
from visiofirm.cli.answers import print_json, report
from visiofirm.cli.arguments import Commands, common, read_json
from visiofirm.cli.server import handle, remote_of


def templates(args: argparse.Namespace) -> int:
    """List the built-in project.json templates and saved custom ones, save one or delete one."""
    remote = remote_of(args)
    if args.save:
        if args.from_file:
            saved = remote.create_template(
                args.save, description=args.description, document=read_json(args.from_file)
            )
        else:
            saved = handle(args).save_as_template(args.save, description=args.description)
        if args.json:
            print_json(saved)
            return 0
        console.success(f"Saved template {saved.key} ({saved.name})")
        return 0
    if args.delete:
        remote.delete_template(args.delete)
        return report(args, None, f"Deleted template {args.delete}")
    if args.show:
        found = remote.get_template(args.show)
        print_json(found)
        return 0
    listed = remote.list_templates()
    if args.json:
        print_json(listed, exclude_none=True)
        return 0
    console.table(
        ["Key", "Name", "Media", "Built-in", "Tasks", "Fields", "Columns"],
        [
            [
                item.key,
                item.name,
                item.media,
                "yes" if item.builtin else "",
                len(item.document.tasks),
                len(item.document.fields),
                len(item.document.columns),
            ]
            for item in listed
        ],
    )
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("templates", help="project.json templates: list, show, save, delete.")
    common(p)
    p.add_argument("--show", metavar="KEY", help="Show one template's full project.json.")
    p.add_argument("--save", metavar="NAME", help="Save the project's schema as a template.")
    p.add_argument("--from-file", metavar="FILE", help="--save: take it from this project.json instead.")
    p.add_argument("--description", default="", help="--save: what it is for.")
    p.add_argument("--delete", metavar="KEY", help="Delete a template you saved.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=templates)
