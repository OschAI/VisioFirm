"""Tools for the annotations of images: reading, changing, deleting and replacing them.

An agent's work normally lands as suggestions for a person to review. ``save_annotations`` is for
when that person asks for the final annotations themselves.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, get_args

from pydantic import TypeAdapter

from visiofirm.agent.tools.answers import brief, image_id_of, listed
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import (
    FRAME,
    GEOMETRY,
    GEOMETRY_PROPERTIES,
    IMAGE,
    KIND,
    LISTED_LIMIT,
    PROJECT,
    SCOPE,
    TASK,
    VIDEO,
    parameters,
)
from visiofirm.db.annotation_scope import AnnotationScope, Kind
from visiofirm.domain import Annotation, AnnotationKind, Stage
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.batch import AnnotationBatch
from visiofirm.services.etags import etag
from visiofirm.services.versions import reading

if TYPE_CHECKING:
    from visiofirm.db.repository import ProjectRepository

_KIND = TypeAdapter[Kind](Kind)

BY_IMAGE = {"type": "object", "additionalProperties": {"type": "array", "items": GEOMETRY}}


def get_annotations(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.versions.refs import MAIN

    repo = ctx.project(args)
    image_id = image_id_of(repo, args.text("image"))
    ref = args.maybe_text("ref")
    if ref and ref != MAIN:
        held = reading.annotations_at(repo, image_id, ref)
        return ToolResult(
            data={"ref": ref, "total": {"annotations": len(held)}, "annotations": listed(held, args)}
        )
    annotations = repo.annotations.of_image(image_id, predictions=False)
    predictions = repo.annotations.of_image(image_id, predictions=True)
    coverage: JSON = {}
    if repo.tasks.current().type.kind is AnnotationKind.MASK:
        from visiofirm.services import semantic

        record = repo.images.get(image_id)
        coverage = {
            "labelled_fraction": round(
                sum(semantic.coverage(annotations).values()) / (record.width * record.height), 4
            )
        }
    return ToolResult(
        data={
            "total": {"annotations": len(annotations), "predictions": len(predictions)},
            "annotations": listed(annotations, args),
            "predictions": listed(predictions, args),
            **coverage,
            "reviewed": repo.images.is_reviewed(image_id),
            "etag": etag(repo, image_id),
        }
    )


def update_annotation(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.schemas.annotations import AnnotationPatch
    from visiofirm.services.annotating import single

    repo = ctx.project(args, write=True)
    given = args.only(*AnnotationPatch.model_fields)
    changes = AnnotationPatch.model_validate(given).model_dump(exclude_unset=True)
    if not changes:
        raise ValidationFailed("Give label, geometry or attributes to change")
    result = single.patch_annotation(
        repo, args.integer("annotation_id"), changes, if_match=args.maybe_text("if_match")
    )
    return ToolResult(data={"updated": brief(result)})


def delete_annotation(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import single

    repo = ctx.project(args, write=True)
    annotation_id = args.integer("annotation_id")
    return confirm(
        args,
        lambda: {"would_delete": brief(repo.annotations.get(annotation_id))},
        lambda: {
            "deleted": brief(
                single.delete_annotation(repo, annotation_id, if_match=args.maybe_text("if_match"))
            )
        },
        "delete one annotation",
    )


def scope_of(repo: ProjectRepository, args: Arguments) -> AnnotationScope:
    return AnnotationScope(
        # An empty list matches nothing, as everywhere else; only a missing one means every image.
        image_ids=None
        if args.maybe_texts("images") is None
        else [image_id_of(repo, f) for f in args.texts("images")],
        annotation_ids=args.maybe_integers("annotation_ids"),
        origin=args.maybe_text("origin"),
        labels=args.maybe_texts("classes"),
        run_id=args.maybe_text("run_id"),
    )


def _kind(args: Arguments) -> Kind:
    """Which annotations are meant; one given as null is refused, as it may stand for any of them."""
    return args.read("kind", _KIND) if "kind" in args else "all"


def _set_scope(repo: ProjectRepository, args: Arguments) -> AnnotationScope:
    scope = scope_of(repo, args)
    if scope.annotation_ids:
        # Refuse ids that match nothing rather than quietly act on the rest:
        # the model then looks them up again instead of reporting work it did not do.
        given = AnnotationScope(annotation_ids=scope.annotation_ids)
        found = {a.annotation_id for a in repo.annotations.matching(given)}
        missing = sorted(set(scope.annotation_ids) - found)
        if missing:
            raise ValidationFailed(
                "No annotation or suggestion has these ids in this project", missing=missing
            )
    return scope


def _on_frames(repo: ProjectRepository, args: Arguments, among: Sequence[int] | None) -> list[int]:
    """The ids of what a video holds between ``start_frame`` and ``end_frame``, or of those given, ``among``."""
    video = repo.videos.get(args.integer("video_id"))
    start, end = args.maybe_integer("start_frame"), args.maybe_integer("end_frame")
    if (start is None) != (end is None):
        raise ValidationFailed("Give both start_frame and end_frame, or neither")
    return [
        a.annotation_id
        for number, group in repo.videos.annotations(video.video_id).items()
        if start is None or end is None or start <= number <= end
        for a in group
        if a.annotation_id is not None and (among is None or a.annotation_id in among)
    ]


def delete_annotations(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import many

    repo = ctx.project(args, write=True)
    scope = _set_scope(repo, args)
    if args.maybe_integer("video_id") is not None:
        scope = replace(scope, annotation_ids=_on_frames(repo, args, scope.annotation_ids))
    elif args.maybe_text("start_frame") is not None or args.maybe_text("end_frame") is not None:
        raise ValidationFailed("Say which video these frames are of: video_id")
    elif not any((scope.image_ids, scope.annotation_ids, scope.labels, scope.origin, scope.run_id)):
        raise ValidationFailed(
            "Name what to delete: images, video_id, annotation_ids, classes, origin or run_id "
            "(delete_class removes a class with all its annotations)"
        )
    kind = _kind(args)
    return confirm(
        args,
        lambda: many.delete_many(repo, scope, kind=kind, dry_run=True),
        lambda: many.delete_many(repo, scope, kind=kind),
        "delete a set of annotations",
        rehearsed=False,
    )


def relabel_annotations(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import many

    repo = ctx.project(args, write=True)
    scope, kind = _set_scope(repo, args), _kind(args)
    return confirm(
        args,
        lambda: many.relabel_many(repo, args.text("to"), scope, kind=kind, dry_run=True),
        lambda: many.relabel_many(repo, args.text("to"), scope, kind=kind),
        f"relabel a set of annotations as {args['to']!r}",
        rehearsed=False,
    )


def by_class(items: Sequence[Annotation]) -> dict[str, int]:
    return dict(Counter(item.label for item in items))


def save_annotations(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating.batch import save_batch
    from visiofirm.services.versions.policy import write_to

    body = AnnotationBatch.model_validate(args.only(*AnnotationBatch.model_fields))
    repo = ctx.project(args, write=True, action=write_to(body.ref))

    reviews = body.mark_reviewed and not body.draft and not body.ref

    def preview() -> JSON:
        images: dict[str, JSON] = {}
        for field, given in (("annotations", body.annotations), ("predictions", body.predictions)):
            for image, items in given.items():
                image_id = image_id_of(repo, image)
                # Final annotations settle an image: they replace its suggestions too.
                scope = True if field == "predictions" else None
                current = (
                    reading.annotations_at(repo, image_id, body.ref)
                    if body.ref
                    else repo.annotations.of_image(image_id, predictions=scope)
                )
                images.setdefault(image, {})[field] = {
                    "would_replace": by_class([a for a in current if scope or not a.is_prediction]),
                    "would_drop_predictions": sum(a.is_prediction for a in current),
                    "with": dict(Counter(item.label for item in items)),
                }
        return {"images": images, "would_mark_reviewed": bool(body.annotations) and reviews}

    def act() -> JSON:
        return save_batch(repo, body).model_dump()

    return confirm(args, preview, act, "replace these images' annotations")


TOOLS: list[Tool] = [
    Tool(
        "get_annotations",
        "The annotations and suggestions of one image, as data (ids, labels, boxes, confidence): the first "
        "of each up to limit; total says how many there are.",
        parameters(
            ["project", "image"],
            project=PROJECT,
            image=IMAGE,
            ref={"type": "string"},
            task=TASK,
            limit=LISTED_LIMIT,
        ),
        get_annotations,
    ),
    Tool(
        "update_annotation",
        "Move one annotation or suggestion, or change its class, by its id.",
        parameters(
            ["project", "annotation_id"],
            project=PROJECT,
            annotation_id={"type": "integer"},
            label={"type": "string"},
            bbox={"type": "array", "items": {"type": "number"}},
            rotation={"type": "number"},
            segmentation={"type": "array", "items": {"type": "number"}},
            keypoints={
                "type": "array",
                "description": "Keypoints: [[x, y, v], ...] in template order.",
                "items": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
            },
            points={
                "type": "array",
                "description": "Polyline or point coordinates: [{x, y}, ...].",
                "items": {"type": "object", "properties": {"x": {"type": "number"}, "y": {"type": "number"}}},
            },
            attributes={"type": "object", "description": "Attribute values, keyed by attribute key."},
            box3d=GEOMETRY_PROPERTIES["box3d"],
            confidence={"type": "number", "minimum": 0, "maximum": 1},
            track_id=GEOMETRY_PROPERTIES["track_id"],
            text={"type": "string", "description": "OCR: the transcription."},
            reading_order={"type": "integer", "minimum": 1, "description": "OCR: 1..n in reading order."},
            text_meta={"type": "object", "description": "OCR: language, script, legibility, granularity."},
            if_match={"type": "string"},
            task=TASK,
        ),
        update_annotation,
        scope="write",
        unasked=True,
    ),
    Tool(
        "delete_annotation",
        "Delete one annotation or suggestion by its id.",
        parameters(
            ["project", "annotation_id"],
            project=PROJECT,
            annotation_id={"type": "integer"},
            if_match={"type": "string", "description": "The etag from get_annotations."},
        ),
        delete_annotation,
        scope="write",
        destructive=True,
    ),
    Tool(
        "delete_annotations",
        "Delete a set of annotations and/or suggestions in one step: several ids on one image, "
        "every box of some classes on some images, everything from one origin. Filters combine; "
        "at least one is required. Shows what would go, per class, before anything is deleted. On more "
        "than one image it needs the review permission.",
        parameters(
            ["project"],
            **SCOPE,
            kind=KIND,
            video_id={**VIDEO, "description": "Only on this video, or its frames from start to end."},
            start_frame=FRAME,
            end_frame=FRAME,
        ),
        delete_annotations,
        scope="write",
        destructive=True,
    ),
    Tool(
        "relabel_annotations",
        "Give a set of annotations and/or suggestions another class (which must exist): some ids, "
        "one class on some images (e.g. classes=['truck'], to='bus'). Unlike rename_class, it "
        "touches only what the filters match.",
        parameters(["project", "to"], **SCOPE, kind=KIND, to={"type": "string"}),
        relabel_annotations,
        scope="write",
        destructive=True,
    ),
    Tool(
        "save_annotations",
        "Replace the final annotations of one or more images, as a person's save does; on a Semantic "
        "Segmentation project, their label maps (mask). Only when you were asked for final annotations: "
        "write_predictions leaves them to a person's review. Classes must exist (add_classes). All images are saved, or none.",
        parameters(
            ["project"],
            project=PROJECT,
            annotations={
                **BY_IMAGE,
                "description": "Image filename to the annotations that replace all it has.",
            },
            predictions={
                **BY_IMAGE,
                "description": "Image filename to the suggestions that replace its earlier ones.",
            },
            task=TASK,
            mark_reviewed={"type": "boolean", "default": True},
            draft={
                "type": "boolean",
                "description": "Work in progress: annotations with a confidence stay suggestions, and the "
                "images are not marked reviewed. Suggestions you leave out are dropped.",
            },
            if_match={
                "type": "object",
                "additionalProperties": {"type": "string"},
                "description": "Image filename to its etag from get_annotations, to refuse stale writes.",
            },
            stage={
                "type": "object",
                "additionalProperties": {"type": "string", "enum": list(get_args(Stage))},
                "description": "Image filename to the stage you read it at, so that a call sent again does "
                "not accept, as its reviewer, what the first one submitted.",
            },
            origin={
                "type": "string",
                "description": "What proposed the suggestions, e.g. 'model:mine'; yourself by default.",
            },
            ref={"type": "string", "description": "A branch to write the annotations to instead of main."},
        ),
        save_annotations,
        scope="write",
        destructive=True,
    ),
]
