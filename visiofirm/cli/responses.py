"""An item's answers: fields, events and segments."""

from __future__ import annotations

import argparse
import json

from pydantic import BaseModel, JsonValue, TypeAdapter
from typing_extensions import TypedDict

from visiofirm.cli import console
from visiofirm.cli.arguments import Commands, common, read_as
from visiofirm.cli.server import handle
from visiofirm.sdk import Project


class Answers(TypedDict, total=False):
    """What --write reads."""

    values: dict[str, JsonValue] | None
    events: list[JsonValue] | None
    segments: list[JsonValue] | None


ANSWERS = TypeAdapter(Answers)


def response(args: argparse.Namespace) -> int:
    """One item's answers (fields, events, segments): read, validate or write from a JSON file."""
    project = handle(args)
    if args.write_file:
        data = read_as(args.write_file, ANSWERS)
        given = data.get("values") or {}, data.get("events") or [], data.get("segments") or []
        print(_sent(project, args, *given).model_dump_json(indent=2, exclude_none=True))
        return 0
    found = project.response(args.item_id, set_id=args.set)
    if args.json:
        print(found.model_dump_json(indent=2, exclude_none=True))
        return 0
    console.heading(f"Item {found.item_id} ({found.kind}, set {found.set_id})")
    if found.values:
        console.table(["Field", "Value"], [[k, json.dumps(v)] for k, v in sorted(found.values.items())])
    if found.events:
        console.table(["Event", "Frame", "Seconds"], [[e.label, e.frame, e.seconds] for e in found.events])
    if found.segments:
        console.table(
            ["Segment", "From", "To", "Seconds"],
            [[s.label, s.frame, s.end_frame, s.seconds] for s in found.segments],
        )
    if found.meta:
        console.info("Metadata: " + ", ".join(f"{k}={v}" for k, v in sorted(found.meta.items())))
    if found.validation:
        console.warn(f"{len(found.validation)} validation issue(s)")
    return 0


def _sent(
    project: Project,
    args: argparse.Namespace,
    values: dict[str, JsonValue],
    events: list[JsonValue],
    segments: list[JsonValue],
) -> BaseModel:
    if args.validate_only:
        return project.validate_response(
            args.item_id, values=values, events=events, segments=segments, set_id=args.set
        )
    return project.respond(
        args.item_id, values=values, events=events, segments=segments, set_id=args.set, draft=args.draft
    )


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("response", help="An item's fields and timeline answers: read, validate or write.")
    common(p)
    p.add_argument("item_id", type=int, help="Item id: image id, or video id on a video project.")
    p.add_argument("--set", type=int, default=0, help="0 for the final answer; an annotation set id.")
    p.add_argument(
        "--write", dest="write_file", metavar="FILE", help="Write values/events/segments from JSON."
    )
    p.add_argument("--validate-only", action="store_true", help="With --write: validate without saving.")
    p.add_argument("--draft", action="store_true", help="With --write: allow missing required fields.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=response)
