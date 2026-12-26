"""Model runs, how good they are, and what they are unsure of."""

from __future__ import annotations

import argparse
import shlex
from typing import get_args

from visiofirm.cli import console
from visiofirm.cli.answers import print_json
from visiofirm.cli.arguments import Commands, UsedWrongly, common
from visiofirm.cli.server import handle
from visiofirm.schemas.runs import EvaluationOut, EvaluationRequest, UncertaintyOrder


def model_runs(args: argparse.Namespace) -> int:
    """A project's model runs: every pre-annotation, detection, tracker, agent and import write."""
    listed = handle(args).runs(task=args.task, kind=args.kind, limit=args.limit)
    if args.json:
        print_json(listed)
        return 0
    console.table(
        ["Id", "Kind", "Model", "Task", "Images", "Predictions", "Created", "By"],
        [
            [
                item.id,
                item.kind,
                item.model,
                item.task or "",
                item.image_count,
                item.prediction_count,
                item.created_at.strftime("%Y-%m-%d %H:%M"),
                item.created_by_name or "",
            ]
            for item in listed
        ],
    )
    return 0


def _fmt_metric(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def _warn_of_age(found: EvaluationOut) -> None:
    """Scores that an earlier version measured differently are not to be held against new ones."""
    if not found.outdated:
        return
    console.warn(
        f"Evaluation {found.id} was measured in an earlier way: do not compare its figures with a new one's"
    )
    if found.repeatable:
        asked = EvaluationRequest.model_validate(found.parameters)
        options = [
            *(["--baseline", found.baseline_run_id] if found.baseline_run_id else []),
            *(["--task", found.task] if found.task else []),
            *["--iou", str(asked.iou_threshold), "--confidence", str(asked.confidence_threshold)],
            *["--project", found.project],
        ]
        again = shlex.join(["visiofirm", "evaluate", found.run_id, *options])
        console.detail(f"  To measure it again: {again}")


def _tell_unseen(found: EvaluationOut) -> None:
    """The images, or videos, that a run says nothing about: it may not have gone over them."""
    for run, result in (("this run", found.result), ("the baseline run", found.baseline)):
        for task in result.tasks if result is not None else ():
            if task.without_predictions:
                items = "videos" if task.type in ("event", "segment") else "images"
                console.info(
                    f"Task {task.task}: measured {items} without a suggestion from {run}: "
                    f"{task.without_predictions}. If it did not go over them, their objects still count as missed: "
                    f"compare on {items} it saw."
                )


def evaluate(args: argparse.Namespace) -> int:
    """Evaluate a run against the Final set, or show a stored evaluation with --evaluation."""
    project = handle(args)
    if args.evaluation is not None:
        found = project.evaluation(args.evaluation)
    else:
        if not args.run_id:
            raise UsedWrongly("Name a run id (visiofirm runs lists them), or --evaluation ID")
        found = project.evaluate_run(
            args.run_id,
            task=args.task,
            baseline_run_id=args.baseline,
            iou_threshold=args.iou,
            confidence_threshold=args.confidence,
        )
    _warn_of_age(found)
    if args.json:
        print_json(found)
        return 0
    against = f" vs {found.baseline_run_id}" if found.baseline_run_id else ""
    console.success(f"Evaluation {found.id}: run {found.run_id}{against}")
    for task_result in found.result.tasks:
        console.info(
            f"Task {task_result.task} ({task_result.type}): P {_fmt_metric(task_result.precision)} "
            f"R {_fmt_metric(task_result.recall)} F1 {_fmt_metric(task_result.f1)} "
            f"mAP@.5 {_fmt_metric(task_result.map50)} mAP@.5:.95 {_fmt_metric(task_result.map50_95)}"
        )
        if task_result.ocr is not None:
            console.info(
                f"OCR detection F1 {_fmt_metric(task_result.ocr.detection_f1)} "
                f"CER {_fmt_metric(task_result.ocr.cer)} WER {_fmt_metric(task_result.ocr.wer)}"
            )
        console.table(
            ["Class", "GT", "Pred", "TP", "FP", "FN", "P", "R", "F1", "AP"],
            [
                [
                    item.label,
                    item.ground_truth,
                    item.predictions,
                    item.tp,
                    item.fp,
                    item.fn,
                    _fmt_metric(item.precision),
                    _fmt_metric(item.recall),
                    _fmt_metric(item.f1),
                    _fmt_metric(item.ap),
                ]
                for item in task_result.classes
            ],
        )
    _tell_unseen(found)
    return 0


def evaluations(args: argparse.Namespace) -> int:
    """The stored evaluations; `visiofirm evaluate --evaluation ID` shows one."""
    found = handle(args).evaluations(run_id=args.run_id, limit=args.limit)
    old = [str(item.id) for item in found if item.outdated]
    if old:
        console.warn(f"Measured in an earlier way, not to be compared with the others: {', '.join(old)}")
    if args.json:
        print_json(found)
        return 0
    console.table(
        ["Id", "Run", "Baseline", "Task", "Created", "By"],
        [
            [
                item.id,
                item.run_id,
                item.baseline_run_id or "",
                item.task or "",
                item.created_at.strftime("%Y-%m-%d %H:%M"),
                item.created_by_name or "",
            ]
            for item in found
        ],
    )
    return 0


def uncertainty(args: argparse.Namespace) -> int:
    """The images whose suggestions are least certain, first."""
    found = handle(args).uncertainty(
        order=args.order,
        threshold=args.threshold,
        run_id=args.run_id,
        task=args.task,
        limit=args.limit,
        offset=args.offset,
    )
    if args.json:
        print_json(found)
        return 0
    console.table(
        ["Image", "Predictions", "Best confidence", "Margin"],
        [
            [
                item.filename,
                item.predictions,
                "" if item.max_confidence is None else f"{item.max_confidence:.2f}",
                "" if item.margin is None else f"{item.margin:.2f}",
            ]
            for item in found.items
        ],
    )
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("runs", help="A project's model runs, newest first.")
    common(p)
    p.add_argument("--task", help="Only this task's runs.")
    p.add_argument("--kind", help="Only this kind of run.")
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=model_runs)

    p = sub.add_parser("evaluate", help="Evaluate a model run against the Final set.")
    common(p)
    p.add_argument("run_id", nargs="?", help="Model run id, as `visiofirm runs` lists it.")
    p.add_argument("--baseline", help="A second run to evaluate side by side.")
    p.add_argument("--task", help="Evaluate only this task.")
    p.add_argument("--iou", type=float, default=0.5, help="IoU threshold (default 0.5).")
    p.add_argument("--confidence", type=float, default=0.0, help="Confidence floor (default 0).")
    p.add_argument("--evaluation", type=int, help="Show a stored evaluation by id instead.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=evaluate)

    p = sub.add_parser("evaluations", help="The stored evaluations, newest first.")
    common(p)
    p.add_argument("--run-id", help="Only this run's.")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=evaluations)

    p = sub.add_parser("uncertainty", help="The images to label next, least certain first.")
    common(p)
    p.add_argument("--order", choices=get_args(UncertaintyOrder), default="least_confident")
    p.add_argument("--threshold", type=float, default=0.5, help="no_predictions_above: the confidence.")
    p.add_argument("--run-id", help="Rank by this run's suggestions.")
    p.add_argument("--task", help="Rank by this task's suggestions.")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=uncertainty)
