"""The tools an agent can use on VisioFirm.

One catalogue, three consumers: the in-app chat calls these in-process, the
REST endpoints under ``/api/v1/agent/tools`` serve them to anything that can
make an HTTP request, and the separate ``visiofirm-mcp`` server turns those
endpoints into MCP tools. A tool added here appears in all three.

Design rules, each from how agents actually fail:

* The model never draws geometry from scratch. It asks a detector
  (:func:`detect`) or the click segmenter (:func:`segment`) and reviews the
  result on a rendered image whose boxes carry their ids (:func:`view_image`).
* Agent work lands as **predictions** for a person to accept; flagging is
  always available as an alternative to guessing.
* Destructive tools refuse to act without ``confirm: true`` and return a
  dry-run of what they would do instead. The chat additionally asks the user.
"""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_args

import numpy as np

from visiofirm.config import DevicePreference
from visiofirm.db.engine import rehearse
from visiofirm.domain import AnnotationKind, BBox, Box3D, SetupType, UpAxis
from visiofirm.errors import NotFound, ValidationFailed, VisioFirmError
from visiofirm.schemas import IssueCategory, Preferences

if TYPE_CHECKING:
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.domain import Annotation, ImageRecord, Polygon
    from visiofirm.models.user import User
    from visiofirm.services.click_segment import ClickResult
    from visiofirm.services.jobs import JobBackend, JobHandle

logger = logging.getLogger(__name__)

# Tool arguments and schemas: JSON objects, as a model or an MCP client sends them.
JSON = dict[str, Any]


@dataclass(slots=True)
class ToolResult:
    text: str = ""
    data: object = None  # anything json.dumps renders, with str() for the rest
    images: list[tuple[bytes, str]] = field(default_factory=list)
    is_error: bool = False

    def as_payload(self) -> JSON:
        content: list[JSON] = []
        if self.text:
            content.append({"type": "text", "text": self.text})
        elif self.data is not None:
            content.append({"type": "text", "text": json.dumps(self.data, default=str)})
        for data, mime in self.images:
            content.append({"type": "image", "data": base64.b64encode(data).decode(), "mimeType": mime})
        return {"content": content, "isError": self.is_error, "structuredContent": self.data}


@dataclass(slots=True)
class ToolContext:
    """What a tool call runs with: the caller, and where to submit jobs."""

    user: User
    jobs: JobBackend | None = None
    default_project: str | None = None
    session_id: str | None = None

    def project(self, args: JSON, *, write: bool = False, action: str | None = None) -> ProjectRepository:
        from visiofirm.agent.switch import require_enabled
        from visiofirm.api.deps import open_project
        from visiofirm.db.accounts import get_account_store

        name = args.get("project") or self.default_project
        if not name:
            raise ValidationFailed("Say which project (the 'project' argument)")
        repo = open_project(str(name), self.user, write=write, action=action)
        record = get_account_store().project_record(repo.folder)
        require_enabled(record.org_id if record else None)
        # A 'task' argument narrows every tool to that task's classes and annotations.
        return repo.for_task(str(args["task"])) if args.get("task") else repo

    def require_jobs(self) -> JobBackend:
        if self.jobs is None:
            raise ValidationFailed("No job runner available here")
        return self.jobs


Handler = Callable[[ToolContext, JSON], ToolResult]


@dataclass(slots=True)
class Tool:
    name: str
    description: str
    parameters: JSON
    handler: Handler
    # "read" tools never change anything; "write" ones need the editor role.
    scope: str = "read"
    destructive: bool = False
    feature: str | None = None
    # Install administration: listed and run only for a caller require_admin accepts.
    admin: bool = False
    # Earlier names that still call it; only ``name`` is listed.
    aliases: tuple[str, ...] = ()

    def schema(self) -> JSON:
        params = json.loads(json.dumps(self.parameters))
        if self.destructive:
            params.setdefault("properties", {})["confirm"] = {
                "type": "boolean",
                "description": "Must be true to actually do it; otherwise a dry run is returned.",
            }
        return params

    def describe(self) -> JSON:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.schema(),
            "scope": self.scope,
            "destructive": self.destructive,
            "feature": self.feature,
            "admin": self.admin,
        }


# ------------------------------------------------------------------ schema bits
PROJECT = {"type": "string", "description": "Project name (folder), as list_projects returns it."}
IMAGE = {"type": "string", "description": "Image filename within the project."}
CLASS_HOTKEY = {
    "type": ["string", "null"],
    "description": "The key that picks the class in the editors: a letter or 1-9, alone or with Shift "
    "('c', 'shift+3'); null for none. Refused when the editor already uses it.",
}
TASK = {
    "type": "string",
    "description": "Key of one of the project's tasks (list_tasks), to work on it only; "
    "omit for every task when reading, the first task when writing.",
}
VIDEO = {"type": "integer", "description": "Video id, as list_videos returns it."}
FRAME = {"type": "integer", "description": "Frame number, from 0."}
UPLOAD = {"type": "string", "description": "The upload id the user's chat message carries."}
UP_AXIS = {
    "type": "string",
    "enum": list(get_args(UpAxis)),
    "description": "3D scenes: the files' up axis; auto levels each scan on its floor, -y is a camera frame.",
}


def _obj(required: list[str] | None = None, **props: JSON) -> JSON:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": False}


DEVICE = {
    "type": "string",
    "enum": list(get_args(DevicePreference)),
    "default": "auto",
    "description": "Where the model runs; 'cpu' when the GPU is out of memory.",
}
DETECT_THRESHOLD = 0.25
# The detector's options, for detect and detect_frame.
DETECTION: JSON = {
    "prompt": {
        "type": "string",
        "description": "Phrases separated by commas or ' . ', e.g. 'red car, traffic cone'. Overrides classes; "
        "each phrase is labelled with the project class it names ('red car' -> car).",
    },
    "classes": {"type": "array", "items": {"type": "string"}, "description": "Only these project classes."},
    "prompt_map": {
        "type": "object",
        "additionalProperties": {"type": "string"},
        "description": 'Phrase per class, e.g. {"worker": "person wearing a hard hat"}',
    },
    "mode": {
        "type": "string",
        "enum": ["zero-shot", "custom-model", "clip"],
        "default": "zero-shot",
        "description": "custom-model runs the weights or model named by model; clip classifies the image.",
    },
    "box_threshold": {"type": "number", "default": DETECT_THRESHOLD},
    "model": {"type": "string", "default": "tiny"},
    "device": DEVICE,
}
# What the click model is told, for segment and segment_frame.
CLICK: JSON = {
    "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
    "labels": {"type": "array", "items": {"type": "integer"}, "description": "1 include, 0 exclude"},
    "box": {"type": "array", "items": {"type": "number"}},
    "whole_object": {
        "type": "boolean",
        "default": True,
        "description": "false takes the best-scored part instead: a jacket rather than its wearer.",
    },
}

GEOMETRY = {
    "type": "object",
    "description": "One annotation: label plus bbox [x, y, width, height] in image pixels, "
    "or segmentation [x1, y1, x2, y2, ...] for polygons. Semantic Segmentation projects take mask "
    "(COCO RLE); paint them with segment(save_as_prediction=...) instead of writing RLE.",
    "properties": {
        "label": {"type": "string"},
        "task": {"type": "string", "description": "Key of the task it answers, on a project of several."},
        "bbox": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
        "segmentation": {"type": "array", "items": {"type": "number"}},
        "rotation": {"type": "number"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "mask": {
            "type": "object",
            "description": "Semantic Segmentation: the class's pixels as COCO's uncompressed RLE, "
            "{size: [height, width], counts: [...]}, down the columns, unlabelled run first.",
        },
        "keypoints": {
            "type": "array",
            "description": "Keypoints tasks: [[x, y, v], ...] in the class skeleton's template order; "
            "v is 0 not labelled, 1 occluded, 2 visible.",
            "items": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
        },
        "points": {
            "type": "array",
            "description": "Polyline or point coordinates: [{x, y}, ...] in pixels.",
            "items": {
                "type": "object",
                "properties": {"x": {"type": "number"}, "y": {"type": "number"}},
                "required": ["x", "y"],
            },
        },
        "attributes": {
            "type": "object",
            "description": "Values for the class's attributes (see set_attributes), keyed by attribute key.",
        },
        "track_id": {
            "type": "integer",
            "description": "Video: the persistent track this object belongs to (see list_tracks).",
        },
        "box3d": {
            "type": "object",
            "description": "3D projects: {cx, cy, cz, length, width, height, yaw, pitch, roll} in metres "
            "and radians: in a 3D Bounding Box project the camera frame (+x right, +y down, +z forward), in "
            "a 3D Scene project the scene file's own frame. Get one from lift_box3d or scene_box rather than "
            "estimating it.",
        },
        "text": {"type": "string", "description": "OCR text regions: the transcription."},
        "reading_order": {"type": "integer", "minimum": 1, "description": "OCR: 1..n in reading order."},
        "text_meta": {
            "type": "object",
            "description": "OCR text metadata: language (BCP-47), script (printed|handwritten), "
            "legibility (legible|partly|illegible), granularity (word|line|block).",
        },
    },
    "required": ["label"],
}


# ----------------------------------------------------------------------- helpers
def _image_id(repo: ProjectRepository, filename: str) -> int:
    from visiofirm.api.v1.annotations import image_id_of

    return image_id_of(repo, repo.folder, filename)


def _photograph(repo: ProjectRepository, filename: str) -> ImageRecord:
    """An image an image model can look at: a 3D scene's file is not one."""
    from visiofirm.services.scenes import require_photographs

    require_photographs(repo)
    return repo.require_image_by_id(_image_id(repo, filename))


def _brief(a: Annotation) -> JSON:
    out: JSON = {"id": a.annotation_id, "label": a.label}
    if a.box is not None:
        out["bbox"] = [round(v, 1) for v in a.box.xywh]
    elif a.polygon is not None:
        out["bbox"] = [round(v, 1) for v in a.polygon.bbox.xywh]
        out["polygon_points"] = len(a.polygon.points) // 2
    if a.box3d is not None:
        out["box3d"] = {k: round(v, 3) for k, v in a.box3d.as_values().items()}
    if a.mask is not None:
        out["pixels"] = a.mask.area
    if a.is_prediction:
        out["confidence"] = round(a.confidence, 3)
    if a.origin and a.origin != "human":
        out["origin"] = a.origin
    if a.geometry:
        import json as _json

        geometry = _json.loads(a.geometry)
        out["geometry"] = geometry
        if isinstance(geometry, dict) and a.kind is AnnotationKind.KEYPOINTS:
            out["keypoints"] = geometry.get("points")
        elif isinstance(geometry, dict) and a.kind is AnnotationKind.POLYLINE:
            out["points"] = geometry.get("points")
        elif isinstance(geometry, dict) and a.kind is AnnotationKind.POINT:
            out["point"] = {"x": geometry.get("x"), "y": geometry.get("y")}
    if a.attributes:
        from visiofirm.fields import load_values

        out["attributes"] = load_values(a.attributes)
    if a.track_id is not None:
        out["track_id"] = a.track_id
    if a.text is not None:
        out["text"] = a.text
    if a.reading_order is not None:
        out["reading_order"] = a.reading_order
    if a.text_meta:
        out["text_meta"] = a.meta
    return out


def check_flags(tool: Tool, args: JSON) -> None:
    """Refuse anything but true or false for the arguments the tool declares as booleans.

    A model may send the text "false", which Python counts as true: read as a
    yes, it would delete what the caller asked to keep.
    """
    for key, declared in tool.schema()["properties"].items():
        if declared.get("type") == "boolean" and key in args and not isinstance(args[key], bool):
            raise ValidationFailed(f"{key} must be true or false", given=args[key])


def confirmed(args: JSON) -> bool:
    return args.get("confirm") is True


def _confirm(
    args: JSON,
    preview: Callable[[], object],
    act: Callable[[], object],
    what: str,
    *,
    rehearsed: bool = True,
) -> ToolResult:
    """Do it once confirmed, and before that say what it would do.

    The dry run rehearses ``act``, so what the real call would refuse is
    refused at once. ``rehearsed`` is False where the act reaches beyond the
    database, or where the preview is the service's own dry run of it; the
    preview then makes the same checks itself.
    """
    if not confirmed(args):
        found = preview()
        if rehearsed:
            rehearse(act)
        return ToolResult(
            text=f"Dry run ({what}): {json.dumps(found, default=str)}. Nothing changed. "
            "Call again with confirm=true to do it.",
            data={"dry_run": True, **(found if isinstance(found, dict) else {"result": found})},
        )
    result = act()
    return ToolResult(data=result if isinstance(result, dict) else {"result": result})


def _corners(box: list[float] | None) -> tuple[float, float, float, float] | None:
    """[x, y, w, h], as tools take boxes, to the (x1, y1, x2, y2) the click model wants."""
    if box is None:
        return None
    x, y, w, h = box
    return (x, y, x + w, y + h)


def _annotation_in(repo: ProjectRepository, items: list[JSON]) -> list[Annotation]:
    from visiofirm.schemas import AnnotationIn
    from visiofirm.services.annotating import parse

    return parse(repo, [AnnotationIn.model_validate(item) for item in items])


# ------------------------------------------------------------------------- tools
def list_projects(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.deps import project_root
    from visiofirm.db.accounts import get_account_store
    from visiofirm.db.repository import ProjectRepository

    out = []
    for record in get_account_store().projects_visible_to(ctx.user.id):
        try:
            repo = ProjectRepository.open(project_root(record.name))
            info, totals = repo.info(), repo.totals()
        except VisioFirmError:
            continue
        out.append(
            {
                "project": record.name,
                "name": info.name,
                "type": str(info.setup_type),
                "classes": repo.classes(),
                "images": totals.images,
                "annotated": totals.annotated,
                "reviewed": totals.reviewed,
                "archived": record.archived,
            }
        )
    return ToolResult(data={"projects": out})


def get_project(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import versioning

    repo = ctx.project(args)
    info, stats = repo.info(), repo.statistics()
    predicted = sum(1 for s in repo.image_statuses() if s.predicted)
    return ToolResult(
        data={
            "project": repo.folder,
            "name": info.name,
            "type": str(info.setup_type),
            "description": info.description,
            "classes": repo.classes(),
            "labeling_guide": repo.labeling_guide(),
            "images": stats.total_images,
            "annotated_images": stats.annotated_images,
            "images_with_predictions": predicted,
            "reviewed_images": stats.reviewed_images,
            "class_distribution": stats.class_distribution,
            "versions": {"head": versioning.head(repo), **versioning.counts(repo)},
        }
    )


def list_images(ctx: ToolContext, args: JSON) -> ToolResult:
    import random

    repo = ctx.project(args)
    filters = {k: args.get(k) for k in FILTERS}
    rows = (
        repo.query_images(**filters)
        if any(v is not None for v in filters.values())
        else repo.image_statuses()
    )
    rows = [r for r in rows if "#" not in r.path]
    total = len(rows)
    if args.get("random"):
        rows = random.Random(args.get("seed")).sample(rows, min(int(args["random"]), len(rows)))
    offset, limit = int(args.get("offset", 0)), min(int(args.get("limit", 50)), 500)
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


def view_image(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import versioning
    from visiofirm.services.render import render
    from visiofirm.storage import local_path

    repo = ctx.project(args)
    record = _photograph(repo, args["image"])
    image_id = record.image_id
    overlay = args.get("overlay", "both")
    ref = args.get("ref")
    if ref and ref != versioning.MAIN:
        items = versioning.annotations_at(repo, image_id, ref)
    else:
        items = (
            []
            if overlay == "none"
            else repo.annotations(
                image_id, predictions={"annotations": False, "predictions": True, "both": None}[overlay]
            )
        )
    data, transform = render(
        local_path(record.path),
        items,
        max_side=int(args.get("max_side", 1024)),
        crop=args.get("crop"),
        style=repo.info().annotation_style,
    )
    note = (
        f"{args['image']} ({record.width}x{record.height}px). Boxes are labelled '#id label [confidence]'. "
        f"Rendered at scale {transform['scale']:.3f}"
        + (
            f", cropped at offset ({transform['offset_x']:.0f},{transform['offset_y']:.0f})"
            if args.get("crop")
            else ""
        )
        + ". Coordinates in tools are always in original image pixels."
    )
    briefs = [_brief(a) for a in items]
    return ToolResult(
        text=note + "\nAnnotations: " + json.dumps(briefs),
        data={
            "image": args["image"],
            "width": record.width,
            "height": record.height,
            "annotations": briefs,
            "transform": transform,
        },
        images=[(data, "image/jpeg")],
    )


def get_annotations(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import versioning
    from visiofirm.services.annotating import etag

    repo = ctx.project(args)
    image_id = _image_id(repo, args["image"])
    ref = args.get("ref")
    if ref and ref != versioning.MAIN:
        return ToolResult(
            data={
                "ref": ref,
                "annotations": [_brief(a) for a in versioning.annotations_at(repo, image_id, ref)],
            }
        )
    annotations = repo.annotations(image_id, predictions=False)
    coverage: JSON = {}
    if repo.task.type.kind is AnnotationKind.MASK:
        from visiofirm.services import semantic

        record = repo.require_image_by_id(image_id)
        coverage = {
            "labelled_fraction": round(
                sum(semantic.coverage(annotations).values()) / (record.width * record.height), 4
            )
        }
    return ToolResult(
        data={
            "annotations": [_brief(a) for a in annotations],
            "predictions": [_brief(a) for a in repo.annotations(image_id, predictions=True)],
            **coverage,
            "reviewed": repo.is_reviewed(image_id),
            "etag": etag(repo, image_id),
        }
    )


def detect(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating
    from visiofirm.storage import local_path

    save = bool(args.get("save_as_predictions"))
    repo = ctx.project(args, write=save)
    record = _photograph(repo, args["image"])
    image_id = record.image_id
    found = _detect_on(repo, local_path(record.path), args)
    model_used = found[0].origin if found else None
    saved = 0
    if save:
        from visiofirm.actor import current as current_actor

        to_store = found
        if current_actor().kind == "agent":
            # The agent chose to keep them: credit its session, so its work can
            # be found, reviewed and undone together. The model is in the reply.
            to_store = [replace(a, origin=None) for a in found]
        saved, _ = annotating.put_predictions(
            repo,
            image_id,
            to_store,
            run_model=(model_used or "").split(":", 1)[-1] or None,
            run_parameters={
                "tool": "detect",
                "prompt": args.get("prompt"),
                "classes": args.get("classes"),
                "prompt_map": args.get("prompt_map"),
                "box_threshold": args.get("box_threshold"),
                "mode": args.get("mode", "zero-shot"),
                "model": args.get("model", "tiny"),
            },
        )
    return ToolResult(
        data={
            "image": args["image"],
            "model": model_used,
            "detections": [_brief(a) for a in found],
            "saved_as_predictions": saved,
        }
    )


def run_preannotation(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.schemas import PreannotateRequest
    from visiofirm.services.preannotate import start_preannotation

    repo = ctx.project(args, write=True)
    given = {key: args[key] for key in PreannotateRequest.model_fields if key in args}
    request = PreannotateRequest.model_validate({"box_threshold": DETECT_THRESHOLD, **given})
    job = start_preannotation(ctx.require_jobs(), repo, request, ctx.user.id)
    return ToolResult(
        data={
            "job_id": job.id,
            "state": str(job.state),
            "hint": "Call wait_job with this id; results arrive as predictions.",
        }
    )


def wait_job(ctx: ToolContext, args: JSON) -> ToolResult:
    import time

    from visiofirm.services.jobs import JobState

    jobs = ctx.require_jobs()
    deadline = time.monotonic() + min(float(args.get("timeout", 60)), 600)
    job = jobs.own(args["job_id"], ctx.user.id)
    while not JobState(job.state).is_final and time.monotonic() < deadline:
        time.sleep(0.5)
        job = jobs.get(args["job_id"])
    return ToolResult(data=job.snapshot())


def write_predictions(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    image_id = _image_id(repo, args["image"])
    items = _annotation_in(repo, args.get("predictions", []))
    saved, tag = annotating.put_predictions(
        repo,
        image_id,
        items,
        replace_existing=bool(args.get("replace", False)),
        if_match=args.get("if_match"),
        origin=args.get("origin"),
        run_id=args.get("run_id"),
        run_parameters={"tool": "write_predictions", "replace": bool(args.get("replace", False))},
    )
    return ToolResult(data={"saved": saved, "etag": tag, "image": args["image"]})


def update_annotation(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.schemas import AnnotationPatch
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    given = {key: args[key] for key in AnnotationPatch.model_fields if key in args}
    changes = AnnotationPatch.model_validate(given).model_dump(exclude_unset=True)
    if not changes:
        raise ValidationFailed("Give label, geometry or attributes to change")
    result = annotating.patch_annotation(
        repo, int(args["annotation_id"]), changes, if_match=args.get("if_match")
    )
    return ToolResult(data={"updated": _brief(result)})


def delete_annotation(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    annotation_id = int(args["annotation_id"])
    return _confirm(
        args,
        lambda: {"would_delete": _brief(repo.annotation_by_id(annotation_id))},
        lambda: {
            "deleted": _brief(
                annotating.delete_annotation(repo, annotation_id, if_match=args.get("if_match"))
            )
        },
        "delete one annotation",
    )


def _clicked(ctx: ToolContext, path: str, args: JSON) -> ClickResult:
    """What the click model finds at the points or in the box a tool was given."""
    from visiofirm.services.click_segment import SEGMENTER

    points = [tuple(p) for p in args.get("points", [])]
    labels = args.get("labels") or [1] * len(points)
    if len(labels) != len(points):
        raise ValidationFailed("Give one label per point", points=len(points), labels=len(labels))
    return SEGMENTER.click(
        path,
        f"api-{ctx.user.id}",
        points,
        labels,
        _corners(args.get("box")),
        whole_object=bool(args.get("whole_object", True)),
    )


def segment(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.domain import Annotation
    from visiofirm.schemas import MaskIn
    from visiofirm.services import annotating, semantic
    from visiofirm.services.depth import lift_object
    from visiofirm.services.preannotate import mask_to_polygon
    from visiofirm.storage import local_path

    save = args.get("save_as_prediction")
    repo = ctx.project(args, write=bool(save))
    record = _photograph(repo, args["image"])
    found = _clicked(ctx, local_path(record.path), args)
    if not found.mask.any():
        raise ValidationFailed("Nothing was found there")
    kind = repo.task.type.kind
    result: JSON = {"score": round(found.score, 3)}
    if args.get("mask"):
        result["mask"] = MaskIn.from_domain(semantic.encode(found.mask)).model_dump(mode="json")
    box3d: Box3D | None = None
    if args.get("box3d") or (save and kind is AnnotationKind.BOX3D):
        box3d = lift_object(repo, record.path, found.mask, model=args.get("model"))
        result["box3d"] = _box3d_out(box3d)
    item: Annotation | None = None
    if kind is AnnotationKind.MASK:
        # A label map takes the pixels themselves; the class is the agent's to name.
        painted = semantic.from_instances([found.mask], [save or ""], [found.score])
        if not painted:
            raise ValidationFailed("Nothing was found there")
        item = painted[0]
        result |= {"bbox": list(item.box.xywh), "pixels": item.mask.area}
    else:
        polygon = mask_to_polygon(found.mask)
        if polygon is None:
            raise ValidationFailed("Nothing was found there")
        rotated = kind is AnnotationKind.OBBOX
        bounds, rotation = _turned_box(polygon) if rotated else (polygon.bbox, 0.0)
        result["bbox"] = [round(v, 1) for v in bounds.xywh]
        if rotated:
            result["rotation"] = round(rotation, 1)
        if kind is AnnotationKind.POLYGON:
            result["polygon"] = [round(v, 1) for v in polygon.points]
            shape: JSON = {"polygon": polygon}
        else:
            shape = {"box": bounds, "rotation": rotation, "box3d": box3d}
        if save:
            item = Annotation(label=save, kind=kind, confidence=found.score, **shape)
    if save and item is not None:
        result["saved_as_prediction"], _ = annotating.put_predictions(
            repo, record.image_id, [item], replace_existing=False
        )
    return ToolResult(data=result)


def _turned_box(polygon: Polygon) -> tuple[BBox, float]:
    """The smallest rotated rectangle around an outline: the box before turning, and the turn
    in degrees, clockwise in image coordinates as the editor and the oriented models use."""
    import cv2
    import numpy as np

    (cx, cy), (width, height), angle = cv2.minAreaRect(np.array(polygon.points, np.float32).reshape(-1, 2))
    return BBox(cx - width / 2, cy - height / 2, width, height), float(angle)


def _scope(repo: ProjectRepository, args: JSON) -> JSON:
    return {
        "min_confidence": float(args.get("min_confidence", 0.0)),
        # An empty list matches nothing, as everywhere else; only a missing one means every image.
        "image_ids": None if args.get("images") is None else [_image_id(repo, f) for f in args["images"]],
        "annotation_ids": args.get("annotation_ids"),
        "origin": args.get("origin"),
        "labels": args.get("classes"),
        "run_id": args.get("run_id"),
    }


def _set_scope(repo: ProjectRepository, args: JSON) -> JSON:
    scope = _scope(repo, args)
    del scope["min_confidence"]
    scope["kind"] = args.get("kind", "all")
    if scope["annotation_ids"]:
        # Refuse ids that match nothing rather than quietly act on the rest:
        # the model then looks them up again instead of reporting work it did not do.
        found = {a.annotation_id for a in repo.annotations_matching(annotation_ids=scope["annotation_ids"])}
        missing = sorted(set(scope["annotation_ids"]) - found)
        if missing:
            raise ValidationFailed(
                "No annotation or prediction has these ids in this project", missing=missing
            )
    return scope


def _on_frames(repo: ProjectRepository, args: JSON, among: list[int] | None) -> list[int]:
    """The ids of what a video holds between ``start_frame`` and ``end_frame``, or of those given, ``among``."""
    video = repo.require_video(int(args["video_id"]))
    first, last = int(args.get("start_frame", 0)), args.get("end_frame")
    return [
        a.annotation_id
        for number, group in repo.video_annotations(video.video_id).items()
        if number >= first and (last is None or number <= int(last))
        for a in group
        if among is None or a.annotation_id in among
    ]


def delete_annotations(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    scope = _set_scope(repo, args)
    if args.get("video_id") is not None:
        scope["annotation_ids"] = _on_frames(repo, args, scope["annotation_ids"])
    elif not any(scope[k] for k in ("image_ids", "annotation_ids", "labels", "origin", "run_id")):
        raise ValidationFailed(
            "Name what to delete: images, video_id, annotation_ids, classes, origin or run_id "
            "(delete_class removes a class with all its annotations)"
        )
    return _confirm(
        args,
        lambda: annotating.delete_many(repo, dry_run=True, **scope),
        lambda: annotating.delete_many(repo, **scope),
        "delete a set of annotations",
        rehearsed=False,
    )


def relabel_annotations(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    scope = _set_scope(repo, args)
    return _confirm(
        args,
        lambda: annotating.relabel_many(repo, args["to"], dry_run=True, **scope),
        lambda: annotating.relabel_many(repo, args["to"], **scope),
        f"relabel a set of annotations as {args['to']!r}",
        rehearsed=False,
    )


def accept_predictions(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True, action="review")
    scope = {**_scope(repo, args), "video_id": args.get("video_id")}
    return _confirm(
        args,
        lambda: annotating.accept(repo, dry_run=True, **scope),
        lambda: annotating.accept(repo, **scope),
        "promote predictions to accepted annotations",
        rehearsed=False,
    )


def discard_predictions(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    scope = _scope(repo, args)
    del scope["min_confidence"]
    if args.get("max_confidence") is not None:
        scope["annotation_ids"] = [
            a.annotation_id
            for a in repo.predictions_matching(**scope)
            if (a.confidence or 0) <= args["max_confidence"]
        ]
    return _confirm(
        args,
        lambda: annotating.discard(repo, dry_run=True, **scope),
        lambda: annotating.discard(repo, **scope),
        "delete predictions",
        rehearsed=False,
    )


def flag_for_review(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    row = annotating.flag(repo, _image_id(repo, args["image"]), args["reason"], args.get("annotation_id"))
    return ToolResult(data={"flag_id": row["id"], "image": args["image"]})


def list_flags(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args)
    rows = annotating.flags(
        repo,
        open_only=not args.get("include_resolved"),
        image_id=_image_id(repo, args["image"]) if args.get("image") else None,
    )
    names = {r.image_id: Path(r.path).name for r in repo.images()}
    return ToolResult(
        data={
            "flags": [
                {
                    "id": r["id"],
                    "image": names.get(r["image_id"]),
                    "reason": r["reason"],
                    "annotation_id": r["annotation_id"],
                    "origin": r["origin"],
                    "resolved": r["resolved_at"] is not None,
                }
                for r in rows
            ]
        }
    )


def list_annotation_sets(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotation_sets

    repo = ctx.project(args)
    image_id = _image_id(repo, args["image"])
    listed = annotation_sets.list_sets(repo, image_id, ctx.user.id)
    return ToolResult(
        data={
            "blind": listed.blind,
            "sets": [
                {
                    **s.model_dump(include={"id", "owner", "status", "objects", "hidden"}),
                    "annotations": [] if s.hidden else [_brief(a) for a in repo.set_annotations(s.id)],
                }
                for s in listed.sets
            ],
        }
    )


def compare_annotations(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotation_sets

    repo = ctx.project(args)
    result = annotation_sets.comparison(
        repo,
        _image_id(repo, args["image"]),
        ctx.user.id,
        with_ai=bool(args.get("include_ai") or args.get("run_id")),
        run_id=args.get("run_id"),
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


def list_comments(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import comments

    repo = ctx.project(args)
    if args.get("image"):
        found = comments.list_for_image(_image_id(repo, args["image"]), ctx.user.id)
    else:
        found = comments.list_for_project(
            repo,
            ctx.user.id,
            unresolved=bool(args.get("unresolved")),
            mentioning_me=bool(args.get("mentions_me")),
            kind="issue" if args.get("issues") else None,
        )
    keep = {
        "id",
        "kind",
        "category",
        "image",
        "parent_id",
        "author",
        "body",
        "mentions",
        "resolved",
        "created_at",
    }
    return ToolResult(data={"comments": [c.model_dump(include=keep) for c in found]})


def add_comment(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.schemas import CommentCreate
    from visiofirm.services import comments

    repo = ctx.project(args)
    made = comments.create(
        repo,
        _image_id(repo, args["image"]),
        ctx.user.id,
        CommentCreate(
            body=args["body"],
            parent_id=args.get("parent_id"),
            kind="issue" if args.get("issue") else "comment",
            category=args.get("issue") or None,
            x=args.get("x"),
            y=args.get("y"),
        ),
    )
    return ToolResult(data={"comment_id": made.id, "mentions": made.mentions})


def add_classes(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.class_policy import check_class_change

    repo = ctx.project(args, write=True, action="admin")
    check_class_change(repo, "add", {"classes": args["classes"]})
    added = repo.add_classes(args["classes"])
    return ToolResult(data={"added": added, "classes": repo.classes()})


def rename_class(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.class_policy import check_class_change

    repo = ctx.project(args, write=True, action="admin")
    old, new = args["name"], args["new_name"]

    def preview() -> JSON:
        rehearse(lambda: repo.rename_class(old, new))
        return {"would_relabel": sum(repo.class_usage(old).values())}

    def act() -> JSON:
        check_class_change(repo, "rename", {"from": old, "to": new})
        return {"relabelled": repo.rename_class(old, new), "classes": repo.classes()}

    # The policy check stays out of the rehearsal: asking it may be how a change is requested.
    return _confirm(args, preview, act, f"rename {old} -> {new}", rehearsed=False)


def merge_classes(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating
    from visiofirm.services.class_policy import check_class_change

    repo = ctx.project(args, write=True, action="admin")

    def act() -> JSON:
        check_class_change(repo, "merge", {"sources": args["sources"], "target": args["target"]})
        return {
            "relabelled": annotating.merge_classes(repo, args["sources"], args["target"]),
            "classes": repo.classes(),
        }

    def preview() -> JSON:
        rehearse(lambda: repo.merge_classes(args["sources"], args["target"]))
        return {"would_relabel": sum(sum(repo.class_usage(s).values()) for s in args["sources"])}

    return _confirm(args, preview, act, f"merge {args['sources']} into {args['target']}", rehearsed=False)


def delete_class(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating
    from visiofirm.services.class_policy import check_class_change

    repo = ctx.project(args, write=True, action="admin")

    def act() -> JSON:
        check_class_change(repo, "delete", {"name": args["name"]})
        return {
            "deleted_annotations": annotating.delete_class(
                repo, args["name"], delete_annotations=bool(args.get("delete_annotations"))
            ),
            "classes": repo.classes(),
        }

    def preview() -> JSON:
        remove_too = bool(args.get("delete_annotations"))
        rehearse(lambda: repo.delete_class(args["name"], delete_annotations=remove_too))
        usage = repo.class_usage(args["name"])
        found: JSON = {"usage": usage, "would_remove_class": args["name"]}
        if remove_too:
            used = usage["annotations"] + usage["predictions"]
            found |= {"would_delete": used, "by_class": {args["name"]: used}}
        return found

    return _confirm(args, preview, act, f"delete class {args['name']}", rehearsed=False)


def find_similar(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.similarity import search

    repo = ctx.project(args)
    image_id = _image_id(repo, args["image"]) if args.get("image") else None
    hits = search([repo.project_id], image_id=image_id, text=args.get("text"), k=int(args.get("k", 10)))
    return ToolResult(
        data={"similar": [{"image": Path(h["path"]).name, "score": round(h["score"], 4)} for h in hits]}
    )


def build_similarity_index(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.similarity import embed_project

    repo = ctx.project(args, write=True)
    if ctx.jobs is None:
        return ToolResult(data={"embedded": embed_project(repo)})
    job = ctx.jobs.submit(
        "embed",
        f"embed:{repo.folder}",
        lambda h: {"embedded": embed_project(repo, progress=h.progress)},
        project=repo.folder,
    )
    return ToolResult(data={"job_id": job.id, "hint": "Call wait_job with this id."})


def set_labeling_guide(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import guide

    repo = ctx.project(args, write=True, action="admin")
    saved = guide.write(repo, ctx.user.id, args["guide"])
    return ToolResult(data={"saved": True, "length": len(saved.guide), "version": saved.version})


def get_preferences(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm import preferences

    return ToolResult(data=preferences.load(ctx.user.id).model_dump())


def set_preferences(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm import preferences

    changes = {k: v for k, v in args.items() if k != "reset"}
    if args.get("reset"):  # one write, so a refused change leaves them as they were
        changes = {**Preferences().model_dump(exclude={"shortcuts"}), **changes}
    return ToolResult(data=preferences.update_preferences(ctx.user.id, changes).model_dump())


def get_project_settings(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import project_settings

    return ToolResult(data=project_settings.read(ctx.project(args), ctx.user.id).model_dump(mode="json"))


def update_project_settings(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.schemas import ProjectSettingsUpdate
    from visiofirm.services import project_settings

    repo = ctx.project(args, write=True)
    changes = ProjectSettingsUpdate.model_validate({k: v for k, v in args.items() if k != "project"})
    project_settings.update(repo, ctx.user.id, changes)
    return ToolResult(data=project_settings.read(repo, ctx.user.id).model_dump(mode="json"))


def reorder_classes(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True, action="admin")
    return ToolResult(data={"classes": repo.reorder_classes(args["classes"])})


def _lifecycle(
    ctx: ToolContext,
    args: JSON,
    what: str,
    preview: JSON,
    act: Callable[[str], JSON],
    *,
    rehearsed: bool = True,
) -> ToolResult:
    """A dry run of a lifecycle change, or the change itself once confirmed (owners only)."""
    from visiofirm.services import project_settings

    repo = ctx.project(args)
    project_settings.require_owner(repo.folder, ctx.user.id)
    current = project_settings.read(repo, ctx.user.id)
    summary = {"project": current.project, "org": current.org, "visibility": current.visibility}
    return _confirm(
        args,
        lambda: {**summary, "archived": current.archived, **preview},
        lambda: act(current.project),
        what,
        rehearsed=rehearsed,
    )


def archive_project(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import project_settings

    archived = bool(args.get("archived", True))

    def act(folder: str) -> JSON:
        project_settings.set_archived(folder, ctx.user.id, archived)
        return {"project": folder, "archived": archived}

    return _lifecycle(ctx, args, "archive" if archived else "unarchive", {"would_archive": archived}, act)


def set_project_visibility(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import project_settings

    visibility = args["visibility"]

    def act(folder: str) -> JSON:
        project_settings.set_visibility(folder, ctx.user.id, visibility)
        return {"project": folder, "visibility": visibility}

    return _lifecycle(ctx, args, f"make it {visibility}", {"would_be": visibility}, act)


def transfer_project(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.schemas import ProjectTransfer
    from visiofirm.services import project_settings

    target = ProjectTransfer(org=args.get("org"), user=args.get("user"))

    def act(folder: str) -> JSON:
        org = project_settings.transfer(folder, ctx.user.id, target)
        return {"project": folder, "org": org.slug}

    return _lifecycle(ctx, args, "transfer", {"would_go_to": target.model_dump(exclude_none=True)}, act)


def delete_project(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import project_settings

    stats = ctx.project(args).statistics()

    def act(folder: str) -> JSON:
        project_settings.delete(folder, ctx.user.id)
        return {"project": folder, "deleted": True}

    preview = {
        "would_delete_images": stats.total_images,
        "annotated_images": stats.annotated_images,
        "by_class": stats.class_distribution,
    }
    # Not rehearsed: it removes the folder at once.
    return _lifecycle(ctx, args, "delete the project", preview, act, rehearsed=False)


def commit(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import versioning
    from visiofirm.services.versioning_policy import require_commit

    repo = ctx.project(args, write=True)
    branch = args.get("branch", versioning.MAIN)
    require_commit(repo, branch, ctx.user.id)
    made = versioning.commit(
        repo, args["message"], branch=branch, allow_empty=bool(args.get("allow_empty", False))
    )
    return ToolResult(data=made.as_dict())


def list_commits(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import versioning

    repo = ctx.project(args)
    refs = versioning.refs(repo)
    ref = args.get("ref") or versioning.MAIN
    branches = {versioning.MAIN, *(r.name for r in refs if r.kind == "branch")}
    return ToolResult(
        data={
            "commits": [
                c.as_dict() for c in versioning.log(repo, args.get("ref"), limit=int(args.get("limit", 20)))
            ],
            "refs": [r.as_dict() for r in refs],
            # A tag or a commit is settled; a branch may hold work no version has yet.
            "uncommitted_images": versioning.uncommitted(repo, ref) if ref in branches else None,
        }
    )


def diff_versions(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import versioning

    repo = ctx.project(args)
    start = args.get("from") or versioning.head(repo) or versioning.EMPTY_REF
    return ToolResult(
        data=versioning.diff(repo, start, args.get("to"), detail_limit=int(args.get("limit", 20)))
    )


def create_tag(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import versioning_policy

    repo = ctx.project(args, write=True)
    made = versioning_policy.create_tag(
        repo, args["name"], args.get("ref"), protected=bool(args.get("protected", False))
    )
    return ToolResult(data=made.as_dict())


def undo_my_session(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.annotating import undo_session

    if not ctx.session_id:
        raise ValidationFailed("There is no agent session to undo")
    repo = ctx.project(args, write=True)
    return _confirm(
        args,
        lambda: undo_session(repo, ctx.session_id, dry_run=True),
        lambda: undo_session(repo, ctx.session_id),
        "undo everything this session changed",
        rehearsed=False,
    )


# --------------------------------------------------------------------- video
def _spans(frames: list[int]) -> list[list[int]]:
    """Sorted frame numbers as [first, last] runs, so a 300-frame track reads as one pair."""
    runs: list[list[int]] = []
    for n in frames:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return runs


def list_videos(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    out = []
    for video in repo.videos():
        groups = repo.video_annotations(video.video_id)
        out.append(
            {
                "video_id": video.video_id,
                "name": video.name,
                "fps": video.fps,
                "frame_count": video.frame_count,
                "size": [video.width, video.height],
                "keyframes": sum(any(not a.is_prediction for a in g) for g in groups.values()),
                "tracked_frames": sum(any(a.is_prediction for a in g) for g in groups.values()),
            }
        )
    return ToolResult(data={"videos": out})


def get_video_tracks(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    video = repo.require_video(int(args["video_id"]))
    keyframes: dict[str, list[int]] = {}
    tracked: dict[tuple[str, str], list[int]] = {}
    for n, group in sorted(repo.video_annotations(video.video_id).items()):
        for label in {a.label for a in group if not a.is_prediction}:
            keyframes.setdefault(label, []).append(n)
        for key in {(a.label, a.origin or "model") for a in group if a.is_prediction}:
            tracked.setdefault(key, []).append(n)
    return ToolResult(
        data={
            "video_id": video.video_id,
            "frame_count": video.frame_count,
            "fps": video.fps,
            "keyframes": keyframes,
            "tracked": [
                {"label": label, "origin": origin, "spans": _spans(frames)}
                for (label, origin), frames in sorted(tracked.items())
            ],
        }
    )


def get_frame_annotations(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    video = repo.require_video(int(args["video_id"]))
    frame_number = int(args["frame"])
    group = repo.video_annotations(video.video_id).get(frame_number, [])
    return ToolResult(
        data={
            "frame": frame_number,
            "annotations": [_brief(a) for a in group if not a.is_prediction],
            "predictions": [_brief(a) for a in group if a.is_prediction],
        }
    )


def tracking_methods(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.inference.hub import SAM2_MODELS
    from visiofirm.tracker import OPENCV_TRACKERS, available_methods

    methods = available_methods()
    return ToolResult(
        data={
            "methods": methods,
            "opencv_trackers": list(OPENCV_TRACKERS),
            "sam_models": list(SAM2_MODELS) if "sam2" in methods else [],
        }
    )


def track_video(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm import actor
    from visiofirm.domain import Annotation
    from visiofirm.tracker import OPENCV_TRACKERS, TrackSettings, run_tracking

    repo = ctx.project(args, write=True)
    jobs = ctx.require_jobs()
    video = repo.require_video(int(args["video_id"]))
    start, end = int(args["start_frame"]), int(args["end_frame"])
    kind = args.get("kind", "shape")
    method = args.get("method", "flow" if kind == "keypoints" else "cv2")
    if end < start:
        raise ValidationFailed("end_frame must not precede start_frame", start_frame=start, end_frame=end)
    if kind == "keypoints":
        if method not in ("interpolate", "flow", "pose"):
            raise ValidationFailed("Keypoints track with interpolate, flow or pose", method=method)
    elif method in ("flow", "pose"):
        raise ValidationFailed("flow and pose track keypoints, not shapes", method=method)
    settings = TrackSettings(
        method=method,
        kind="keypoints" if kind == "keypoints" else "shape",
        tracker_type=args.get("tracker_type", "csrt"),
        use_keyframes=bool(args.get("use_keyframes", False)),
        output_type=args.get("output_type")
        or ("mask" if repo.task.type.kind is AnnotationKind.POLYGON else "bbox"),
        sam_model=args.get("sam_model", "facebook/sam2.1-hiera-tiny"),
        pose_model=args.get("pose_model", "yolo26n-pose.pt"),
        device=args.get("device", "auto"),
    )
    if settings.method == "cv2" and settings.tracker_type not in OPENCV_TRACKERS:
        raise ValidationFailed(
            "This OpenCV tracker is not available",
            tracker_type=settings.tracker_type,
            options=list(OPENCV_TRACKERS),
        )
    # Seeds are the annotations people saved on frames in the range: the agent never invents them.
    padding = int(args.get("bbox_padding_px", 0))
    keyframes = {}
    for n, group in repo.video_annotations(video.video_id).items():
        if not start <= n <= end:
            continue
        human = [a for a in group if not a.is_prediction]
        if kind == "keypoints":
            seeds = [a for a in human if a.kind is AnnotationKind.KEYPOINTS]
        else:
            seeds = [
                Annotation(
                    label=a.label,
                    kind=AnnotationKind.RECT,
                    box=a.bounds.padded(padding, bounds=(video.width, video.height)) if padding else a.bounds,
                    track_id=a.track_id,
                    attributes=a.attributes,
                )
                for a in human
                if a.bounds
            ]
        if seeds:
            keyframes[n] = seeds
    if not keyframes:
        raise ValidationFailed(
            "No saved annotation in the range to track from", start_frame=start, end_frame=end
        )
    who = actor.current()

    def work(handle: JobHandle) -> dict[str, int]:
        with actor.acting_as(who):
            outcome = run_tracking(repo, video, keyframes, end, settings, handle)
        return {"frames": outcome.frames, "stored": outcome.stored}

    job = jobs.submit("track", f"track:{repo.folder}:{video.video_id}", work, project=repo.folder)
    return ToolResult(
        data={
            "job_id": job.id,
            "state": str(job.state),
            "keyframes": sorted(keyframes),
            "hint": "Call wait_job with this id; tracked boxes arrive as predictions (get_video_tracks).",
        }
    )


def set_frame_annotations(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    video_id, frame_number = int(args["video_id"]), int(args["frame"])
    items = _annotation_in(repo, args.get("annotations", []))
    draft = bool(args.get("draft", False))
    current = repo.video_annotations(video_id).get(frame_number, [])

    def act() -> JSON:
        saved = annotating.save_frame(
            repo,
            video_id,
            frame_number,
            items,
            user_id=ctx.user.id,
            mark_reviewed=bool(args.get("mark_reviewed", True)),
            draft=draft,
        )
        return {"frame": frame_number, "saved": saved}

    return _confirm(
        args,
        lambda: {
            "frame": frame_number,
            "would_replace": [_brief(a) for a in current],
            "with": [_brief(a) for a in items],
        },
        act,
        "replace this frame's annotations and predictions",
    )


def _frame_file(repo: ProjectRepository, video_id: int, frame_number: int) -> Path:
    """One video frame as a JPEG on disk: the models read files.

    Cached under the temporary folder, so looking at a frame, detecting on it
    and segmenting it decode the video once.
    """
    from visiofirm.config import get_settings
    from visiofirm.storage import local_path
    from visiofirm.utils.video_export_utils import extract_frame_image

    video = repo.require_video(video_id)
    if not 0 <= frame_number < max(video.frame_count, 1):
        raise ValidationFailed("No such frame", frame=frame_number, frame_count=video.frame_count)
    target = get_settings().tmp_dir / "frames" / str(repo.project_id) / f"{video_id}-{frame_number}.jpg"
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        encoded = extract_frame_image(local_path(video.path), frame_number, video.width, video.height)
        target.write_bytes(encoded.getvalue())
    return target


def _detect_on(repo: ProjectRepository, path: str, args: JSON) -> list[Annotation]:
    """The detector on one picture, prompted as the ``detect`` tool documents."""
    from visiofirm.schemas import DetectRequest
    from visiofirm.services.detect import detect as run_detect
    from visiofirm.services.detect import prompting

    request = DetectRequest.model_validate({key: args[key] for key in DETECTION if key in args})
    plan = prompting(
        repo.classes(), only=request.classes, prompt_map=request.prompt_map, prompt=request.prompt
    )
    return run_detect(
        path,
        repo.task.type,
        plan,
        mode=request.mode,
        box_threshold=request.box_threshold,
        model=request.model,
        device=request.device,
    )


def class_balance(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.class_balance import class_balance as compute

    return ToolResult(data=compute(ctx.project(args)).model_dump(mode="json"))


def upload_summary(upload_id: str, user_id: int) -> JSON:
    """What an upload holds, by kind: what the model is told instead of the files themselves."""
    from visiofirm.api.v1.uploads import UploadArea
    from visiofirm.config import VALID_IMAGE_EXTENSIONS, VALID_SCENE_EXTENSIONS, VALID_VIDEO_EXTENSIONS
    from visiofirm.services.importing import ANNOTATION_SUFFIXES, ARCHIVE_SUFFIXES

    files = UploadArea.open(upload_id, user_id).files()
    kinds = {
        "images": {e.lower() for e in VALID_IMAGE_EXTENSIONS},
        "videos": VALID_VIDEO_EXTENSIONS,
        "scenes": VALID_SCENE_EXTENSIONS,
        "archives": ARCHIVE_SUFFIXES,
        "annotation_files": ANNOTATION_SUFFIXES,
    }
    counts = {k: sum(Path(f).suffix.lower() in suffixes for f in files) for k, suffixes in kinds.items()}
    return {"upload_id": upload_id, "files": len(files), **counts, "names": list(files)[:20]}


def create_project(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1.projects import create_project as create
    from visiofirm.db.accounts import get_account_store
    from visiofirm.schemas import ProjectCreate

    body = ProjectCreate.model_validate(args)
    detail = create(body, ctx.user, get_account_store(), ctx.require_jobs())
    return ToolResult(data=detail.model_dump(mode="json"))


def import_upload(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1.projects import ingest

    repo = ctx.project(args, write=True)
    result = ingest(
        repo,
        args["upload_id"],
        ctx.user.id,
        float(args.get("target_fps", 5.0)),
        up_axis=args.get("up_axis", "auto"),
        jobs=ctx.jobs,
    )
    return ToolResult(data=result.model_dump(mode="json"))


def delete_images(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1.media import images_named, remove_images

    repo = ctx.project(args, write=True)
    names: list[str] = args["images"]

    def preview() -> JSON:
        found = images_named(repo, names)
        by_class: dict[str, int] = {}
        for image in found:
            for a in repo.annotations(image.image_id, predictions=False):
                by_class[a.label] = by_class.get(a.label, 0) + 1
        return {
            "would_delete_images": len(found),
            "images": [Path(i.path).name for i in found],
            "by_class": by_class,
        }

    return _confirm(args, preview, lambda: {"deleted": remove_images(repo, names)}, "delete images")


def classify_images(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.domain import Annotation
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    if repo.task.type.kind is not AnnotationKind.CLASSIFICATION:
        raise ValidationFailed("Only an image classification task has one class per image")
    classes = set(repo.classes())
    labels: dict[str, str] = args["labels"]
    unknown = sorted(set(labels.values()) - classes)
    if unknown:
        raise ValidationFailed("Add these classes first (add_classes)", unknown=unknown)
    confidence = float(args.get("confidence", 1.0))
    from visiofirm.services import runs

    run = runs.record_write(
        repo,
        [],
        parameters={
            "tool": "classify_images",
            "classes": sorted(set(labels.values())),
            "confidence": confidence,
        },
    )
    saved = 0
    for image, label in labels.items():
        item = Annotation(label=label, kind=AnnotationKind.CLASSIFICATION, confidence=confidence)
        saved += annotating.put_predictions(repo, _image_id(repo, image), [item], run_id=run.id)[0]
    return ToolResult(data={"proposed": saved, "hint": "accept_predictions makes them the images' labels."})


def estimate_depth(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.schemas import DepthRequest
    from visiofirm.services import depth

    if bool(args.get("image")) == bool(args.get("all_images")):
        raise ValidationFailed("Give image, or all_images=true for the whole project")
    request = DepthRequest.model_validate(
        {key: args[key] for key in DepthRequest.model_fields if key in args}
    )
    if args.get("all_images"):
        job = depth.estimate_project(
            ctx.require_jobs(),
            ctx.project(args, write=True),
            model=request.model,
            device=request.device,
            refresh=request.refresh,
        )
        return ToolResult(
            data={"job_id": job.id, "state": str(job.state), "hint": "Call wait_job with this id."}
        )
    repo = ctx.project(args)
    image = repo.require_image(repo.image_path(args["image"]))
    found, record = depth.estimate_for_image(
        repo, image.path, model=request.model, device=request.device, refresh=request.refresh
    )
    camera = depth.stored_intrinsics(record)
    if args.get("hfov") is not None:
        camera = depth.intrinsics_for_image(
            repo, image.image_id, image.width, image.height, hfov_degrees=float(args["hfov"])
        )
    return ToolResult(
        data={
            "image": args["image"],
            "model": record.model,
            "depth_range_m": [round(record.min_depth, 2), round(record.max_depth, 2)],
            "camera": None
            if camera is None
            else {"fx": camera.fx, "fy": camera.fy, "cx": camera.cx, "cy": camera.cy},
        },
        images=[(depth.preview_png(found), "image/png")] if args.get("preview") else [],
    )


def lift_box3d(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.domain import Annotation
    from visiofirm.services import annotating
    from visiofirm.services.click_segment import SEGMENTER
    from visiofirm.services.depth import lift_mask, lift_object, lift_rect
    from visiofirm.storage import local_path

    save = args.get("save_as_prediction")
    repo = ctx.project(args, write=bool(save))
    if repo.task.type.kind is not AnnotationKind.BOX3D or repo.setup_type.media != "image":
        raise ValidationFailed("Lifting a box from a photograph needs a 3D Bounding Box project")
    image = repo.require_image(repo.image_path(args["image"]))
    rect = BBox.from_sequence(args["bbox"])
    how: JSON = {"model": args.get("model"), "device": args.get("device", "auto")}
    if args.get("polygon"):
        box3d = lift_mask(repo, image.path, [(float(x), float(y)) for x, y in args["polygon"]], **how)
    elif args.get("fit_to_object", True):
        # The object's own pixels, not the rectangle's corners, decide its depth and heading.
        x1, y1, x2, y2 = rect.xyxy
        found = SEGMENTER.click(local_path(image.path), f"api-{ctx.user.id}", [], [], (x1, y1, x2, y2))
        box3d = lift_object(repo, image.path, found.mask, **how)
    else:
        box3d = lift_rect(repo, image.path, rect, **how)
    result: JSON = {"bbox": list(rect.xywh), "box3d": _box3d_out(box3d)}
    if save:
        item = Annotation(
            label=save,
            kind=AnnotationKind.BOX3D,
            box=rect,
            box3d=box3d,
            confidence=float(args.get("confidence", 1.0)),
        )
        result["saved_as_prediction"] = annotating.put_predictions(
            repo, image.image_id, [item], replace_existing=False
        )[0]
    return ToolResult(data=result)


def _box3d_out(box: Box3D) -> JSON:
    return {k: round(v, 3) for k, v in box.as_values().items()}


def view_scene(ctx: ToolContext, args: JSON) -> ToolResult:
    import cv2

    from visiofirm.services import scenes

    repo = ctx.project(args)
    image, header, positions = scenes.scene_points(repo, args["image"])
    side = int(args.get("max_side", 1024))
    view = scenes.top_view(header.levelled(positions[:: max(1, len(positions) // 2_000_000)]), None, side)
    items = repo.annotations(image.image_id)
    amber, green = (0, 176, 255), (80, 200, 80)
    picture = scenes.draw_boxes(
        view,
        [
            (f"#{a.annotation_id} {a.label}", header.level_box(a.box3d), amber if a.is_prediction else green)
            for a in items
            if a.box3d is not None
        ],
    )
    encoded = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()
    briefs = [_brief(a) for a in items]
    transform = {"pixels_per_metre": view.scale, "x_at_left": view.left, "z_at_top": view.top}
    note = (
        f"{args['image']} from above, levelled on its floor and coloured by height. In this picture "
        f"x = {view.left:.2f} + column / {view.scale:.2f} and z = {view.top:.2f} - row / {view.scale:.2f} "
        f"(metres); pass [x, z] to scene_box. Boxes and [x, y, z] points are in the file's own frame. "
        f"Green boxes are annotations, amber predictions."
    )
    return ToolResult(
        text=note + "\nBoxes: " + json.dumps(briefs),
        data={
            "image": args["image"],
            "points": header.points,
            "bounds_min": list(header.bounds_min),
            "bounds_max": list(header.bounds_max),
            "transform": transform,
            "annotations": briefs,
        },
        images=[(encoded, "image/jpeg")],
    )


def _save_box(repo: ProjectRepository, image: ImageRecord, args: JSON, box: Box3D) -> JSON:
    from visiofirm.domain import Annotation
    from visiofirm.services import annotating

    result: JSON = {"box3d": _box3d_out(box)}
    if args.get("save_as_prediction"):
        item = Annotation(
            label=args["save_as_prediction"],
            kind=AnnotationKind.BOX3D,
            box3d=box,
            confidence=float(args.get("confidence", 1.0)),
        )
        result["saved_as_prediction"] = annotating.put_predictions(
            repo, image.image_id, [item], replace_existing=False
        )[0]
    return result


def scene_box(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.scene_fit import click_in_scene
    from visiofirm.services.scenes import scene_points

    repo = ctx.project(args, write=bool(args.get("save_as_prediction")))
    image, header, positions = scene_points(repo, args["image"])
    given = [float(v) for v in args["point"]]
    if len(given) == 2:
        # A point read off view_scene's levelled picture: the highest point in that column.
        x, z = given
        points = header.levelled(positions)
        column = points[np.hypot(points[:, 0] - x, points[:, 2] - z) < 0.05]
        if not len(column):
            raise ValidationFailed("No points at that x, z", x=x, z=z)
        at = np.array([x, float(column[:, 1].min()), z])
    else:
        at = header.level_point((given[0], given[1], given[2]))
    found = header.file_box(click_in_scene(header, positions, at))
    return ToolResult(data=_save_box(repo, image, args, found))


def fit_scene_box(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.scene_fit import fit_in_scene
    from visiofirm.services.scenes import scene_points

    repo = ctx.project(args, write=bool(args.get("save_as_prediction")))
    image, header, positions = scene_points(repo, args["image"])
    fitted = fit_in_scene(header, positions, header.level_box(Box3D.from_values(args["box3d"])))
    return ToolResult(data=_save_box(repo, image, args, header.file_box(fitted)))


def view_frame(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.render import render

    repo = ctx.project(args)
    video_id, frame_number = int(args["video_id"]), int(args["frame"])
    path = _frame_file(repo, video_id, frame_number)
    items = repo.video_annotations(video_id).get(frame_number, [])
    data, transform = render(
        str(path),
        items,
        max_side=int(args.get("max_side", 1024)),
        crop=args.get("crop"),
        style=repo.info().annotation_style,
    )
    briefs = [_brief(a) for a in items]
    return ToolResult(
        text=f"Frame {frame_number} of video {video_id}. Boxes are labelled '#id label [confidence]'; "
        f"rendered at scale {transform['scale']:.3f}; coordinates in tools are frame pixels.\n"
        f"Annotations: {json.dumps(briefs)}",
        data={"video_id": video_id, "frame": frame_number, "annotations": briefs, "transform": transform},
        images=[(data, "image/jpeg")],
    )


def detect_frame(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    path = _frame_file(repo, int(args["video_id"]), int(args["frame"]))
    found = _detect_on(repo, str(path), args)
    return ToolResult(
        data={
            "frame": int(args["frame"]),
            "detections": [_brief(a) for a in found],
            "hint": "Keep the right ones with set_frame_annotations, then track_video from that keyframe.",
        }
    )


def segment_frame(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.preannotate import mask_to_polygon

    repo = ctx.project(args)
    found = _clicked(ctx, str(_frame_file(repo, int(args["video_id"]), int(args["frame"]))), args)
    polygon = mask_to_polygon(found.mask)
    if polygon is None:
        raise ValidationFailed("Nothing was found there")
    return ToolResult(
        data={
            "bbox": [round(v, 1) for v in polygon.bbox.xywh],
            "segmentation": [round(v, 1) for v in polygon.points],
            "score": round(found.score, 3),
        }
    )


def set_class_style(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.schemas import AnnotationStyleConfig, ClassSchemaIn, ClassStyle
    from visiofirm.services.class_schema import set_class_schema

    repo = ctx.project(args, write=True)
    style = AnnotationStyleConfig.model_validate(repo.info().annotation_style or {})
    changes = ClassStyle.model_validate(
        {
            k: args[k]
            for k in ("stroke_color", "fill_color", "stroke_width", "fill_opacity", "render_mode")
            if k in args
        }
    )
    name = args.get("class")
    if name is not None and name not in repo.classes():
        raise NotFound("No such class", name=name, classes=repo.classes())
    data: JSON = {"class": name or "defaults"}
    if "hotkey" in args:
        if name is None:
            raise ValidationFailed("A hotkey picks one class: name it")
        # Part of the schema rather than the layout, so it takes the permission a class edit does.
        repo = ctx.project(args, write=True, action="admin")
        data["hotkey"] = set_class_schema(repo, name, ClassSchemaIn(hotkey=args["hotkey"])).hotkey
    current = style.classes.get(name, ClassStyle()) if name else style.defaults
    merged = current.model_copy(update=changes.model_dump(exclude_none=True))
    if name:
        style.classes[name] = merged
    else:
        style.defaults = merged
    repo.set_annotation_style(style.model_dump(exclude_none=True))
    return ToolResult(data={**data, "style": merged.model_dump(exclude_none=True)})


def convert_scene(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import scenes

    repo = ctx.project(args, write=True)
    image = scenes.require_scene(repo, args["image"])
    job = scenes.schedule(ctx.require_jobs(), repo, image.image_id, args.get("up_axis", "auto"))
    return ToolResult(data={"job_id": job.id, "state": str(job.state), "hint": "Call wait_job with this id."})


def set_scene_up(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import scenes

    repo = ctx.project(args, write=True)
    header = scenes.set_up(repo, scenes.require_scene(repo, args["image"]).image_id, args["up"])
    return ToolResult(data={"image": args["image"], "up_axis": header.up_axis})


def export_dataset(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1.projects import build_export
    from visiofirm.schemas import ExportRequest
    from visiofirm.services import kept_exports

    repo = ctx.project(args)
    body = ExportRequest.model_validate({k: v for k, v in args.items() if k != "project"})
    kept = kept_exports.keep(repo, lambda folder: build_export(repo, body, folder))
    return ToolResult(
        data={
            "format": body.format,
            "ref": body.ref or "main",
            "size_bytes": kept.archive.stat().st_size,
            "download_url": kept.url,
        }
    )


def list_jobs(ctx: ToolContext, args: JSON) -> ToolResult:
    jobs = ctx.require_jobs()
    return ToolResult(data={"jobs": [job.snapshot() for job in jobs.active_for(ctx.user.id)]})


def cancel_job(ctx: ToolContext, args: JSON) -> ToolResult:
    jobs = ctx.require_jobs()
    jobs.own(args["job_id"], ctx.user.id)
    jobs.cancel(args["job_id"])
    return ToolResult(data=jobs.get(args["job_id"]).snapshot())


def delete_tag(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import versioning
    from visiofirm.services.versioning_policy import require_tag_change

    repo = ctx.project(args, write=True)
    name = args["name"]

    def act() -> JSON:
        require_tag_change(repo, name)
        versioning.delete_ref(repo, name, "tag")
        return {"deleted_tag": name}

    found = next((r.as_dict() for r in versioning.refs(repo) if r.name == name and r.kind == "tag"), None)
    if found is None:
        raise NotFound("Tag not found", name=name)
    return _confirm(args, lambda: {"would_delete_tag": found}, act, f"delete tag {name}")


def resolve_flag(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    row = annotating.resolve_flag(repo, int(args["flag_id"]), args.get("resolution", ""))
    return ToolResult(data={"flag_id": row["id"], "resolved": True})


# ---------------------------------------------------------------------- catalogue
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
    "origin": {"type": "string", "description": "e.g. 'agent:*' or 'model:*'"},
}


ANNOTATION_STYLE = {
    "type": "object",
    "description": "The project's annotation layout. defaults: {render_mode: outline|fill|outline_fill, "
    "stroke_width, fill_opacity}; selected: {stroke_color, stroke_width}; preannotation: {fill_opacity}; "
    "classes: {<class>: {stroke_color '#rrggbb', fill_color, stroke_width, fill_opacity, render_mode}}. "
    "Each of the four is replaced as a whole; one left out stays.",
}

SCOPE = {
    "project": PROJECT,
    "images": {"type": "array", "items": {"type": "string"}, "description": "Only these images."},
    "annotation_ids": {"type": "array", "items": {"type": "integer"}},
    "classes": {"type": "array", "items": {"type": "string"}, "description": "Only these classes."},
    "origin": {"type": "string", "description": "Only this origin; * is a wildcard, e.g. model:*."},
    "run_id": {"type": "string", "description": "Only what this prediction run wrote (see list_runs)."},
    "task": TASK,
}
KIND = {
    "type": "string",
    "enum": ["predictions", "annotations", "all"],
    "default": "all",
    "description": "predictions (model proposals), annotations (accepted) or all.",
}

CORE_TOOLS: list[Tool] = [
    Tool("list_projects", "Projects you can open, with type, classes and progress.", _obj(), list_projects),
    Tool(
        "get_project",
        "One project: type, classes, labelling guide, progress, class distribution, versions. "
        "Read this (especially the labelling guide) before labelling.",
        _obj(["project"], project=PROJECT),
        get_project,
    ),
    Tool(
        "list_images",
        "List or sample images, filtered by status, class, confidence, box count, flags or origin.",
        _obj(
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
        "Look at an image with its annotations and predictions drawn; each box is labelled "
        "'#id label confidence'. Use crop [x,y,w,h] to zoom. Returns the picture and the list of boxes.",
        _obj(
            ["project", "image"],
            project=PROJECT,
            image=IMAGE,
            overlay={"type": "string", "enum": ["annotations", "predictions", "both", "none"]},
            crop={"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
            max_side={"type": "integer", "default": 1024},
            ref={"type": "string", "description": "Branch, tag or commit; default main."},
        ),
        view_image,
    ),
    Tool(
        "get_annotations",
        "The annotations and predictions of one image, as data (ids, labels, boxes, confidence).",
        _obj(["project", "image"], project=PROJECT, image=IMAGE, ref={"type": "string"}, task=TASK),
        get_annotations,
    ),
    Tool(
        "detect",
        "Run the open-vocabulary detector on one image now with any prompt and return the boxes. "
        "Nothing is saved unless save_as_predictions. Use it to tune prompts and thresholds before a batch run. "
        "The first call after a while loads the model and can take a minute.",
        _obj(
            ["project", "image"],
            project=PROJECT,
            image=IMAGE,
            **DETECTION,
            task=TASK,
            save_as_predictions={"type": "boolean"},
        ),
        detect,
    ),
    Tool(
        "run_preannotation",
        "Start the detector over many images in the background (all unlabelled images, "
        "or the listed ones). Results are stored as predictions. Returns a job id for wait_job.",
        _obj(
            ["project"],
            project=PROJECT,
            images={"type": "array", "items": {"type": "string"}},
            classes={"type": "array", "items": {"type": "string"}},
            prompt_map={"type": "object", "additionalProperties": {"type": "string"}},
            task=TASK,
            mode={
                "type": "string",
                "enum": ["zero-shot", "custom-model", "clip", "ocr"],
                "default": "zero-shot",
                "description": "'ocr' reads text regions on a Text Recognition (OCR) task.",
            },
            engine={
                "type": "string",
                "default": "auto",
                "description": "OCR mode: 'auto', 'rapidocr', 'doctr' or 'tesseract'.",
            },
            languages={
                "type": "array",
                "items": {"type": "string"},
                "description": "OCR mode: BCP-47 codes.",
            },
            granularity={"type": "string", "enum": ["word", "line", "block"], "default": "line"},
            box_threshold={"type": "number", "default": DETECT_THRESHOLD},
            device=DEVICE,
            segmenter={
                "type": "string",
                "default": "auto",
                "description": "Segmentation projects: the model that outlines what the detector found, one of "
                "get_server_info's models; auto is SAM 2.1 tiny.",
            },
            model={
                "type": "string",
                "default": "tiny",
                "description": "'tiny' or 'base' (Grounding DINO), a YOLO weight, or on a Semantic Segmentation "
                "project a scene model: 'upernet-convnext-tiny', 'segformer-b0-ade' or a yolo26*-sem weight.",
            },
        ),
        run_preannotation,
        scope="write",
    ),
    Tool(
        "wait_job",
        "Wait for a background job to finish (up to timeout seconds) and return its status: state, "
        "progress, counts (done of total images or frames), eta_s while it runs, and on failure an "
        "error_code ('cuda_oom' means retry with device 'cpu') and an incident id to quote.",
        _obj(["job_id"], job_id={"type": "string"}, timeout={"type": "number", "default": 60}),
        wait_job,
    ),
    Tool(
        "write_predictions",
        "Store proposed annotations on an image for a person to review (never overwrites "
        "human annotations). Prefer boxes from detect or segment over coordinates you estimate yourself.",
        _obj(
            ["project", "image", "predictions"],
            project=PROJECT,
            image=IMAGE,
            predictions={"type": "array", "items": GEOMETRY},
            task=TASK,
            replace={"type": "boolean", "description": "Drop this image's earlier predictions first."},
            if_match={
                "type": "string",
                "description": "The etag from get_annotations, to refuse stale writes.",
            },
            origin={
                "type": "string",
                "description": "What proposed them, e.g. 'model:mine'; yourself by default.",
            },
            run_id={"type": "string", "description": "Add them to this prediction run (see list_runs)."},
        ),
        write_predictions,
        scope="write",
    ),
    Tool(
        "update_annotation",
        "Relabel or move one annotation or prediction by its id.",
        _obj(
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
            box3d=GEOMETRY["properties"]["box3d"],
            confidence={"type": "number", "minimum": 0, "maximum": 1},
            track_id=GEOMETRY["properties"]["track_id"],
            text={"type": "string", "description": "OCR: the transcription."},
            reading_order={"type": "integer", "minimum": 1, "description": "OCR: 1..n in reading order."},
            text_meta={"type": "object", "description": "OCR: language, script, legibility, granularity."},
            if_match={"type": "string"},
            task=TASK,
        ),
        update_annotation,
        scope="write",
    ),
    Tool(
        "delete_annotation",
        "Delete one annotation or prediction by its id.",
        _obj(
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
        "Delete a set of annotations and/or predictions in one step: several ids on one image, "
        "every box of some classes on some images, everything from one origin. Filters combine; "
        "at least one is required. Shows what would go, per class, before anything is deleted.",
        _obj(
            ["project"],
            **SCOPE,
            kind=KIND,
            video_id={**VIDEO, "description": "Only on this video, between start_frame and end_frame."},
            start_frame=FRAME,
            end_frame=FRAME,
        ),
        delete_annotations,
        scope="write",
        destructive=True,
    ),
    Tool(
        "relabel_annotations",
        "Give a set of annotations and/or predictions another class (which must exist): some ids, "
        "one class on some images (e.g. classes=['truck'], to='bus'). Unlike rename_class, it "
        "touches only what the filters match.",
        _obj(["project", "to"], **SCOPE, kind=KIND, to={"type": "string"}),
        relabel_annotations,
        scope="write",
        destructive=True,
    ),
    Tool(
        "segment",
        "Segment the object at one or more points (x, y in image pixels) or inside a rough box "
        "[x, y, w, h] with the click model; returns a tight box (and polygon in segmentation projects, "
        "the pixel count in semantic segmentation projects; "
        "in oriented box projects the turned box that fits it best: bbox is that box before turning, about "
        "the object's centre, so it may reach past the image edge; pass bbox and rotation on unchanged). "
        "With save_as_prediction=<label> it is stored as a prediction.",
        _obj(
            ["project", "image"],
            project=PROJECT,
            image=IMAGE,
            **CLICK,
            mask={"type": "boolean", "description": "Also return the mask, as COCO's uncompressed RLE."},
            box3d={"type": "boolean", "description": "Also fit a metric 3D box to it, from the depth map."},
            model={"type": "string", "description": "box3d: the depth model; the cached map's by default."},
            save_as_prediction={"type": "string", "description": "Class label to store the result under."},
        ),
        segment,
    ),
    Tool(
        "accept_predictions",
        "Promote predictions to accepted annotations (all above min_confidence, or only "
        "some images / ids / classes / one origin, run or video). A review action: prefer leaving this to a person.",
        _obj(["project"], **SCOPE, video_id=VIDEO, min_confidence={"type": "number", "default": 0.0}),
        accept_predictions,
        scope="write",
        destructive=True,
    ),
    Tool(
        "discard_predictions",
        "Delete (reject) predictions: some images, ids, classes, an origin, a run, or below a confidence.",
        _obj(["project"], **SCOPE, max_confidence={"type": "number"}),
        discard_predictions,
        scope="write",
        destructive=True,
    ),
    Tool(
        "flag_for_review",
        "Ask a person to look at an image or one annotation, with a reason. Use this "
        "instead of guessing when unsure.",
        _obj(
            ["project", "image", "reason"],
            project=PROJECT,
            image=IMAGE,
            reason={"type": "string"},
            annotation_id={"type": "integer"},
        ),
        flag_for_review,
        scope="write",
    ),
    Tool(
        "list_flags",
        "Open review flags in a project.",
        _obj(["project"], project=PROJECT, image=IMAGE, include_resolved={"type": "boolean"}),
        list_flags,
    ),
    Tool(
        "list_annotation_sets",
        "The people who annotated an image on their own, each pass's state and objects. In blind "
        "mode a pass stays hidden from you until you submit your own.",
        _obj(["project", "image"], project=PROJECT, image=IMAGE),
        list_annotation_sets,
    ),
    Tool(
        "compare_annotations",
        "Match the submitted passes of an image object by object (IoU >= 0.5): each object agreed, "
        "a label conflict, or missing from someone's pass, with the image's agreement (mean pairwise F1).",
        _obj(
            ["project", "image"],
            project=PROJECT,
            image=IMAGE,
            include_ai={"type": "boolean", "description": "Count the predictions as one more participant."},
            run_id={
                "type": "string",
                "description": "Count only this prediction run as the model (see list_runs).",
            },
        ),
        compare_annotations,
    ),
    Tool(
        "list_comments",
        "Comments on one image, or across the project: only unresolved ones, only those that "
        "@mention you, or only the issues.",
        _obj(
            ["project"],
            project=PROJECT,
            image=IMAGE,
            unresolved={"type": "boolean"},
            mentions_me={"type": "boolean"},
            issues={"type": "boolean"},
        ),
        list_comments,
    ),
    Tool(
        "add_comment",
        "Comment on an image, or reply in a thread with parent_id; @username asks a member. issue: "
        "file it as an issue under that category; x and y pin it to a point, in pixels.",
        _obj(
            ["project", "image", "body"],
            project=PROJECT,
            image=IMAGE,
            body={"type": "string"},
            parent_id={"type": "integer"},
            issue={"type": "string", "enum": list(get_args(IssueCategory))},
            x={"type": "number"},
            y={"type": "number"},
        ),
        add_comment,
        scope="write",
    ),
    Tool(
        "add_classes",
        "Add classes to a project (to its first task, or to 'task').",
        _obj(
            ["project", "classes"],
            project=PROJECT,
            classes={"type": "array", "items": {"type": "string"}},
            task=TASK,
        ),
        add_classes,
        scope="write",
    ),
    Tool(
        "rename_class",
        "Rename a class and relabel everything carrying it.",
        _obj(
            ["project", "name", "new_name"],
            project=PROJECT,
            name={"type": "string"},
            new_name={"type": "string"},
            task=TASK,
        ),
        rename_class,
        scope="write",
        destructive=True,
    ),
    Tool(
        "merge_classes",
        "Fold some classes into one (e.g. van -> car) across all annotations.",
        _obj(
            ["project", "sources", "target"],
            project=PROJECT,
            sources={"type": "array", "items": {"type": "string"}},
            target={"type": "string"},
            task=TASK,
        ),
        merge_classes,
        scope="write",
        destructive=True,
    ),
    Tool(
        "delete_class",
        "Delete a class (and, with delete_annotations, its annotations).",
        _obj(
            ["project", "name"],
            project=PROJECT,
            name={"type": "string"},
            delete_annotations={"type": "boolean"},
            task=TASK,
        ),
        delete_class,
        scope="write",
        destructive=True,
    ),
    Tool(
        "find_similar",
        "Images similar to an example image, or matching a text description. Needs the "
        "similarity index (build_similarity_index).",
        _obj(
            ["project"],
            project=PROJECT,
            image=IMAGE,
            text={"type": "string"},
            k={"type": "integer", "default": 10},
        ),
        find_similar,
    ),
    Tool(
        "build_similarity_index",
        "Compute CLIP embeddings for the project's images (background job).",
        _obj(["project"], project=PROJECT),
        build_similarity_index,
        scope="write",
    ),
    Tool(
        "set_labeling_guide",
        "Replace the project's labelling guide (class definitions, edge cases).",
        _obj(["project", "guide"], project=PROJECT, guide={"type": "string"}),
        set_labeling_guide,
        scope="write",
    ),
    Tool(
        "get_preferences",
        "Your preferences in the editor: opacity, line thickness, labels, handles, zoom, autosave, and your own "
        "shortcuts by action id.",
        _obj(),
        get_preferences,
    ),
    Tool(
        "set_preferences",
        "Change some of your preferences; the others stay. Opacity and thickness scale each "
        "project's annotation layout (1 = as the project sets it). shortcuts replaces all of your own keys, so "
        "send back the ones get_preferences shows with your change. reset puts every one except shortcuts back "
        "to its default first.",
        _obj(**Preferences.model_json_schema()["properties"], reset={"type": "boolean"}),
        set_preferences,
        scope="write",
    ),
    Tool(
        "get_project_settings",
        "A project's settings: display name, description, guide, classes, annotation layout, "
        "pre-annotation defaults, organisation, visibility and whether it is archived.",
        _obj(["project"], project=PROJECT),
        get_project_settings,
    ),
    Tool(
        "update_project_settings",
        "Change some of a project's settings; what is left out stays.",
        _obj(
            ["project"],
            project=PROJECT,
            name={"type": "string", "description": "Display name; the folder (URL) never changes."},
            description={"type": "string"},
            labeling_guide={"type": "string"},
            annotation_style=ANNOTATION_STYLE,
            preannotation={
                "type": "object",
                "properties": {
                    "box_threshold": {"type": "number", "minimum": 0.05, "maximum": 0.95},
                    "review_threshold": {"type": "number", "minimum": 0, "maximum": 1},
                },
                "additionalProperties": False,
            },
            annotators={
                "type": "object",
                "description": "{blind}: whether annotators see others' sets before submitting their own.",
            },
            workflow={
                "type": "object",
                "description": "How work is handed out and reviewed: {overlap, review: off|all|sample, "
                "review_sample, self_review, skip, skip_comment, reject, task_limit}; get_project_settings "
                "has the current one, and what is left out stays.",
            },
        ),
        update_project_settings,
        scope="write",
    ),
    Tool(
        "reorder_classes",
        "Put a project's classes in a new order (every class, once); it numbers them in a YOLO export.",
        _obj(
            ["project", "classes"],
            project=PROJECT,
            classes={"type": "array", "items": {"type": "string"}},
            task=TASK,
        ),
        reorder_classes,
        scope="write",
    ),
    Tool(
        "archive_project",
        "Archive a project (read-only, hidden from the dashboard) or, with archived=false, unarchive it. "
        "Owners only.",
        _obj(["project"], project=PROJECT, archived={"type": "boolean", "default": True}),
        archive_project,
        scope="write",
        destructive=True,
    ),
    Tool(
        "set_project_visibility",
        "Who sees a project in its organisation: 'organisation' (every member) or 'private' "
        "(its creator and the organisation's owners). Owners only.",
        _obj(
            ["project", "visibility"],
            project=PROJECT,
            visibility={"type": "string", "enum": ["organisation", "private"]},
        ),
        set_project_visibility,
        scope="write",
        destructive=True,
    ),
    Tool(
        "transfer_project",
        "Hand a project to an organisation you own (org: its slug) or to a person's personal "
        "workspace (user: username or email). Give exactly one. Owners only.",
        _obj(["project"], project=PROJECT, org={"type": "string"}, user={"type": "string"}),
        transfer_project,
        scope="write",
        destructive=True,
    ),
    Tool(
        "delete_project",
        "Delete a project with its images, annotations and versions, for good. Owners only.",
        _obj(["project"], project=PROJECT),
        delete_project,
        scope="write",
        destructive=True,
    ),
    Tool(
        "commit",
        "Snapshot the current annotations as a dataset version.",
        _obj(
            ["project", "message"],
            project=PROJECT,
            message={"type": "string"},
            branch={"type": "string"},
            allow_empty={"type": "boolean", "description": "Commit even when nothing changed."},
        ),
        commit,
        scope="write",
    ),
    Tool(
        "list_commits",
        "Dataset version history, branches and tags, and how many images changed since the last version.",
        _obj(["project"], project=PROJECT, ref={"type": "string"}, limit={"type": "integer"}),
        list_commits,
    ),
    Tool(
        "diff_versions",
        "What changed between two versions (default: last commit vs now): boxes added, "
        "removed, relabelled, moved.",
        _obj(
            ["project"],
            project=PROJECT,
            **{"from": {"type": "string"}, "to": {"type": "string"}},
            limit={"type": "integer"},
        ),
        diff_versions,
    ),
    Tool(
        "create_tag",
        "Name a version (e.g. v3-train) so it can be exported reproducibly.",
        _obj(
            ["project", "name"],
            project=PROJECT,
            name={"type": "string"},
            ref={"type": "string"},
            protected={
                "type": "boolean",
                "description": "Nobody can move or delete it; refused where the server has no protected tags.",
            },
        ),
        create_tag,
        scope="write",
    ),
    Tool(
        "undo_my_session",
        "Restore every image this agent session changed in a project.",
        _obj(["project"], project=PROJECT),
        undo_my_session,
        scope="write",
        destructive=True,
    ),
    Tool(
        "list_videos",
        "The videos of a video project: id, fps, frame count, size, and how many frames carry "
        "keyframes (boxes a person drew) and tracked boxes.",
        _obj(["project"], project=PROJECT),
        list_videos,
    ),
    Tool(
        "get_video_tracks",
        "A video's tracks at a glance: per class, the keyframe frame numbers, and the frame spans "
        "[first, last] holding tracked predictions with their origin (tracker:interpolate, tracker:csrt, tracker:sam2...).",
        _obj(["project", "video_id"], project=PROJECT, video_id=VIDEO, task=TASK),
        get_video_tracks,
    ),
    Tool(
        "get_frame_annotations",
        "The boxes on one frame of a video: annotations (keyframes) and predictions (tracked), with ids.",
        _obj(["project", "video_id", "frame"], project=PROJECT, video_id=VIDEO, frame=FRAME, task=TASK),
        get_frame_annotations,
    ),
    Tool(
        "list_tracking_methods",
        "Tracking methods this server can run: interpolate, cv2 with its OpenCV tracker types, sam2 with its models.",
        _obj(),
        tracking_methods,
    ),
    Tool(
        "track_video",
        "Track objects through a video from the annotations people saved (keyframes) between start_frame "
        "and end_frame. kind shape: method interpolate blends boxes between keyframes; cv2 runs an OpenCV "
        "tracker; sam2 follows masks with SAM 2.1. kind keypoints: interpolate blends joints per point; "
        "flow follows each joint with Lucas-Kanade optical flow, snapping to keyframes; pose runs a YOLO-pose "
        "model and associates detections by OKS. Results replace the tracked labels' predictions in the range; "
        "returns a job id for wait_job.",
        _obj(
            ["project", "video_id", "start_frame", "end_frame"],
            project=PROJECT,
            video_id=VIDEO,
            start_frame=FRAME,
            end_frame=FRAME,
            kind={
                "type": "string",
                "enum": ["shape", "keypoints"],
                "default": "shape",
                "description": "keypoints tracks skeleton joints instead of boxes.",
            },
            method={
                "type": "string",
                "enum": ["interpolate", "cv2", "sam2", "flow", "pose"],
                "description": "shape: cv2, interpolate or sam2 (default cv2); keypoints: interpolate, flow or pose (default flow).",
            },
            tracker_type={"type": "string", "default": "csrt", "description": "See list_tracking_methods."},
            use_keyframes={"type": "boolean", "default": False},
            sam_model={"type": "string", "default": "facebook/sam2.1-hiera-tiny"},
            pose_model={"type": "string", "default": "yolo26n-pose.pt"},
            device=DEVICE,
            output_type={
                "type": "string",
                "enum": ["bbox", "mask"],
                "description": "Store boxes, or with sam2 outlines; the project's kind by default.",
            },
            bbox_padding_px={
                "type": "integer",
                "minimum": 0,
                "description": "Grow each keyframe's box by this before tracking.",
            },
        ),
        track_video,
        scope="write",
    ),
    Tool(
        "set_frame_annotations",
        "Correct one frame of a video: replace its annotations with these (it becomes a keyframe) and drop "
        "its predictions. Prefer boxes from get_frame_annotations, moved, over coordinates you estimate.",
        _obj(
            ["project", "video_id", "frame", "annotations"],
            project=PROJECT,
            video_id=VIDEO,
            frame=FRAME,
            annotations={"type": "array", "items": GEOMETRY},
            task=TASK,
            mark_reviewed={"type": "boolean", "default": True},
            draft={
                "type": "boolean",
                "description": "Work in progress: items with a confidence stay predictions, and the frame is "
                "not marked reviewed. Predictions you leave out are dropped.",
            },
        ),
        set_frame_annotations,
        scope="write",
        destructive=True,
    ),
    Tool(
        "class_balance",
        "Is the dataset balanced? Per class: accepted annotations, images (frames for video) carrying it, "
        "pending predictions, share, size spread (COCO small/medium/large), and for video frames and tracks; "
        "then the imbalance ratio (largest/smallest class), the under-represented classes, objects per image, "
        "unlabelled images, and suggested next steps. Use it to answer questions about the label distribution. "
        "In a project of several tasks it is one task's: the first, or the one named.",
        _obj(["project"], project=PROJECT, task=TASK),
        class_balance,
    ),
    Tool(
        "create_project",
        "Create a project. With upload_id (from files the user attached in the chat) its images, videos, "
        "zip archives and COCO/YOLO annotation files are imported. Video setup types take videos; 3D Scene "
        "takes point clouds and meshes (PLY, PCD, LAS/LAZ, OBJ, GLB, glTF, STL), converted in the background.",
        _obj(
            ["setup_type"],
            name={"type": "string", "description": "Project name; one is made up when omitted."},
            setup_type={
                "type": "string",
                "enum": [str(t) for t in SetupType],
                "description": "A preset, with classes; or Multi-task, with tasks.",
            },
            classes={"type": "array", "items": {"type": "string"}, "minItems": 1},
            tasks={
                "type": "array",
                "description": "Multi-task only: [{key, type, name, classes}], type from list_annotation_types.",
                "items": {"type": "object"},
            },
            description={"type": "string"},
            upload_id=UPLOAD,
            target_fps={"type": "number", "default": 5, "description": "Video: frames sampled per second."},
            up_axis=UP_AXIS,
            org={"type": "string", "description": "Organisation slug; your personal workspace by default."},
            ocr_language={
                "type": "string",
                "description": "OCR projects: the default language of their text, BCP-47 (en, fr, ja).",
            },
        ),
        create_project,
        scope="write",
    ),
    Tool(
        "import_upload",
        "Add the files of an upload (attached in the chat) to an existing project: images or videos, "
        "archives, and annotation files, which are attached to their images.",
        _obj(
            ["project", "upload_id"],
            project=PROJECT,
            upload_id=UPLOAD,
            target_fps={"type": "number"},
            up_axis=UP_AXIS,
        ),
        import_upload,
        scope="write",
    ),
    Tool(
        "delete_images",
        "Delete images from a project, with every annotation on them, for good.",
        _obj(["project", "images"], project=PROJECT, images={"type": "array", "items": IMAGE, "minItems": 1}),
        delete_images,
        scope="write",
        destructive=True,
    ),
    Tool(
        "classify_images",
        'Classification projects: propose a class per image, e.g. {"img1.jpg": "cat"}. Stored as '
        "predictions replacing earlier ones; accept_predictions makes them the labels. For a model's opinion "
        "first, detect on a classification project runs CLIP.",
        _obj(
            ["project", "labels"],
            project=PROJECT,
            labels={"type": "object", "additionalProperties": {"type": "string"}},
            confidence={"type": "number", "minimum": 0, "maximum": 1, "default": 1},
        ),
        classify_images,
        scope="write",
    ),
    Tool(
        "estimate_depth",
        "3D projects: estimate (or read the cached) depth map of an image: the depth range in metres and "
        "the camera. lift_box3d needs it and computes it when missing; the first call loads the model. With "
        "all_images instead of image, every image without a depth map is estimated in the background.",
        _obj(
            ["project"],
            project=PROJECT,
            image=IMAGE,
            all_images={
                "type": "boolean",
                "description": "The whole project; returns a job id for wait_job.",
            },
            model={"type": "string", "description": "One of get_server_info's depth_models."},
            refresh={"type": "boolean", "description": "Estimate again even where a depth map is cached."},
            device=DEVICE,
            hfov={
                "type": "number",
                "minimum": 10,
                "maximum": 170,
                "description": "The lens's horizontal field of view in degrees, when you know it: the camera "
                "is worked out from it.",
            },
            preview={"type": "boolean", "description": "Also return the depth map as a picture."},
        ),
        estimate_depth,
    ),
    Tool(
        "lift_box3d",
        "3D projects: stand a metric 3D box in a 2D box [x, y, w, h] (take it from detect). With "
        "fit_to_object the object is segmented inside the box first, so the 3D box follows its shape and "
        "heading. With save_as_prediction=<label> it is stored as a prediction.",
        _obj(
            ["project", "image", "bbox"],
            project=PROJECT,
            image=IMAGE,
            bbox={"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
            fit_to_object={"type": "boolean", "default": True},
            polygon={
                "type": "array",
                "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
                "minItems": 3,
                "description": "The object's outline [[x, y], ...], used instead of segmenting it.",
            },
            model={"type": "string", "description": "Depth model; the cached map's by default."},
            device=DEVICE,
            save_as_prediction={"type": "string", "description": "Class label to store the box under."},
            confidence={"type": "number", "minimum": 0, "maximum": 1},
        ),
        lift_box3d,
    ),
    Tool(
        "view_scene",
        "3D Scene projects: look at a point cloud or mesh from above, coloured by height, with each box's "
        "footprint drawn and labelled '#id label', levelled on its floor. The reply says how pixels map to "
        "x and z in metres, for scene_box; boxes stay in the file's own frame.",
        _obj(
            ["project", "image"],
            project=PROJECT,
            image={"type": "string", "description": "Scene filename within the project."},
            max_side={"type": "integer", "default": 1024},
        ),
        view_scene,
    ),
    Tool(
        "convert_scene",
        "3D Scene projects: convert a scene's file again, when its conversion failed or never ran. Boxes "
        "stay: they are in the file's own frame. Returns a job id for wait_job.",
        _obj(
            ["project", "image"],
            project=PROJECT,
            image={"type": "string", "description": "Scene filename within the project."},
            up_axis=UP_AXIS,
        ),
        convert_scene,
        scope="write",
    ),
    Tool(
        "set_scene_up",
        "3D Scene projects: level a scene's view on another up, when it lies on its side or upside down. Only "
        "the view turns: points and boxes keep their coordinates.",
        _obj(
            ["project", "image", "up"],
            project=PROJECT,
            image={"type": "string", "description": "Scene filename within the project."},
            up={
                "type": "string",
                "enum": [*get_args(UpAxis), "flip"],
                "description": "A file axis, auto to read it off the scan again, or flip to turn it over.",
            },
        ),
        set_scene_up,
        scope="write",
    ),
    Tool(
        "scene_box",
        "3D Scene projects: one click. Give a point on an object -- [x, y, z] in the file's frame, or [x, z] "
        "read off view_scene, which takes the highest point there -- and get the box fitted round it: the floor or "
        "table under it is set aside and the points joined to it are boxed. With save_as_prediction=<label> "
        "it is stored as a prediction.",
        _obj(
            ["project", "image", "point"],
            project=PROJECT,
            image={"type": "string"},
            point={"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 3},
            save_as_prediction={"type": "string", "description": "Class label to store the box under."},
            confidence={"type": "number", "minimum": 0, "maximum": 1},
        ),
        scene_box,
    ),
    Tool(
        "fit_scene_box",
        "3D Scene projects: shrink or grow a box3d to the points inside it (and a little beyond), keeping its "
        "orientation. Use it to tighten a box before saving it.",
        _obj(
            ["project", "image", "box3d"],
            project=PROJECT,
            image={"type": "string"},
            box3d={"type": "object", "description": "{cx, cy, cz, length, width, height, yaw, pitch, roll}"},
            save_as_prediction={"type": "string"},
            confidence={"type": "number", "minimum": 0, "maximum": 1},
        ),
        fit_scene_box,
    ),
    Tool(
        "view_frame",
        "Look at one frame of a video with its boxes and masks drawn, labelled '#id label confidence'.",
        _obj(
            ["project", "video_id", "frame"],
            project=PROJECT,
            video_id=VIDEO,
            frame=FRAME,
            crop={"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
            max_side={"type": "integer", "default": 1024},
        ),
        view_frame,
    ),
    Tool(
        "detect_frame",
        "Run the open-vocabulary detector on one video frame (same prompts as detect); nothing is saved. "
        "Save the right detections as that frame's keyframe with set_frame_annotations, then track_video.",
        _obj(
            ["project", "video_id", "frame"],
            project=PROJECT,
            video_id=VIDEO,
            frame=FRAME,
            **DETECTION,
            task=TASK,
        ),
        detect_frame,
    ),
    Tool(
        "segment_frame",
        "Segment the object at points or inside a box [x, y, w, h] on one video frame; returns its mask as a "
        "polygon ('segmentation') and bounds. Nothing is saved: pass it to set_frame_annotations.",
        _obj(
            ["project", "video_id", "frame"],
            project=PROJECT,
            video_id=VIDEO,
            frame=FRAME,
            **CLICK,
        ),
        segment_frame,
    ),
    Tool(
        "set_class_style",
        "Change how one class (or, without class, every class by default) is drawn in the editor: "
        "stroke_color and fill_color '#rrggbb', stroke_width, fill_opacity 0-1, render_mode; and the hotkey that "
        "picks a class. Other settings stay.",
        _obj(
            ["project"],
            project=PROJECT,
            **{"class": {"type": "string", "description": "Class name; omit for the defaults."}},
            stroke_color={"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
            fill_color={"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
            stroke_width={"type": "number", "minimum": 0},
            fill_opacity={"type": "number", "minimum": 0, "maximum": 1},
            render_mode={"type": "string", "enum": ["outline", "fill", "outline_fill"]},
            hotkey=CLASS_HOTKEY,
        ),
        set_class_style,
        scope="write",
    ),
    Tool(
        "export_dataset",
        "Export the dataset and return a download link: in a format of its type (YOLO, COCO, PASCAL_VOC, CSV, "
        "MASK, KITTI_3D, NUSCENES...; list_annotation_types has each type's), in one format per task, or as "
        "VISIOFIRM_JSONL or VISIOFIRM_PARQUET with every task, item field, event, column and metadata. "
        'split_ratios e.g. {"train": 80, "val": 20} with split_choices ["train", "val"].',
        _obj(
            ["project"],
            project=PROJECT,
            format={"type": "string", "description": "Every task's format; or give tasks."},
            tasks={
                "type": "object",
                "additionalProperties": {"type": "string"},
                "description": "Task key to its format, to export only those tasks.",
            },
            ref={
                "type": "string",
                "description": "A tag, branch or commit; main's current state by default.",
            },
            images={"type": "array", "items": {"type": "string"}},
            videos={"type": "array", "items": {"type": "string"}, "description": "Only these videos."},
            split_choices={"type": "array", "items": {"type": "string"}},
            split_ratios={"type": "object", "additionalProperties": {"type": "number"}},
            extract_frames={
                "type": "boolean",
                "description": "Video: include the annotated frames as images.",
            },
            semantic={
                "type": "boolean",
                "description": "MASK_SEQUENCE: pixels hold the class instead of the object.",
            },
        ),
        export_dataset,
        aliases=("export",),
    ),
    Tool("list_jobs", "Your background jobs still running or queued.", _obj(), list_jobs),
    Tool(
        "cancel_job",
        "Cancel one of your background jobs.",
        _obj(["job_id"], job_id={"type": "string"}),
        cancel_job,
        scope="write",
    ),
    Tool(
        "delete_tag",
        "Delete a version tag (the commit stays).",
        _obj(["project", "name"], project=PROJECT, name={"type": "string"}),
        delete_tag,
        scope="write",
        destructive=True,
    ),
    Tool(
        "resolve_flag",
        "Close a review flag once its question is answered.",
        _obj(
            ["project", "flag_id"],
            project=PROJECT,
            flag_id={"type": "integer"},
            resolution={"type": "string"},
        ),
        resolve_flag,
        scope="write",
    ),
]


def _every_tool(ctx: ToolContext | None) -> list[Tool]:
    from visiofirm.agent.admin_tools import ADMIN_TOOLS
    from visiofirm.agent.tools_analytics import ANALYTICS_TOOLS
    from visiofirm.agent.tools_final import FINAL_TOOLS
    from visiofirm.agent.tools_incidents import INCIDENT_TOOLS
    from visiofirm.agent.tools_model import MODEL_TOOLS
    from visiofirm.agent.tools_ocr import OCR_TOOLS
    from visiofirm.agent.tools_orgs import ORG_TOOLS
    from visiofirm.agent.tools_schema import SCHEMA_TOOLS
    from visiofirm.agent.tools_server import SERVER_TOOLS
    from visiofirm.agent.tools_tasks import TASK_TOOLS
    from visiofirm.agent.tools_w5 import W5_TOOLS
    from visiofirm.agent.tools_w5v import W5V_TOOLS
    from visiofirm.agent.tools_webhooks import WEBHOOK_TOOLS
    from visiofirm.agent.tools_workflow import WORKFLOW_TOOLS
    from visiofirm.plugins import feature_enabled, registry

    tools = [
        *CORE_TOOLS,
        *TASK_TOOLS,
        *W5_TOOLS,
        *OCR_TOOLS,
        *W5V_TOOLS,
        *SCHEMA_TOOLS,
        *MODEL_TOOLS,
        *WORKFLOW_TOOLS,
        *ANALYTICS_TOOLS,
        *ADMIN_TOOLS,
        *INCIDENT_TOOLS,
        *WEBHOOK_TOOLS,
        *FINAL_TOOLS,
        *ORG_TOOLS,
        *SERVER_TOOLS,
    ]
    for provider in registry.tool_providers:
        try:
            tools.extend(provider(ctx))
        except Exception:  # noqa: BLE001 - a broken provider must not hide the core tools
            logger.exception("Tool provider failed")
    return [t for t in tools if t.feature is None or feature_enabled(t.feature)]


def catalogue(ctx: ToolContext | None = None) -> list[Tool]:
    """Every tool available to this caller: the core set, plus plugin tools.

    Administrator tools are listed only to a caller who may use them.
    """
    from visiofirm.admin import may_administer

    administers = ctx is not None and may_administer(ctx.user.id)
    return [t for t in _every_tool(ctx) if administers or not t.admin]


def find(name: str, ctx: ToolContext | None = None) -> Tool:
    """A tool by name, listed or not: an unlisted admin tool is refused with its reason when called."""
    for tool in _every_tool(ctx):
        if name == tool.name or name in tool.aliases:
            return tool
    raise NotFound("No such tool", tool=name)


def policy_for(ctx: ToolContext, tool: Tool) -> str:
    """allow | approve | deny, from plugins; by default asks before destructive tools."""
    from visiofirm.plugins import registry

    for rule in registry.tool_policies:
        verdict = rule(ctx, tool.name)
        if verdict:
            return verdict
    return "approve" if tool.destructive else "allow"


def _file_incident(ctx: ToolContext, name: str, exc: Exception) -> str:
    from visiofirm.observability.incidents import Where, record_exception

    where = Where(user_id=ctx.user.id, context={"tool": name, "agent_session": ctx.session_id})
    return record_exception("agent", exc, culprit=f"tool {name}", where=where)


def call(ctx: ToolContext, name: str, args: JSON, *, approved: bool = False) -> ToolResult:
    """Run one tool as the context's user, turning domain errors into tool errors.

    ``approved`` is the chat's "the user said yes": it stands in for
    ``confirm: true`` on destructive tools.
    """
    from visiofirm import actor, events

    tool = find(name, ctx)
    args = dict(args or {})
    if approved and tool.destructive:
        args["confirm"] = True
    who = actor.current()
    if tool.scope == "write" and not who.allows("write"):
        return ToolResult(text="This token is read-only.", is_error=True)
    if policy_for(ctx, tool) == "deny":
        return ToolResult(text=f"Policy does not allow agents to use {name}.", is_error=True)
    try:
        check_flags(tool, args)
        if tool.admin:
            from visiofirm.admin import require_admin

            require_admin(ctx.user.id)
        result = tool.handler(ctx, args)
    except VisioFirmError as exc:
        result = ToolResult(
            text=f"{exc.detail} {json.dumps(exc.context, default=str) if exc.context else ''}".strip(),
            is_error=True,
        )
    except (KeyError, TypeError, ValueError) as exc:
        result = ToolResult(text=f"Bad arguments for {name}: {exc}", is_error=True)
    except Exception as exc:  # noqa: BLE001 - filed as an incident; the agent gets its id
        logger.exception("tool %s failed", name)
        incident = _file_incident(ctx, name, exc)
        result = ToolResult(
            text=f"{name} failed on an unexpected error (incident {incident}). "
            "The administrator can see it under Incidents.",
            is_error=True,
        )
    events.emit(
        "agent.tool_called",
        target=name,
        arguments={k: v for k, v in args.items() if k not in ("annotations", "predictions")},
        is_error=result.is_error,
        session=ctx.session_id,
    )
    return result
