"""A project's tasks."""

from __future__ import annotations

import argparse

from pydantic import JsonValue

from visiofirm.cli import console
from visiofirm.cli.answers import print_json, report
from visiofirm.cli.arguments import Commands, UsedWrongly, assignments, common, key_of, words
from visiofirm.cli.server import handle


def tasks(args: argparse.Namespace) -> int:
    """The project's tasks: list what each asks of its annotators, add one, change one or remove one."""
    project = handle(args)
    made = None
    if args.add:
        if not args.type:
            raise UsedWrongly("tasks --add needs --type")
        made = project.tasks.add(
            args.add,
            args.type,
            name=args.name,
            classes=words(args.classes) or (),
            config=assignments(args.config) or None,
        )
    elif args.update is not None:
        key = key_of(args.update)
        changes: dict[str, JsonValue] = {
            "name": args.name,
            "position": args.position,
            "archived": args.archive,
            "config": assignments(args.config) or None,
        }
        changes = {key: value for key, value in changes.items() if value is not None}
        if not changes:
            raise UsedWrongly("Say what to change: --name, --config, --position, --archive or --restore")
        made = project.tasks.update(key, **changes)
    elif args.remove is not None:
        made = project.tasks.remove(key_of(args.remove), archive=bool(args.archive))
        if made is None:
            return report(args, None, f"Deleted task {args.remove}")
    if made is not None:
        if args.json:
            print_json(made)
            return 0
        console.success(f"Task {made.key} ({made.name}, {made.type}){', archived' if made.archived else ''}")
        return 0
    found = project.tasks.list(archived=args.archived)
    if args.json:
        print_json(found)
        return 0
    rows = [
        [task.key, task.name, task.type, ", ".join(task.classes) or "-", "archived" if task.archived else ""]
        for task in found
    ]
    console.table(["Key", "Task", "Type", "Classes", ""], rows)
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("tasks", help="The project's tasks: list, add, update, remove.")
    common(p)
    p.add_argument("--add", metavar="KEY", help="Add a task with this key, of a --type.")
    p.add_argument("--update", metavar="KEY", help="Change a task.")
    p.add_argument("--remove", metavar="KEY", help="Delete an empty task, or with --archive put it away.")
    p.add_argument("--type", help="--add: its annotation type: box, polygon, choice...")
    p.add_argument("--name", help="--add, --update: the name people see.")
    p.add_argument("--classes", help="--add: comma-separated classes.")
    p.add_argument(
        "--config", action="append", default=[], metavar="KEY=value", help="Its type's options; repeatable."
    )
    p.add_argument("--position", type=int, help="--update: its place among the tasks, from 0.")
    hidden = p.add_mutually_exclusive_group()
    hidden.add_argument(
        "--archive", action="store_true", default=None, help="--update, --remove: hide it and its work."
    )
    hidden.add_argument(
        "--restore", dest="archive", action="store_false", default=None, help="--update: bring it back."
    )
    p.add_argument("--archived", action="store_true", help="Include archived tasks.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=tasks)
