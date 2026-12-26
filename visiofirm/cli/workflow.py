"""Who works on which images."""

from __future__ import annotations

import argparse

from visiofirm.cli import console
from visiofirm.cli.arguments import Commands, common
from visiofirm.cli.server import handle
from visiofirm.domain import QueueKind


def _kind(args: argparse.Namespace) -> QueueKind:
    return "review" if args.review else "annotate"


def assign(args: argparse.Namespace) -> int:
    """Hand images to people, or with no --to back to the pool."""
    kind = _kind(args)
    done = handle(args).assign(args.images, args.to, kind=kind, split=args.split)
    if args.to:
        console.success(f"{done.images} image(s) assigned to {kind}: {done.tasks} task(s)")
    else:
        console.success(f"{done.images} image(s) back in the pool")
    return 0


def queue(args: argparse.Namespace) -> int:
    """Where your queue stands, and with --next the image to open next, claimed for you."""
    project = handle(args)
    kind = _kind(args)
    if args.next:
        found = project.next_task(
            kind, order=args.order, threshold=args.threshold, task=args.task, run_id=args.run_id
        )
        if found.image is None:
            console.info(
                "Nothing in your queue" + (": task limit reached" if found.queue.limit_reached else "")
            )
            return 0
        console.success(f"{found.image.image} ({found.image.stage.replace('_', ' ')}), claimed for you")
        return 0
    state = project.queue(kind)
    limit = f" of {state.task_limit}" if state.task_limit else ""
    console.info(
        f"{state.remaining} image(s) to {kind}, {state.assigned} assigned to you; "
        f"you submitted {state.submitted}{limit}"
    )
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser(
        "assign", help="Give images to people to annotate or review; no --to: back to the pool."
    )
    common(p)
    p.add_argument("images", nargs="+", help="Filenames.")
    p.add_argument("--to", action="append", default=[], metavar="USERNAME", help="Repeat for several people.")
    p.add_argument("--split", action="store_true", help="Share the images out instead of giving each all.")
    p.add_argument("--review", action="store_true", help="To review rather than to annotate.")
    p.set_defaults(run=assign)

    p = sub.add_parser("queue", help="Your queue in the project; --next claims the image to open next.")
    common(p)
    p.add_argument("--review", action="store_true", help="The review queue.")
    p.add_argument("--next", action="store_true", help="Claim and print your next image.")
    p.add_argument(
        "--order",
        choices=["default", "least_confident", "margin", "no_predictions_above"],
        default="default",
        help="--next: pick the next image by uncertainty.",
    )
    p.add_argument("--threshold", type=float, default=0.5, help="no_predictions_above: confidence floor.")
    p.add_argument("--task", help="--next: rank only this task's suggestions.")
    p.add_argument("--run-id", help="--next: rank only this model run's suggestions.")
    p.set_defaults(run=queue)
