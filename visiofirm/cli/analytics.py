"""What was done, by whom, and how even the classes are."""

from __future__ import annotations

import argparse

from visiofirm.cli import console
from visiofirm.cli.answers import print_json
from visiofirm.cli.arguments import Commands, common
from visiofirm.cli.server import handle
from visiofirm.core.days import TZ_HELP


def balance(args: argparse.Namespace) -> int:
    """The class balance table and what to do about it."""
    found = handle(args).class_balance(task=args.task)
    if args.json:
        print_json(found)
        return 0
    video = found.unit == "frame"
    rows = [
        [
            row.label,
            row.instances,
            row.images,
            f"{row.share:.0%}",
            f"{row.sizes.small}/{row.sizes.medium}/{row.sizes.large}" if row.sizes else "-/-/-",
            *([row.tracks] if video else []),
            "short" if row.under_represented else "",
        ]
        for row in found.classes
    ]
    unit = "Frames" if video else "Images"
    console.table(["Class", "Annotations", unit, "Share", "S/M/L", *(["Tracks"] if video else []), ""], rows)
    ratio = found.imbalance_ratio
    console.info(
        f"\n{found.labelled_images}/{found.total_images} {unit.lower()} labelled, "
        f"{found.objects_per_image} per labelled {found.unit}" + (f", imbalance {ratio}:1" if ratio else "")
    )
    for line in found.suggestions:
        console.info(f"- {line}")
    return 0


def analytics(args: argparse.Namespace) -> int:
    """Per-person and per-day project analytics, or its CSV."""
    found = handle(args).analytics(
        from_date=args.from_date,
        to_date=args.to_date,
        days=args.days,
        tz=args.tz,
        format="csv" if args.csv else "json",
    )
    if isinstance(found, str):
        print(found, end="" if found.endswith("\n") else "\n")
        return 0
    if args.json:
        print_json(found)
        return 0
    console.heading(f"{found.project}: {found.from_date} to {found.to_date} ({found.tz})")
    totals = found.totals
    console.info(
        f"{totals.images} images, {totals.annotated_images} worked on, {totals.reviewed_images} reviewed, "
        f"{totals.objects} objects, {totals.time_seconds:.0f} s active"
        + (f" ({totals.accept_rate:.0%} suggestion accept)" if totals.accept_rate is not None else "")
    )
    console.table(
        ["Person", "Images", "Objects", "Time", "s/image", "Accept", "Agreement", "Accuracy"],
        [
            [
                person.username,
                person.images,
                person.objects,
                f"{person.time_seconds:.0f}s",
                "-" if person.time_per_image is None else f"{person.time_per_image:.1f}",
                "-" if person.accept_rate is None else f"{person.accept_rate:.0%}",
                "-" if person.agreement is None else f"{person.agreement:.2f}",
                "-" if person.accuracy is None else f"{person.accuracy:.2f}",
            ]
            for person in found.people
        ],
    )
    active_days = [
        day
        for day in found.by_day
        if day.images or day.time_seconds or day.predictions_accepted or day.predictions_rejected
    ]
    console.table(
        ["Day", "Images", "Objects", "Time", "Reviewed", "Accepted", "Rejected"],
        [
            [
                day.day,
                day.images,
                day.objects,
                f"{day.time_seconds:.0f}s",
                day.reviewed,
                day.predictions_accepted,
                day.predictions_rejected,
            ]
            for day in (active_days or found.by_day[:7])
        ],
    )
    return 0


def log_time(args: argparse.Namespace) -> int:
    """Add active seconds to an image's time, for work done in another tool."""
    done = handle(args).log_time(args.image, args.seconds)
    if args.json:
        print_json(done)
        return 0
    console.success(f"{done.recorded:g} s recorded on {done.image}; {done.total:g} s in all")
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("balance", help="Class balance: per-class counts, sizes, imbalance, suggestions.")
    common(p)
    p.add_argument("--task", help="This task's classes (default: the first task's).")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=balance)

    p = sub.add_parser("analytics", help="Per-person and per-day project analytics (or --csv).")
    common(p)
    p.add_argument("--from", dest="from_date", help="First day, YYYY-MM-DD.")
    p.add_argument("--to", dest="to_date", help="Last day, YYYY-MM-DD, inclusive.")
    p.add_argument("--days", type=int, default=30, help="Period ending today, when --from/--to are omitted.")
    p.add_argument("--tz", help=TZ_HELP)
    p.add_argument("--csv", action="store_true", help="Print the CSV tables instead of the summary.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=analytics)

    p = sub.add_parser("log-time", help="Record active time spent on an image elsewhere.")
    common(p)
    p.add_argument("image")
    p.add_argument("seconds", type=float)
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=log_time)
