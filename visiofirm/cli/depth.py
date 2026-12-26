"""Depth maps of 3D projects."""

from __future__ import annotations

import argparse

from visiofirm.cli import console
from visiofirm.cli.answers import print_json, report_job
from visiofirm.cli.arguments import Commands, UsedWrongly, common, waits
from visiofirm.cli.server import handle


def depth(args: argparse.Namespace) -> int:
    """An image's depth map in metres, every image's with --all, or the models with --models."""
    project = handle(args)
    if args.models:
        models = project.depth_models()
        if args.json:
            print_json(models)
            return 0
        console.table(
            ["Model", "Backend", "Parameters (M)", "Note"],
            [
                [m.name + (" (default)" if m.default else ""), m.backend, m.parameters_m, m.note]
                for m in models
            ],
        )
        return 0
    if args.all:
        job = project.estimate_depths(model=args.model, refresh=args.refresh, device=args.device)
        return report_job(
            job,
            args,
            "Depth",
            lambda counts: (
                f"Depth of {counts.get('estimated', 0)} image(s); {counts.get('failed', 0)} could not be read"
            ),
        )
    if not args.image:
        raise UsedWrongly("Give an image, --all or --models")
    found = project.depth(args.image, model=args.model, refresh=args.refresh, device=args.device)
    if args.json:
        print_json(found)
        return 0
    console.success(
        f"{found.image}: {found.min_depth:.2f} to {found.max_depth:.2f} m, "
        f"{found.width}x{found.height}, {found.model}"
    )
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("depth", help="3D projects: an image's depth map, or every image's.")
    common(p)
    p.add_argument("image", nargs="?")
    p.add_argument("--all", action="store_true", help="Estimate every image, in the background.")
    p.add_argument("--models", action="store_true", help="List the depth models.")
    p.add_argument("--model", help="Which of --models (default: the project's).")
    p.add_argument("--refresh", action="store_true", help="Estimate again what is already known.")
    p.add_argument("--device", choices=["auto", "cuda", "mps", "cpu"], default="auto")
    waits(p)
    p.set_defaults(run=depth)
