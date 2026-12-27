"""Tools for a project's images: listing, querying, looking at one, deleting."""

from __future__ import annotations

import json
import random
from collections.abc import Collection, Mapping
from pathlib import Path

from pydantic import TypeAdapter
from typing_extensions import TypedDict

from visiofirm.agent.tools.answers import listed, photograph
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import IMAGE, LISTED_LIMIT, PROJECT, parameters
from visiofirm.core.frame_address import is_frame
from visiofirm.db.columns.stored import stored_values
from visiofirm.db.records import ImageFilter, ImageStatusName
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Stage
from visiofirm.schemas.images import ColumnValueOut
from visiofirm.services.filter_operators import operators_help
from visiofirm.services.filter_rules import image_rules
from visiofirm.services.filters import parse_filter_data


class SimpleFilters(TypedDict, total=False):
    """The fields of an ImageFilter that a tool gives by name."""

    annotated: bool | None
    predicted: bool | None
    reviewed: bool | None
    has_class: str | None
    min_confidence: float | None
    max_confidence: float | None
    min_boxes: int | None
    max_boxes: int | None
    flagged: bool | None
    origin: str | None
    search: str | None
    text: str | None
    status: ImageStatusName | None
    stage: Stage | None


_SIMPLE = TypeAdapter[SimpleFilters](SimpleFilters)


FILTERS = {
    "annotated": {"type": "boolean"},
    "predicted": {"type": "boolean"},
    "reviewed": {"type": "boolean"},
    "has_class": {"type": "string"},
    "min_confidence": {"type": "number"},
    "max_confidence": {"type": "number"},
    "min_boxes": {"type": "integer"},
    "max_boxes": {"type": "integer"},
    "flagged": {"type": "boolean"},
    "origin": {
        "type": "string",
        "description": "A part of the origin, e.g. 'agent' or 'model:yolo'; * is a wildcard.",
    },
}
FILTER_TREE = {
    "type": "object",
    "description": "Structured filter tree: {op: and|or|not, rules: [...]}. A rule is "
    "{key, op, value}; the operators of each key: " + operators_help() + ". attribute/field/meta/col "
    "rules name it in name or column, a field takes the operators of its type, updated between takes "
    "[from, to], similarity takes image and min_score, or text and limit (its scores are low, so only the best count).",
}


def simple_filter(given: Mapping[str, object]) -> ImageFilter:
    return ImageFilter(**_SIMPLE.validate_python(given))


def column_values(values: Mapping[str, ColumnValueOut], keys: Collection[str] | None = None) -> JSON:
    """What an item has in these custom columns; with ``keys``, in those alone and in their order."""
    shown = values if keys is None else {key: values[key] for key in keys if key in values}
    return {key: {"num": value.num, "text": value.text} for key, value in shown.items()}


def list_images(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    asked = simple_filter(args.only(*FILTERS))
    rows = [r for r in repo.browser.statuses(asked) if not is_frame(r.path)]
    total = len(rows)
    if args.get("random"):
        rows = random.Random(args.maybe_integer("seed")).sample(rows, min(args.integer("random"), len(rows)))
    offset, limit = args.integer("offset", 0), min(args.integer("limit", 50), 500)
    rows = rows[offset : offset + limit]
    return ToolResult(
        data={
            "total_matching": total,
            "images": [
                {
                    "image": Path(r.path).name,
                    "annotated": r.annotated,
                    "predicted": r.predicted,
                    "reviewed": r.reviewed,
                }
                for r in rows
            ],
        }
    )


def view_image(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.render import render
    from visiofirm.services.versions import reading
    from visiofirm.services.versions.refs import MAIN
    from visiofirm.storage import local_path

    repo = ctx.project(args)
    record = photograph(repo, args.text("image"))
    image_id = record.image_id
    overlay = args.maybe_text("overlay") or "both"
    ref = args.maybe_text("ref")
    if ref and ref != MAIN:
        items = reading.annotations_at(repo, image_id, ref)
    else:
        wanted = {"annotations": False, "predictions": True, "both": None}
        items = [] if overlay == "none" else repo.annotations.of_image(image_id, predictions=wanted[overlay])
    data, transform = render(
        local_path(record.path),
        items,
        max_side=args.integer("max_side", 1024),
        crop=args.maybe_numbers("crop"),
        style=repo.project.info().annotation_style,
    )
    note = (
        f"{args['image']} ({record.width}x{record.height}px). Boxes are labelled '#id label [confidence]'. "
        f"Rendered at scale {transform['scale']:.3f}"
        + (
            f", cropped at offset ({transform['offset_x']:.0f},{transform['offset_y']:.0f})"
            if args.maybe_numbers("crop")
            else ""
        )
        + ". Coordinates in tools are always in original image pixels."
    )
    briefs = listed(items, args)
    return ToolResult(
        text=f"{note}\nAnnotations ({len(briefs)} of {len(items)}): {json.dumps(briefs)}",
        data={
            "image": args.text("image"),
            "width": record.width,
            "height": record.height,
            "total": len(items),
            "annotations": briefs,
            "transform": transform,
        },
        images=[(data, "image/jpeg")],
    )


def delete_images(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.media.deletion import images_named, remove_images

    repo = ctx.project(args, write=True, action="media")
    names: list[str] = args.texts("images")

    def preview() -> JSON:
        found = images_named(repo, names)
        by_class: dict[str, int] = {}
        for image in found:
            for a in repo.annotations.of_image(image.image_id, predictions=False):
                by_class[a.label] = by_class.get(a.label, 0) + 1
        return {
            "would_delete_images": len(found),
            "images": [Path(i.path).name for i in found],
            "by_class": by_class,
        }

    return confirm(args, preview, lambda: {"deleted": remove_images(repo, names)}, "delete images")


def _parse_filter(repo: ProjectRepository, raw: object) -> ImageFilter:
    if raw is None:
        return ImageFilter()
    return ImageFilter(rules=image_rules(repo, parse_filter_data(raw)))


def query_images(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    image_filter = _parse_filter(repo, args.get("filter"))
    order = args.maybe_text("order")
    limit = min(args.integer("limit", 50), 500)
    offset = args.integer("offset", 0)
    columns = args.maybe_texts("columns")
    keys = [str(c) for c in columns] if columns is not None else None
    rows = repo.browser.page(image_filter, order=order, offset=offset, limit=limit)
    total = repo.browser.count(image_filter)
    ids = [row.image_id for row in rows]
    values = stored_values(repo.project_scope, "image", ids, keys)
    answers = repo.answers.of_images(ids)
    items = []
    for row in rows:
        items.append(
            {
                "id": row.image_id,
                "image": Path(row.path).name,
                "annotated": row.annotated,
                "predicted": row.predicted,
                "reviewed": row.reviewed,
                "stage": row.stage,
                "split": row.split,
                "objects": row.objects,
                "predictions": row.predictions,
                "max_confidence": row.max_confidence,
                "min_confidence": row.min_confidence,
                "uncertainty": row.uncertainty,
                "agreement": row.agreement,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                "columns": column_values(values.get(row.image_id, {})),
                "fields": dict(answers[row.image_id].values) if row.image_id in answers else {},
            }
        )
    return ToolResult(data={"total": total, "items": items})


TOOLS: list[Tool] = [
    Tool(
        "list_images",
        "List or sample images, filtered by status, class, confidence, box count, flags or origin.",
        parameters(
            ["project"],
            project=PROJECT,
            **FILTERS,
            random={"type": "integer", "description": "Random sample of this size."},
            seed={"type": "integer"},
            limit={"type": "integer", "default": 50},
            offset={"type": "integer"},
        ),
        list_images,
    ),
    Tool(
        "view_image",
        "Look at an image with its annotations and suggestions drawn; each box is labelled "
        "'#id label confidence'. Use crop [x,y,w,h] to zoom. Returns the picture and the list "
        "of boxes, the first up to limit; total says how many there are.",
        parameters(
            ["project", "image"],
            project=PROJECT,
            image=IMAGE,
            overlay={"type": "string", "enum": ["annotations", "predictions", "both", "none"]},
            crop={"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
            max_side={"type": "integer", "default": 1024},
            ref={"type": "string", "description": "Branch, tag or commit; default main."},
            limit=LISTED_LIMIT,
        ),
        view_image,
    ),
    Tool(
        "delete_images",
        "Delete images from a project, with every annotation on them, for good.",
        parameters(
            ["project", "images"], project=PROJECT, images={"type": "array", "items": IMAGE, "minItems": 1}
        ),
        delete_images,
        scope="write",
        destructive=True,
    ),
    Tool(
        "query_images",
        "Query a project's images with a structured filter tree and sort: classes, attributes, tags, "
        "annotators, reviewers, status, stage, confidence, agreement, comments, size, origin, updated "
        "range, similarity, item fields, metadata, custom columns and AND/OR/NOT groups. Sorts by "
        "updated, confidence, agreement, uncertainty, objects, comments, similarity or col:<key>; with a similarity rule the best match "
        "comes first.",
        parameters(
            ["project"],
            project=PROJECT,
            filter=FILTER_TREE,
            order={
                "type": "string",
                "description": "id, name, updated, min_confidence, max_confidence, confidence, agreement, "
                "agreement_ai, uncertainty, objects, comments, similarity, col:<key>; prefix - descending. "
                "Default: id, or -similarity (best match first) with one similarity rule.",
            },
            columns={"type": "array", "items": {"type": "string"}},
            limit={"type": "integer", "minimum": 1, "maximum": 500},
            offset={"type": "integer", "minimum": 0},
        ),
        query_images,
    ),
]
