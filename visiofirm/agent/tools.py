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
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_args

import numpy as np

from visiofirm.domain import BBox, Box3D, SetupType, UpAxis
from visiofirm.errors import NotFound, ValidationFailed, VisioFirmError
from visiofirm.schemas import Preferences

if TYPE_CHECKING:
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.domain import Annotation, ImageRecord, Polygon
    from visiofirm.models.user import User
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
        return repo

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


GEOMETRY = {
    "type": "object",
    "description": "One annotation: label plus bbox [x, y, width, height] in image pixels, "
    "or segmentation [x1, y1, x2, y2, ...] for polygons. Semantic Segmentation projects take mask "
    "(COCO RLE); paint them with segment(save_as_prediction=...) instead of writing RLE.",
    "properties": {
        "label": {"type": "string"},
        "bbox": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
        "segmentation": {"type": "array", "items": {"type": "number"}},
        "rotation": {"type": "number"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "mask": {
            "type": "object",
            "description": "Semantic Segmentation: the class's pixels as COCO's uncompressed RLE, "
            "{size: [height, width], counts: [...]}, down the columns, unlabelled run first.",
        },
        "box3d": {
            "type": "object",
            "description": "3D projects: {cx, cy, cz, length, width, height, yaw, pitch, roll} in metres "
            "and radians: in a 3D Bounding Box project the camera frame (+x right, +y down, +z forward), in "
            "a 3D Scene project the scene file's own frame. Get one from lift_box3d or scene_box rather than "
            "estimating it.",
        },
    },
    "required": ["label"],
}


# ----------------------------------------------------------------------- helpers
def _image_id(repo: ProjectRepository, filename: str) -> int:
    record = repo.image_by_path(str((repo.images_dir / Path(filename).name).resolve()))
    if record is None:
        raise NotFound("Image not found in project", image=filename)
    return record.image_id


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
    return out


def _confirm(args: JSON, preview: Callable[[], object], act: Callable[[], object], what: str) -> ToolResult:
    if not args.get("confirm"):
        found = preview()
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


def _annotation_in(items: list[JSON], setup_type: SetupType) -> list[Annotation]:
    from visiofirm.schemas import AnnotationIn

    return [AnnotationIn.model_validate(item).to_domain(setup_type) for item in items]


# ------------------------------------------------------------------------- tools
def list_projects(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.deps import project_root
    from visiofirm.db.accounts import get_account_store
    from visiofirm.db.repository import ProjectRepository

    out = []
    for record in get_account_store().projects_visible_to(ctx.user.id):
        try:
            repo = ProjectRepository.open(project_root(record.name))
            info, stats = repo.info(), repo.statistics()
        except VisioFirmError:
            continue
        out.append(
            {
                "project": record.name,
                "name": info.name,
                "type": str(info.setup_type),
                "classes": repo.classes(),
                "images": stats.total_images,
                "annotated": stats.annotated_images,
                "reviewed": stats.reviewed_images,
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
    if repo.setup_type.is_semantic:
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
    saved = 0
    if save:
        from dataclasses import replace

        from visiofirm.actor import current as current_actor

        to_store = found
        if current_actor().kind == "agent":
            # The agent chose to keep them: credit its session, so its work can
            # be found, reviewed and undone together. The model is in the reply.
            to_store = [replace(a, origin=None) for a in found]
        saved, _ = annotating.put_predictions(repo, image_id, to_store)
    model_used = found[0].origin if found else None
    return ToolResult(
        data={
            "image": args["image"],
            "model": model_used,
            "detections": [_brief(a) for a in found],
            "saved_as_predictions": saved,
        }
    )


def run_preannotation(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm import actor
    from visiofirm.schemas import PreannotateRequest
    from visiofirm.services.preannotate import run_preannotation as run

    repo = ctx.project(args, write=True)
    jobs = ctx.require_jobs()
    request = PreannotateRequest(
        model=args.get("model", "tiny"),
        box_threshold=float(args.get("box_threshold", 0.25)),
        images=args.get("images"),
        classes=args.get("classes"),
        prompt_map=args.get("prompt_map"),
    )
    who = actor.current()

    def work(handle: JobHandle) -> object:
        with actor.acting_as(who):
            return run(repo, request, handle)

    job = jobs.submit(
        "preannotate",
        f"preannotate:{repo.folder}",
        work,
        payload={"project": repo.folder, "request": request.model_dump(mode="json")},
    )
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
    job = jobs.get(args["job_id"])
    while not JobState(job.state).is_final and time.monotonic() < deadline:
        time.sleep(0.5)
        job = jobs.get(args["job_id"])
    return ToolResult(data=job.snapshot())


def write_predictions(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    image_id = _image_id(repo, args["image"])
    items = _annotation_in(args.get("predictions", []), repo.setup_type)
    saved, tag = annotating.put_predictions(
        repo,
        image_id,
        items,
        replace_existing=bool(args.get("replace", False)),
        if_match=args.get("if_match"),
    )
    return ToolResult(data={"saved": saved, "etag": tag, "image": args["image"]})


def update_annotation(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    changes = {k: args[k] for k in ("label", "bbox", "rotation", "segmentation") if k in args}
    if not changes:
        raise ValidationFailed("Give label and/or bbox to change")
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
        lambda: {"deleted": _brief(annotating.delete_annotation(repo, annotation_id))},
        "delete one annotation",
    )


def segment(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.domain import Annotation, AnnotationKind
    from visiofirm.services import annotating
    from visiofirm.services.click_segment import SEGMENTER
    from visiofirm.services.preannotate import mask_to_polygon
    from visiofirm.storage import local_path

    save = args.get("save_as_prediction")
    repo = ctx.project(args, write=bool(save))
    record = _photograph(repo, args["image"])
    image_id = record.image_id
    points = [tuple(p) for p in args.get("points", [])]
    labels = args.get("labels") or [1] * len(points)
    found = SEGMENTER.click(
        local_path(record.path),
        f"api-{ctx.user.id}",
        points,
        labels,
        _corners(args.get("box")),
        whole_object=True,
    )
    if repo.setup_type.is_semantic:
        from visiofirm.services import semantic

        # A label map takes the pixels themselves; the class is the agent's to name.
        painted = semantic.from_instances([found.mask], [save or ""], [found.score])
        if not painted:
            raise ValidationFailed("Nothing was found there")
        painted_out: JSON = {
            "bbox": list(painted[0].box.xywh),
            "pixels": painted[0].mask.area,
            "score": round(found.score, 3),
        }
        if save:
            painted_out["saved_as_prediction"], _ = annotating.put_predictions(
                repo, image_id, painted, replace_existing=False
            )
        return ToolResult(data=painted_out)
    polygon = mask_to_polygon(found.mask)
    if polygon is None:
        raise ValidationFailed("Nothing was found there")
    bounds, rotation = _turned_box(polygon) if repo.setup_type.is_rotated else (polygon.bbox, 0.0)
    kind = repo.setup_type.kind
    is_polygon = kind is AnnotationKind.POLYGON
    result: JSON = {"bbox": [round(v, 1) for v in bounds.xywh], "score": round(found.score, 3)}
    if is_polygon:
        result["polygon"] = [round(v, 1) for v in polygon.points]
    if repo.setup_type.is_rotated:
        result["rotation"] = round(rotation, 1)
    if save:
        item = (
            Annotation(label=save, kind=kind, polygon=polygon, confidence=found.score)
            if is_polygon
            else Annotation(label=save, kind=kind, box=bounds, rotation=rotation, confidence=found.score)
        )
        saved, _ = annotating.put_predictions(repo, image_id, [item], replace_existing=False)
        result["saved_as_prediction"] = saved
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
        "image_ids": [_image_id(repo, f) for f in args["images"]] if args.get("images") else None,
        "annotation_ids": args.get("annotation_ids"),
        "origin": args.get("origin"),
        "labels": args.get("classes"),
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


def delete_annotations(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    scope = _set_scope(repo, args)
    if not any(scope[k] for k in ("image_ids", "annotation_ids", "labels", "origin")):
        raise ValidationFailed(
            "Name what to delete: images, annotation_ids, classes or origin "
            "(delete_class removes a class with all its annotations)"
        )
    return _confirm(
        args,
        lambda: annotating.delete_many(repo, dry_run=True, **scope),
        lambda: annotating.delete_many(repo, **scope),
        "delete a set of annotations",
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
    )


def accept_predictions(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True, action="review")
    scope = _scope(repo, args)
    return _confirm(
        args,
        lambda: annotating.accept(repo, dry_run=True, **scope),
        lambda: annotating.accept(repo, **scope),
        "promote predictions to accepted annotations",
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
    )


def flag_for_review(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    row = annotating.flag(repo, _image_id(repo, args["image"]), args["reason"], args.get("annotation_id"))
    return ToolResult(data={"flag_id": row["id"], "image": args["image"]})


def list_flags(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import annotating

    repo = ctx.project(args)
    rows = annotating.flags(repo, open_only=not args.get("include_resolved"))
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

    def act() -> JSON:
        check_class_change(repo, "rename", {"from": old, "to": new})
        return {"relabelled": repo.rename_class(old, new), "classes": repo.classes()}

    return _confirm(
        args, lambda: {"would_relabel": sum(repo.class_usage(old).values())}, act, f"rename {old} -> {new}"
    )


def merge_classes(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.class_policy import check_class_change

    repo = ctx.project(args, write=True, action="admin")

    def act() -> JSON:
        check_class_change(repo, "merge", {"sources": args["sources"], "target": args["target"]})
        return {"relabelled": repo.merge_classes(args["sources"], args["target"]), "classes": repo.classes()}

    return _confirm(
        args,
        lambda: {
            "would_relabel": sum(
                sum(repo.class_usage(s).values()) for s in args["sources"] if s in repo.classes()
            )
        },
        act,
        f"merge {args['sources']} into {args['target']}",
    )


def delete_class(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.class_policy import check_class_change

    repo = ctx.project(args, write=True, action="admin")

    def act() -> JSON:
        check_class_change(repo, "delete", {"name": args["name"]})
        return {
            "deleted_annotations": repo.delete_class(
                args["name"], delete_annotations=bool(args.get("delete_annotations"))
            ),
            "classes": repo.classes(),
        }

    def preview() -> JSON:
        usage = repo.class_usage(args["name"])
        used = usage["annotations"] + usage["predictions"]
        found: JSON = {"usage": usage, "would_remove_class": args["name"]}
        if args.get("delete_annotations"):
            found |= {"would_delete": used, "by_class": {args["name"]: used}}
        elif used:
            found["blocked"] = f"still used by {used} annotations; delete_annotations=true removes them too"
        return found

    return _confirm(args, preview, act, f"delete class {args['name']}")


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
        "embed", f"embed:{repo.folder}", lambda h: {"embedded": embed_project(repo, progress=h.progress)}
    )
    return ToolResult(data={"job_id": job.id, "hint": "Call wait_job with this id."})


def set_labeling_guide(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm import events

    repo = ctx.project(args, write=True, action="admin")
    repo.set_labeling_guide(args["guide"])
    events.emit("guide.updated", project_id=repo.project_id, length=len(args["guide"]), body=args["guide"])
    return ToolResult(data={"saved": True, "length": len(args["guide"])})


def get_preferences(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm import preferences

    return ToolResult(data=preferences.load(ctx.user.id).model_dump())


def set_preferences(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm import preferences

    return ToolResult(data=preferences.update_preferences(ctx.user.id, args).model_dump())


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
    ctx: ToolContext, args: JSON, what: str, preview: JSON, act: Callable[[str], JSON]
) -> ToolResult:
    """A dry run of a lifecycle change, or the change itself once confirmed (owners only)."""
    from visiofirm.services import project_settings

    current = project_settings.read(ctx.project(args), ctx.user.id)
    summary = {"project": current.project, "org": current.org, "visibility": current.visibility}
    return _confirm(
        args, lambda: {**summary, "archived": current.archived, **preview}, lambda: act(current.project), what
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
    return _lifecycle(ctx, args, "delete the project", preview, act)


def commit(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import versioning

    repo = ctx.project(args, write=True)
    branch = args.get("branch", versioning.MAIN)
    if branch != versioning.MAIN:
        from visiofirm.services.versioning_policy import require_branch_write

        require_branch_write(repo, branch)
    return ToolResult(data=versioning.commit(repo, args["message"], branch=branch).as_dict())


def list_commits(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import versioning

    repo = ctx.project(args)
    return ToolResult(
        data={
            "commits": [
                c.as_dict() for c in versioning.log(repo, args.get("ref"), limit=int(args.get("limit", 20)))
            ],
            "refs": [r.as_dict() for r in versioning.refs(repo)],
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
    from visiofirm.services import versioning

    repo = ctx.project(args, write=True)
    return ToolResult(data=versioning.create_tag(repo, args["name"], args.get("ref")).as_dict())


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
    from visiofirm.domain import Annotation, AnnotationKind
    from visiofirm.tracker import OPENCV_TRACKERS, TrackSettings, run_tracking

    repo = ctx.project(args, write=True)
    jobs = ctx.require_jobs()
    video = repo.require_video(int(args["video_id"]))
    start, end = int(args["start_frame"]), int(args["end_frame"])
    if end < start:
        raise ValidationFailed("end_frame must not precede start_frame", start_frame=start, end_frame=end)
    settings = TrackSettings(
        method=args.get("method", "cv2"),
        tracker_type=args.get("tracker_type", "csrt"),
        use_keyframes=bool(args.get("use_keyframes", False)),
        output_type="mask" if repo.setup_type is SetupType.VIDEO_SEGMENTATION else "bbox",
        sam_model=args.get("sam_model", "facebook/sam2.1-hiera-tiny"),
        device=args.get("device", "auto"),
    )
    if settings.method == "cv2" and settings.tracker_type not in OPENCV_TRACKERS:
        raise ValidationFailed(
            "This OpenCV tracker is not available",
            tracker_type=settings.tracker_type,
            options=list(OPENCV_TRACKERS),
        )
    # Seeds are the boxes people saved on frames in the range: the agent never invents them.
    keyframes = {
        n: [
            Annotation(label=a.label, kind=AnnotationKind.RECT, box=a.bounds)
            for a in group
            if not a.is_prediction and a.bounds
        ]
        for n, group in repo.video_annotations(video.video_id).items()
        if start <= n <= end and any(not a.is_prediction for a in group)
    }
    if not keyframes:
        raise ValidationFailed(
            "No saved annotation in the range to track from", start_frame=start, end_frame=end
        )
    who = actor.current()

    def work(handle: JobHandle) -> dict[str, int]:
        with actor.acting_as(who):
            outcome = run_tracking(repo, video, keyframes, end, settings, handle)
        return {"frames": outcome.frames, "stored": outcome.stored}

    job = jobs.submit("track", f"track:{repo.folder}:{video.video_id}", work)
    return ToolResult(
        data={
            "job_id": job.id,
            "state": str(job.state),
            "keyframes": sorted(keyframes),
            "hint": "Call wait_job with this id; tracked boxes arrive as predictions (get_video_tracks).",
        }
    )


def set_frame_annotations(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True)
    video = repo.require_video(int(args["video_id"]))
    frame_number = int(args["frame"])
    items = _annotation_in(args.get("annotations", []), repo.setup_type)
    current = repo.video_annotations(video.video_id).get(frame_number, [])

    def act() -> JSON:
        image_id = repo.frame_image_id(video.video_id, frame_number)
        return {
            "frame": frame_number,
            "saved": repo.replace_annotations(image_id, items, user_id=ctx.user.id),
        }

    return _confirm(
        args,
        lambda: {
            "frame": frame_number,
            "would_replace": [_brief(a) for a in current],
            "with": [_brief(a) for a in items],
        },
        act,
        "replace this frame's annotations and drop its predictions",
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
    from visiofirm.services.detect import detect as run_detect
    from visiofirm.services.detect import prompting

    plan = prompting(
        repo.classes(), only=args.get("classes"), prompt_map=args.get("prompt_map"), prompt=args.get("prompt")
    )
    return run_detect(
        path,
        repo.setup_type,
        plan,
        box_threshold=float(args.get("box_threshold", 0.25)),
        model=args.get("model", "tiny"),
    )


def class_balance(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services.class_balance import class_balance as compute

    return ToolResult(data=compute(ctx.project(args)).model_dump(mode="json"))


def upload_summary(upload_id: str) -> JSON:
    """What an upload holds, by kind: what the model is told instead of the files themselves."""
    from visiofirm.api.v1.uploads import UploadArea
    from visiofirm.config import VALID_IMAGE_EXTENSIONS, VALID_SCENE_EXTENSIONS, VALID_VIDEO_EXTENSIONS
    from visiofirm.services.importing import ANNOTATION_SUFFIXES, ARCHIVE_SUFFIXES

    files = UploadArea.open(upload_id).files()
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
    from visiofirm.domain import Annotation, AnnotationKind
    from visiofirm.services import annotating

    repo = ctx.project(args, write=True)
    if repo.setup_type is not SetupType.CLASSIFICATION:
        raise ValidationFailed("Only a Classification project has one class per image")
    classes = set(repo.classes())
    labels: dict[str, str] = args["labels"]
    unknown = sorted(set(labels.values()) - classes)
    if unknown:
        raise ValidationFailed("Add these classes first (add_classes)", unknown=unknown)
    confidence = float(args.get("confidence", 1.0))
    saved = 0
    for image, label in labels.items():
        item = Annotation(label=label, kind=AnnotationKind.CLASSIFICATION, confidence=confidence)
        saved += annotating.put_predictions(repo, _image_id(repo, image), [item])[0]
    return ToolResult(data={"proposed": saved, "hint": "accept_predictions makes them the images' labels."})


def estimate_depth(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.inference.depth import DEFAULT_MODEL
    from visiofirm.services.depth import estimate_for_image, stored_intrinsics

    repo = ctx.project(args)
    image = repo.require_image(repo.image_path(args["image"]))
    _, record = estimate_for_image(repo, image.path, model=args.get("model") or DEFAULT_MODEL)
    camera = stored_intrinsics(record)
    return ToolResult(
        data={
            "image": args["image"],
            "model": record.model,
            "depth_range_m": [round(record.min_depth, 2), round(record.max_depth, 2)],
            "camera": None
            if camera is None
            else {"fx": camera.fx, "fy": camera.fy, "cx": camera.cx, "cy": camera.cy},
        }
    )


def lift_box3d(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.domain import Annotation, AnnotationKind
    from visiofirm.services import annotating
    from visiofirm.services.click_segment import SEGMENTER
    from visiofirm.services.depth import lift_object, lift_rect
    from visiofirm.storage import local_path

    save = args.get("save_as_prediction")
    repo = ctx.project(args, write=bool(save))
    if repo.setup_type is not SetupType.BOUNDING_BOX_3D:
        raise ValidationFailed("Lifting a box from a photograph needs a 3D Bounding Box project")
    image = repo.require_image(repo.image_path(args["image"]))
    rect = BBox.from_sequence(args["bbox"])
    if args.get("fit_to_object", True):
        # The object's own pixels, not the rectangle's corners, decide its depth and heading.
        x1, y1, x2, y2 = rect.xyxy
        found = SEGMENTER.click(local_path(image.path), f"api-{ctx.user.id}", [], [], (x1, y1, x2, y2))
        box3d = lift_object(repo, image.path, found.mask)
    else:
        box3d = lift_rect(repo, image.path, rect)
    result: JSON = {"bbox": list(rect.xywh), "box3d": {k: round(v, 3) for k, v in box3d.as_values().items()}}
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
    from visiofirm.domain import Annotation, AnnotationKind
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
    from visiofirm.services.click_segment import SEGMENTER
    from visiofirm.services.preannotate import mask_to_polygon

    repo = ctx.project(args)
    path = _frame_file(repo, int(args["video_id"]), int(args["frame"]))
    points = [tuple(p) for p in args.get("points", [])]
    found = SEGMENTER.click(
        str(path),
        f"api-{ctx.user.id}",
        points,
        args.get("labels") or [1] * len(points),
        _corners(args.get("box")),
        whole_object=True,
    )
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
    from visiofirm.schemas import AnnotationStyleConfig, ClassStyle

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
    current = style.classes.get(name, ClassStyle()) if name else style.defaults
    merged = current.model_copy(update=changes.model_dump(exclude_none=True))
    if name:
        style.classes[name] = merged
    else:
        style.defaults = merged
    repo.set_annotation_style(style.model_dump(exclude_none=True))
    return ToolResult(data={"class": name or "defaults", "style": merged.model_dump(exclude_none=True)})


def export_dataset(ctx: ToolContext, args: JSON) -> ToolResult:
    import shutil
    import uuid
    from urllib.parse import quote

    from visiofirm.api.v1.projects import build_export, kept_exports
    from visiofirm.schemas import ExportRequest

    repo = ctx.project(args)
    body = ExportRequest.model_validate({k: v for k, v in args.items() if k != "project"})
    # One kept export per project: a new one replaces the last, so they never pile up.
    shutil.rmtree(kept_exports() / repo.folder, ignore_errors=True)
    token = uuid.uuid4().hex
    directory = kept_exports() / repo.folder / token
    directory.mkdir(parents=True)
    archive = build_export(repo, body, directory)
    return ToolResult(
        data={
            "format": body.format,
            "ref": body.ref or "main",
            "size_bytes": archive.stat().st_size,
            "download_url": f"/api/v1/projects/{quote(repo.folder)}/exports/{token}/{quote(archive.name)}",
        }
    )


def list_jobs(ctx: ToolContext, args: JSON) -> ToolResult:
    jobs = ctx.require_jobs()
    return ToolResult(data={"jobs": [j.snapshot() for j in jobs.active() if j.owner_id == ctx.user.id]})


def cancel_job(ctx: ToolContext, args: JSON) -> ToolResult:
    jobs = ctx.require_jobs()
    if jobs.get(args["job_id"]).owner_id != ctx.user.id:
        raise NotFound("Job not found", job_id=args["job_id"])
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
    "Send the whole layout: it replaces the saved one.",
}

SCOPE = {
    "project": PROJECT,
    "images": {"type": "array", "items": {"type": "string"}, "description": "Only these images."},
    "annotation_ids": {"type": "array", "items": {"type": "integer"}},
    "classes": {"type": "array", "items": {"type": "string"}, "description": "Only these classes."},
    "origin": {"type": "string"},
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
        _obj(["project", "image"], project=PROJECT, image=IMAGE, ref={"type": "string"}),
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
            prompt={
                "type": "string",
                "description": "Phrases separated by commas or ' . ', e.g. 'red car, traffic cone'. Overrides classes; "
                "each phrase is labelled with the project class it names ('red car' -> car).",
            },
            classes={"type": "array", "items": {"type": "string"}},
            prompt_map={
                "type": "object",
                "additionalProperties": {"type": "string"},
                "description": 'Phrase per class, e.g. {"worker": "person wearing a hard hat"}',
            },
            box_threshold={"type": "number", "default": 0.25},
            model={"type": "string", "default": "tiny"},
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
            box_threshold={"type": "number", "default": 0.25},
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
        "Wait for a background job to finish (up to timeout seconds) and return its status.",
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
            replace={"type": "boolean", "description": "Drop this image's earlier predictions first."},
            if_match={
                "type": "string",
                "description": "The etag from get_annotations, to refuse stale writes.",
            },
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
            if_match={"type": "string"},
        ),
        update_annotation,
        scope="write",
    ),
    Tool(
        "delete_annotation",
        "Delete one annotation or prediction by its id.",
        _obj(["project", "annotation_id"], project=PROJECT, annotation_id={"type": "integer"}),
        delete_annotation,
        scope="write",
        destructive=True,
    ),
    Tool(
        "delete_annotations",
        "Delete a set of annotations and/or predictions in one step: several ids on one image, "
        "every box of some classes on some images, everything from one origin. Filters combine; "
        "at least one is required. Shows what would go, per class, before anything is deleted.",
        _obj(["project"], **SCOPE, kind=KIND),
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
            points={"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
            labels={"type": "array", "items": {"type": "integer"}, "description": "1 include, 0 exclude"},
            box={"type": "array", "items": {"type": "number"}},
            save_as_prediction={"type": "string", "description": "Class label to store the result under."},
        ),
        segment,
    ),
    Tool(
        "accept_predictions",
        "Promote predictions to accepted annotations (all above min_confidence, or only "
        "some images / ids / classes / one origin). A review action: prefer leaving this to a person.",
        _obj(["project"], **SCOPE, min_confidence={"type": "number", "default": 0.0}),
        accept_predictions,
        scope="write",
        destructive=True,
    ),
    Tool(
        "discard_predictions",
        "Delete (reject) predictions: some images, ids, classes, an origin, or below a confidence.",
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
        _obj(["project"], project=PROJECT, include_resolved={"type": "boolean"}),
        list_flags,
    ),
    Tool(
        "add_classes",
        "Add classes to a project.",
        _obj(["project", "classes"], project=PROJECT, classes={"type": "array", "items": {"type": "string"}}),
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
        "Your display preferences in the editor: opacity, line thickness, labels, handles, zoom, autosave.",
        _obj(),
        get_preferences,
    ),
    Tool(
        "set_preferences",
        "Change some of your display preferences; the others stay. Opacity and thickness scale each "
        "project's annotation layout (1 = as the project sets it).",
        _obj(**Preferences.model_json_schema()["properties"]),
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
        ),
        update_project_settings,
        scope="write",
    ),
    Tool(
        "reorder_classes",
        "Put a project's classes in a new order (every class, once); it numbers them in a YOLO export.",
        _obj(["project", "classes"], project=PROJECT, classes={"type": "array", "items": {"type": "string"}}),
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
        _obj(["project", "message"], project=PROJECT, message={"type": "string"}, branch={"type": "string"}),
        commit,
        scope="write",
    ),
    Tool(
        "list_commits",
        "Dataset version history, branches and tags.",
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
        _obj(["project", "name"], project=PROJECT, name={"type": "string"}, ref={"type": "string"}),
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
        _obj(["project", "video_id"], project=PROJECT, video_id=VIDEO),
        get_video_tracks,
    ),
    Tool(
        "get_frame_annotations",
        "The boxes on one frame of a video: annotations (keyframes) and predictions (tracked), with ids.",
        _obj(["project", "video_id", "frame"], project=PROJECT, video_id=VIDEO, frame=FRAME),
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
        "Track objects through a video from the boxes people saved (keyframes) between start_frame and end_frame. "
        "method interpolate: linear boxes between consecutive keyframes (needs two). cv2: an OpenCV tracker "
        "follows the first keyframe's boxes; use_keyframes restarts it on every later keyframe. sam2: SAM 2.1 "
        "follows the objects from the earliest keyframe, prompted again on every keyframe. Results replace the tracked labels' predictions in the range; returns a job id for wait_job.",
        _obj(
            ["project", "video_id", "start_frame", "end_frame"],
            project=PROJECT,
            video_id=VIDEO,
            start_frame=FRAME,
            end_frame=FRAME,
            method={"type": "string", "enum": ["interpolate", "cv2", "sam2"], "default": "cv2"},
            tracker_type={"type": "string", "default": "csrt", "description": "See list_tracking_methods."},
            use_keyframes={"type": "boolean", "default": False},
            sam_model={"type": "string", "default": "facebook/sam2.1-hiera-tiny"},
            device={"type": "string", "enum": ["auto", "cuda", "cpu"], "default": "auto"},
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
        "unlabelled images, and suggested next steps. Use it to answer questions about the label distribution.",
        _obj(["project"], project=PROJECT),
        class_balance,
    ),
    Tool(
        "create_project",
        "Create a project. With upload_id (from files the user attached in the chat) its images, videos, "
        "zip archives and COCO/YOLO annotation files are imported. Video setup types take videos; 3D Scene "
        "takes point clouds and meshes (PLY, PCD, LAS/LAZ, OBJ, GLB, glTF, STL), converted in the background.",
        _obj(
            ["setup_type", "classes"],
            name={"type": "string", "description": "Project name; one is made up when omitted."},
            setup_type={"type": "string", "enum": [str(t) for t in SetupType]},
            classes={"type": "array", "items": {"type": "string"}, "minItems": 1},
            description={"type": "string"},
            upload_id=UPLOAD,
            target_fps={"type": "number", "default": 5, "description": "Video: frames sampled per second."},
            up_axis=UP_AXIS,
            org={"type": "string", "description": "Organisation slug; your personal workspace by default."},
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
        "the camera. lift_box3d needs it and computes it when missing; the first call loads the model.",
        _obj(["project", "image"], project=PROJECT, image=IMAGE, model={"type": "string"}),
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
            prompt={"type": "string"},
            classes={"type": "array", "items": {"type": "string"}},
            prompt_map={"type": "object", "additionalProperties": {"type": "string"}},
            box_threshold={"type": "number", "default": 0.25},
            model={"type": "string", "default": "tiny"},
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
            points={"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
            labels={"type": "array", "items": {"type": "integer"}, "description": "1 include, 0 exclude"},
            box={"type": "array", "items": {"type": "number"}},
        ),
        segment_frame,
    ),
    Tool(
        "set_class_style",
        "Change how one class (or, without class, every class by default) is drawn in the editor: "
        "stroke_color and fill_color '#rrggbb', stroke_width, fill_opacity 0-1, render_mode. Other settings stay.",
        _obj(
            ["project"],
            project=PROJECT,
            **{"class": {"type": "string", "description": "Class name; omit for the defaults."}},
            stroke_color={"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
            fill_color={"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
            stroke_width={"type": "number", "minimum": 0},
            fill_opacity={"type": "number", "minimum": 0, "maximum": 1},
            render_mode={"type": "string", "enum": ["outline", "fill", "outline_fill"]},
        ),
        set_class_style,
        scope="write",
    ),
    Tool(
        "export_dataset",
        "Export the dataset as a zip and return a download link: YOLO, COCO, PASCAL_VOC, CSV, MASK "
        "(segmentation), KITTI_3D or NUSCENES (3D). ref exports a tag, branch or commit; split_ratios "
        'e.g. {"train": 80, "val": 20} with split_choices ["train", "val"].',
        _obj(
            ["project", "format"],
            project=PROJECT,
            format={
                "type": "string",
                "enum": ["YOLO", "COCO", "PASCAL_VOC", "CSV", "MASK", "KITTI_3D", "NUSCENES"],
            },
            ref={"type": "string"},
            images={"type": "array", "items": {"type": "string"}},
            split_choices={"type": "array", "items": {"type": "string"}},
            split_ratios={"type": "object", "additionalProperties": {"type": "number"}},
            extract_frames={
                "type": "boolean",
                "description": "Video: include the annotated frames as images.",
            },
        ),
        export_dataset,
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
    from visiofirm.plugins import feature_enabled, registry

    tools = [*CORE_TOOLS, *ADMIN_TOOLS]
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
        if tool.name == name:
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
    events.emit(
        "agent.tool_called",
        target=name,
        arguments={k: v for k, v in args.items() if k != "predictions"},
        is_error=result.is_error,
        session=ctx.session_id,
    )
    return result
