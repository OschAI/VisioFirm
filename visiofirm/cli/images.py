"""Many images at once, and images like another."""

from __future__ import annotations

import argparse
import json
from typing import get_args

from pydantic import JsonValue

from visiofirm.cli import console
from visiofirm.cli.answers import print_json, report_job
from visiofirm.cli.arguments import Commands, UsedWrongly, assignments, common, read_json, waits
from visiofirm.cli.server import handle
from visiofirm.schemas.bulk import BulkAction, BulkRequest

# What --set may name: the action and its images have arguments of their own.
BULK_OPTIONS = BulkRequest.model_fields.keys() - {"action", "images", "filter"}


def bulk(args: argparse.Namespace) -> int:
    """One action on many images, as a background job."""
    if [args.images is not None, args.filter_file is not None, args.all].count(True) != 1:
        raise UsedWrongly("Say which images with one of --images, --filter FILE or --all")
    if args.action == "delete" and not args.yes:
        raise UsedWrongly("bulk delete removes the images and everything on them: add --yes to go ahead")
    if args.action == "discard_predictions" and args.all and not args.yes:
        raise UsedWrongly(
            "bulk discard_predictions --all deletes every suggestion of the project: add --yes to go ahead"
        )
    params: dict[str, JsonValue] = assignments(args.params)
    unknown = sorted(params.keys() - BULK_OPTIONS)
    if unknown:
        raise UsedWrongly(
            f"--set takes the action's options, not {', '.join(unknown)}", options=sorted(BULK_OPTIONS)
        )
    spec = read_json(args.filter_file) if args.filter_file else None
    job = handle(args).bulk(args.action, images=args.images, filter=spec, **params)
    return report_job(job, args, f"Bulk {args.action}", lambda counts: json.dumps(counts))


def similar(args: argparse.Namespace) -> int:
    """Images that look like one, or like a description; --build indexes the project first."""
    project = handle(args)
    if args.build:
        return report_job(
            project.build_similarity_index(),
            args,
            "The similarity index",
            lambda n: f"Indexed {n.get('embedded', 0)} image(s); {n.get('unreadable', 0)} unreadable",
        )
    if (args.image is None) == (args.text is None):
        raise UsedWrongly("Give an image, or --text for a description")
    found = project.similar(image=args.image, text=args.text, k=args.limit)
    if args.json:
        print_json(found)
        return 0
    console.table(["Image", "Score"], [[item.image, f"{item.score:.3f}"] for item in found])
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("bulk", help="One action on many images: assign, status, split, tag, flag...")
    common(p)
    p.add_argument("action", choices=get_args(BulkAction))
    p.add_argument("--images", nargs="+", metavar="FILE", help="These images.")
    p.add_argument("--filter", dest="filter_file", metavar="FILE", help="Images matching a JSON filter.")
    p.add_argument("--all", action="store_true", help="Every image of the project.")
    p.add_argument(
        "--set",
        dest="params",
        action="append",
        default=[],
        metavar="KEY=value",
        help='The action\'s options, e.g. stage=done, split=val or to=["ada"]; repeatable.',
    )
    p.add_argument("--yes", action="store_true", help="delete, and discard_predictions with --all: go ahead.")
    waits(p)
    p.set_defaults(run=bulk)

    p = sub.add_parser("similar", help="Images like one, or like a description.")
    common(p)
    p.add_argument("image", nargs="?")
    p.add_argument("--text", help="Describe what to look for.")
    p.add_argument("--build", action="store_true", help="Index the project's images first.")
    p.add_argument("--limit", type=int, default=10)
    waits(p)
    p.set_defaults(run=similar)
