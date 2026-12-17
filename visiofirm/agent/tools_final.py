"""Agent tools that write what people write: final annotations, and the caller's own annotation set.

An agent's work normally lands as predictions for a person to review. These
are for when that person asks for the final annotations themselves, so each
one shows what it would replace until it is confirmed.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING, get_args

from visiofirm.agent.tools import (
    GEOMETRY,
    IMAGE,
    JSON,
    PROJECT,
    TASK,
    Tool,
    ToolContext,
    ToolResult,
    _annotation_in,
    _confirm,
    _image_id,
    _obj,
)
from visiofirm.errors import ValidationFailed
from visiofirm.schemas import AnnotationBatch, SetStart
from visiofirm.services import annotation_sets, versioning

if TYPE_CHECKING:
    from visiofirm.domain import Annotation

BY_IMAGE = {"type": "object", "additionalProperties": {"type": "array", "items": GEOMETRY}}


def _by_class(items: Sequence[Annotation]) -> dict[str, int]:
    return dict(Counter(item.label for item in items))


def save_annotations(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1.batch import save_batch

    repo = ctx.project(args, write=True)
    body = AnnotationBatch.model_validate({k: args[k] for k in AnnotationBatch.model_fields if k in args})

    reviews = body.mark_reviewed and not body.draft and not body.ref

    def preview() -> JSON:
        images: dict[str, JSON] = {}
        for field, given in (("annotations", body.annotations), ("predictions", body.predictions)):
            for image, items in given.items():
                image_id = _image_id(repo, image)
                # Final annotations settle an image: they replace its predictions too.
                scope = True if field == "predictions" else None
                current = (
                    versioning.annotations_at(repo, image_id, body.ref)
                    if body.ref
                    else repo.annotations(image_id, predictions=scope)
                )
                images.setdefault(image, {})[field] = {
                    "would_replace": _by_class([a for a in current if scope or not a.is_prediction]),
                    "would_drop_predictions": sum(a.is_prediction for a in current),
                    "with": dict(Counter(item.label for item in items)),
                }
        return {"images": images, "would_mark_reviewed": bool(body.annotations) and reviews}

    def act() -> JSON:
        return save_batch(repo.folder, body, ctx.user, repo).model_dump()

    return _confirm(args, preview, act, "replace these images' annotations")


def save_annotation_set(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True)
    image_id = _image_id(repo, args["image"])
    items = _annotation_in(repo, args["annotations"]) if "annotations" in args else None
    submit = bool(args.get("submit"))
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
            "image": args["image"],
            "would_start": mine is None,
            "would_replace": mine.objects if mine is not None else 0,
            "with": None if items is None else _by_class(items),
            "would_submit": submit,
        }

    def act() -> JSON:
        own = mine or annotation_sets.create_set(repo, image_id, ctx.user.id, args.get("start", "blank"))
        if items is not None:
            own = annotation_sets.save_set(repo, own.id, ctx.user.id, items, submit=submit)
        return own.model_dump(mode="json")

    return _confirm(args, preview, act, "save your own annotation set of this image")


def delete_annotation_set(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True)
    set_id = int(args["set_id"])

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

    return _confirm(args, preview, act, "delete an annotation set")


FINAL_TOOLS: list[Tool] = [
    Tool(
        "save_annotations",
        "Replace the final annotations of one or more images, as a person's save does; on a Semantic "
        "Segmentation project, their label maps (mask). Only when you were asked for final annotations: "
        "write_predictions leaves them to a person's review. All images are saved, or none.",
        _obj(
            ["project"],
            project=PROJECT,
            annotations={
                **BY_IMAGE,
                "description": "Image filename to the annotations that replace all it has.",
            },
            predictions={
                **BY_IMAGE,
                "description": "Image filename to the predictions that replace its earlier ones.",
            },
            task=TASK,
            mark_reviewed={"type": "boolean", "default": True},
            draft={
                "type": "boolean",
                "description": "Work in progress: annotations with a confidence stay predictions, and the "
                "images are not marked reviewed. Predictions you leave out are dropped.",
            },
            if_match={
                "type": "object",
                "additionalProperties": {"type": "string"},
                "description": "Image filename to its etag from get_annotations, to refuse stale writes.",
            },
            origin={
                "type": "string",
                "description": "What proposed the predictions, e.g. 'model:mine'; yourself by default.",
            },
            ref={"type": "string", "description": "A branch to write the annotations to instead of main."},
        ),
        save_annotations,
        scope="write",
        destructive=True,
    ),
    Tool(
        "save_annotation_set",
        "Your own pass of an image, beside its final annotation, to compare with other people's: starts it "
        "if you have none, replaces its annotations, and with submit=true marks it done.",
        _obj(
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
        _obj(["project", "set_id"], project=PROJECT, set_id={"type": "integer"}),
        delete_annotation_set,
        scope="write",
        destructive=True,
    ),
]
