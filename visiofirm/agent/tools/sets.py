"""Tools for each annotator's own pass of an image, and for comparing them."""

from __future__ import annotations

from typing import get_args

from pydantic import TypeAdapter

from visiofirm.agent.tools.annotations import by_class
from visiofirm.agent.tools.answers import annotations_in, brief, image_id_of
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import GEOMETRY, IMAGE, PROJECT, parameters
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.sets import SetStart
from visiofirm.services import annotation_sets

_START = TypeAdapter[SetStart](SetStart)


def list_annotation_sets(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    image_id = image_id_of(repo, args.text("image"))
    listed = annotation_sets.list_sets(repo, image_id, ctx.user.id)
    return ToolResult(
        data={
            "blind": listed.blind,
            "sets": [
                {
                    **s.model_dump(include={"id", "owner", "status", "objects", "hidden"}),
                    "annotations": [] if s.hidden else [brief(a) for a in repo.sets.objects(s.id)],
                }
                for s in listed.sets
            ],
        }
    )


def compare_annotations(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    result = annotation_sets.comparison(
        repo,
        image_id_of(repo, args.text("image")),
        ctx.user.id,
        with_ai=bool(args.flag("include_ai") or args.maybe_text("run_id")),
        run_id=args.maybe_text("run_id"),
    )
    return ToolResult(
        data={
            "agreement": result.agreement,
            "agreement_incl_ai": result.agreement_ai,
            "participants": [p.name for p in result.participants],
            "objects": [
                {
                    "state": o.state,
                    "label": o.label,
                    "iou": o.iou,
                    "labels": {
                        next(p.name for p in result.participants if p.key == key): m.label
                        for key, m in o.members.items()
                    },
                }
                for o in result.objects
            ],
        }
    )


def save_annotation_set(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    image_id = image_id_of(repo, args.text("image"))
    items = annotations_in(repo, args, "annotations") if "annotations" in args else None
    submit = args.flag("submit")
    mine = next(
        (s for s in annotation_sets.list_sets(repo, image_id, ctx.user.id).sets if s.mine),
        None,
    )
    if mine is not None and "start" in args:
        raise ValidationFailed("You already have a set of this image: send its annotations", set_id=mine.id)
    if items is None and (submit or mine is not None):
        raise ValidationFailed("Give the set's annotations: they replace the ones it has")

    def preview() -> JSON:
        return {
            "image": args.text("image"),
            "would_start": mine is None,
            "would_replace": mine.objects if mine is not None else 0,
            "with": None if items is None else by_class(items),
            "would_submit": submit,
        }

    def act() -> JSON:
        own = mine or annotation_sets.create_set(
            repo, image_id, ctx.user.id, args.maybe("start", _START) or "blank"
        )
        if items is not None:
            own = annotation_sets.save_set(repo, own.id, ctx.user.id, items, submit=submit)
        return own.model_dump(mode="json")

    return confirm(args, preview, act, "save your own annotation set of this image")


def delete_annotation_set(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    set_id = args.integer("set_id")

    def preview() -> JSON:
        found = annotation_sets.deletable(repo, set_id, ctx.user.id)
        return {
            "would_delete": {
                "set_id": set_id,
                "annotator": found.owner_name,
                "status": found.status,
                "objects": found.objects,
            }
        }

    def act() -> JSON:
        annotation_sets.delete_set(repo, set_id, ctx.user.id)
        return {"deleted_set": set_id}

    return confirm(args, preview, act, "delete an annotation set")


TOOLS: list[Tool] = [
    Tool(
        "list_annotation_sets",
        "The people who annotated an image on their own, each pass's state and objects. In blind "
        "mode a pass stays hidden from you until you submit your own.",
        parameters(["project", "image"], project=PROJECT, image=IMAGE),
        list_annotation_sets,
    ),
    Tool(
        "compare_annotations",
        "Match the submitted passes of an image object by object (IoU >= 0.5): each object agreed, "
        "a label conflict, or missing from someone's pass, with the image's agreement (mean pairwise F1).",
        parameters(
            ["project", "image"],
            project=PROJECT,
            image=IMAGE,
            include_ai={"type": "boolean", "description": "Count the suggestions as one more participant."},
            run_id={
                "type": "string",
                "description": "Count only this model run as the model (see list_runs).",
            },
        ),
        compare_annotations,
    ),
    Tool(
        "save_annotation_set",
        "Your own pass of an image, beside its final annotation, to compare with other people's: starts it "
        "if you have none, replaces its annotations, and with submit=true marks it done.",
        parameters(
            ["project", "image"],
            project=PROJECT,
            image=IMAGE,
            annotations={"type": "array", "items": GEOMETRY, "description": "All of the set's objects."},
            start={
                "type": "string",
                "enum": list(get_args(SetStart)),
                "description": "A new set's first content, without annotations: nothing, the image's "
                "predictions, or its final annotation.",
            },
            submit={"type": "boolean", "description": "Mark it done, so it counts in the agreement."},
        ),
        save_annotation_set,
        scope="write",
        destructive=True,
    ),
    Tool(
        "delete_annotation_set",
        "Delete one person's pass of an image (its id is in list_annotation_sets): your own, or as a "
        "reviewer anyone's. The final annotation stays.",
        parameters(["project", "set_id"], project=PROJECT, set_id={"type": "integer"}),
        delete_annotation_set,
        scope="write",
        destructive=True,
    ),
]
