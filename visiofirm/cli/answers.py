"""What the commands have in common in what they say."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Mapping, Sequence

from pydantic import BaseModel, JsonValue

from visiofirm.cli import console
from visiofirm.errors import VisioFirmError
from visiofirm.schemas.base import JobStatus
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.sdk import Job

# So many refused files are named one by one.
NAMED = 20


def report(args: argparse.Namespace, answer: BaseModel | None, said: str) -> int:
    """What a change did: one line, or with --json what the API returned (null when that is nothing)."""
    if not args.json:
        console.success(said)
    elif answer is None:
        print("null")
    else:
        print_json(answer)
    return 0


def print_json(answer: BaseModel | Sequence[BaseModel], *, exclude_none: bool = False) -> None:
    """What the API returned, as --json prints it."""
    found = (
        answer.model_dump(mode="json", exclude_none=exclude_none)
        if isinstance(answer, BaseModel)
        else [row.model_dump(mode="json", exclude_none=exclude_none) for row in answer]
    )
    print(json.dumps(found, indent=2))


def refusal_code(rejected: Sequence[RejectedFile]) -> int:
    """The exit code: 1 when a file was refused. One whose name the project already has is not: it was sent before."""
    return int(any(not one.taken for one in rejected))


def report_refused(rejected: Sequence[RejectedFile]) -> int:
    """Name each file the server refused, with the reason, say how many it has already, and return the exit code."""
    refused = [one for one in rejected if not one.taken]
    for one in refused[:NAMED]:
        console.warn(f"{one.filename}: {one.reason}")
    if len(refused) > NAMED:
        console.warn(f"and {len(refused) - NAMED} more, refused as well")
    if there := [one.filename for one in rejected if one.taken]:
        names = ", ".join(there[:3]) + (", ..." if len(there) > 3 else "")
        console.info(f"{len(there)} already there by name, left as they are: {names}")
    return refusal_code(rejected)


def _report_progress(status: JobStatus) -> None:
    """One line per step a job reports: "120/360 frames"."""
    if status.counts is not None and status.state == "running":
        counts = status.counts
        console.detail(f"  {counts.done}/{counts.total} {counts.items or ''}".rstrip())


def _stop(job: Job, what: str) -> None:
    """Who stops waiting for a job wants it stopped: --no-wait is for leaving it to run."""
    try:
        job.cancel()
    except VisioFirmError as exc:
        console.warn(f"{what} goes on, as job {job.id}: {exc.detail}")
    else:
        console.warn(f"{what} is being cancelled (job {job.id})")


def report_job(
    job: Job, args: argparse.Namespace, what: str, done: Callable[[Mapping[str, JsonValue]], str]
) -> int:
    """Follow a job to its end and say what it did, or with --no-wait only print its id."""
    if args.no_wait:
        if args.json:
            print_json(job.status())
        else:
            console.info(job.id)
        return 0
    try:
        result = job.wait(progress=_report_progress)
    except KeyboardInterrupt:
        _stop(job, what)
        raise
    if args.json:
        print_json(result)
    elif result.state == "cancelled":
        console.warn(f"{what} was cancelled")
    else:
        counts = result.result or {}
        console.success(done(counts))
        if result.detail and (counts.get("skipped") or counts.get("failed")):
            console.warn(result.detail)
    return int(result.state == "cancelled")
