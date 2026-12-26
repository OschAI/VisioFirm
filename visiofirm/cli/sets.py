"""Several annotators on one image, and where they agree."""

from __future__ import annotations

import argparse

from visiofirm.cli import console
from visiofirm.cli.answers import print_json
from visiofirm.cli.arguments import Commands, common
from visiofirm.cli.server import handle


def sets(args: argparse.Namespace) -> int:
    """Who annotated an image on their own, and how far each pass is."""
    found = handle(args).annotation_sets(args.image)
    if args.json:
        print_json(found)
        return 0
    console.table(
        ["Id", "Annotator", "State", "Objects", "Updated"],
        [
            [item.id, item.owner, item.status, "hidden" if item.hidden else item.objects, item.updated_at]
            for item in found.sets
        ],
    )
    if found.blind:
        console.hint("Blind annotation is on: submit your own pass to see the others'.")
    return 0


def compare(args: argparse.Namespace) -> int:
    """Where the annotators of an image agree, object by object."""
    found = handle(args).compare(args.image, ai=args.ai or args.run_id is not None, run_id=args.run_id)
    if args.json:
        print_json(found)
        return 0
    names = {person.key: person.name for person in found.participants}
    console.table(
        ["Object", "State", "IoU", "Who has it"],
        [
            [
                item.label,
                item.state,
                f"{item.iou:.2f}",
                ", ".join(names.get(key, key) for key in item.members),
            ]
            for item in found.objects
        ],
    )
    for pair in found.pairwise:
        console.info(f"{names.get(pair.a, pair.a)} and {names.get(pair.b, pair.b)}: F1 {pair.f1:.2f}")
    if found.agreement is not None:
        console.info(f"Agreement: {found.agreement:.2f}")
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("sets", help="Who annotated an image on their own.")
    common(p)
    p.add_argument("image")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=sets)

    p = sub.add_parser("compare", help="Where an image's annotators agree.")
    common(p)
    p.add_argument("image")
    p.add_argument("--ai", action="store_true", help="Compare the suggestions too.")
    p.add_argument("--run-id", help="Compare this run's suggestions.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=compare)
