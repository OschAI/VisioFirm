"""What a model proposes: made, accepted, discarded."""

from __future__ import annotations

import argparse

from visiofirm.cli import console
from visiofirm.cli.answers import print_json, report_job
from visiofirm.cli.arguments import Commands, UsedWrongly, assignments, common, waits, words
from visiofirm.cli.server import handle
from visiofirm.schemas.base import BOX_THRESHOLD


def preannotate(args: argparse.Namespace) -> int:
    """Run the detector over the images still to annotate (or --images), as suggestions."""
    job = handle(args).preannotate(
        mode=args.mode,
        model=args.model,
        device=args.device,
        box_threshold=args.threshold,
        segmenter=args.segmenter,
        images=args.images,
        classes=words(args.classes),
        prompt_map={cls: str(phrase) for cls, phrase in assignments(args.prompt).items()} or None,
        task=args.task,
    )
    return report_job(
        job,
        args,
        "Pre-annotation",
        lambda counts: (
            f"{counts.get('processed', 0)} image(s) processed; "
            f"{counts.get('predictions', 0)} suggestion(s) to review"
        ),
    )


def accept(args: argparse.Namespace) -> int:
    """Turn suggestions into annotations; --dry-run only counts them."""
    done = handle(args).accept_predictions(
        min_confidence=args.min_confidence,
        video_id=args.video,
        images=args.images,
        classes=words(args.classes),
        origin=args.origin,
        run_id=args.run_id,
        task=args.task,
        dry_run=args.dry_run,
    )
    if args.json:
        print_json(done)
    elif args.dry_run:
        console.info(f"{done.would_accept} suggestion(s) would be accepted")
    else:
        console.success(f"Accepted {done.accepted} suggestion(s)")
    return 0


def discard(args: argparse.Namespace) -> int:
    """Delete suggestions; --dry-run only counts them."""
    narrowed = (args.images, args.classes, args.origin, args.run_id, args.max_confidence, args.task)
    if not (args.dry_run or args.yes) and all(item is None for item in narrowed):
        raise UsedWrongly(
            "discard without a filter deletes every suggestion of the project: add --yes to go ahead"
        )
    done = handle(args).discard_predictions(
        images=args.images,
        classes=words(args.classes),
        origin=args.origin,
        run_id=args.run_id,
        max_confidence=args.max_confidence,
        task=args.task,
        dry_run=args.dry_run,
    )
    if args.json:
        print_json(done)
    elif args.dry_run:
        console.info(f"{done.would_delete} suggestion(s) would be deleted")
    else:
        console.success(f"Deleted {done.deleted} suggestion(s)")
    return 0


def _which(parser: argparse.ArgumentParser) -> None:
    """Which predictions: shared by accept and discard."""
    parser.add_argument("--images", nargs="+", metavar="FILE", help="Only on these images.")
    parser.add_argument("--classes", help="Only these classes, comma-separated.")
    parser.add_argument("--origin", help="Only from here, e.g. grounding-dino.")
    parser.add_argument("--run-id", help="Only from this model run.")
    parser.add_argument("--task", help="Only this task's.")
    parser.add_argument("--dry-run", action="store_true", help="Only say how many.")
    parser.add_argument("--json", action="store_true")


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("preannotate", help="Predict on the images still to annotate, for review.")
    common(p)
    p.add_argument("--mode", choices=["zero-shot", "custom-model", "clip"], default="zero-shot")
    p.add_argument("--model", default="tiny", help="tiny, base, or your own model's file.")
    p.add_argument(
        "--threshold", type=float, default=BOX_THRESHOLD, help=f"Confidence floor (default {BOX_THRESHOLD})."
    )
    p.add_argument("--segmenter", default="auto", help="What turns boxes into masks.")
    p.add_argument("--device", choices=["auto", "cuda", "mps", "cpu"], default="auto")
    p.add_argument("--images", nargs="+", metavar="FILE", help="These images instead.")
    p.add_argument("--classes", help="Only these classes, comma-separated.")
    p.add_argument(
        "--prompt",
        action="append",
        default=[],
        metavar="CLASS=PHRASE",
        help="What to look for as that class.",
    )
    p.add_argument("--task", help="Predict for this task.")
    waits(p)
    p.set_defaults(run=preannotate)

    p = sub.add_parser("accept", help="Turn suggestions into annotations.")
    common(p)
    p.add_argument("--min-confidence", type=float, default=0.5, help="Only at or above this (default 0.5).")
    p.add_argument("--video", type=int, metavar="ID", help="Only on this video.")
    _which(p)
    p.set_defaults(run=accept)

    p = sub.add_parser("discard", help="Delete suggestions.")
    common(p)
    p.add_argument("--max-confidence", type=float, help="Only below this (default: all).")
    _which(p)
    p.add_argument("--yes", action="store_true", help="Go ahead without any of the filters.")
    p.set_defaults(run=discard)
