"""The click model on one image."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from visiofirm.agent.tools.answers import box3d_out, photograph
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import CLICK, IMAGE, PROJECT, parameters
from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D
from visiofirm.errors import ValidationFailed

if TYPE_CHECKING:
    from visiofirm.domain import Polygon
    from visiofirm.services.click_segment import ClickResult


_POINTS = TypeAdapter[list[tuple[float, float]]](list[tuple[float, float]])


def _corners(box: list[float] | None) -> tuple[float, float, float, float] | None:
    """[x, y, w, h], as tools take boxes, to the (x1, y1, x2, y2) the click model wants."""
    if box is None:
        return None
    x, y, w, h = box
    return (x, y, x + w, y + h)


def clicked(ctx: ToolContext, path: str, args: Arguments) -> ClickResult:
    """What the click model finds at the points or in the box a tool was given."""
    from visiofirm.services.click_segment import SEGMENTER

    points = args.maybe("points", _POINTS) or []
    labels = args.maybe_integers("labels") or [1] * len(points)
    if len(labels) != len(points):
        raise ValidationFailed("Give one label per point", points=len(points), labels=len(labels))
    return SEGMENTER.click(
        path,
        f"api-{ctx.user.id}",
        points,
        labels,
        _corners(args.maybe_numbers("box")),
        whole_object=args.flag("whole_object", True),
    )


def segment(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.schemas.annotations import MaskIn
    from visiofirm.services import semantic
    from visiofirm.services.annotating import proposals
    from visiofirm.services.depth.lifting import lift_object
    from visiofirm.storage import local_path

    save = args.maybe_text("save_as_prediction")
    repo = ctx.project(args, write=bool(save))
    record = photograph(repo, args.text("image"))
    found = clicked(ctx, local_path(record.path), args)
    if not found.mask.any():
        raise ValidationFailed("Nothing was found there")
    kind = repo.tasks.current().type.kind
    result: JSON = {"score": round(found.score, 3)}
    if args.flag("mask"):
        result["mask"] = MaskIn.from_domain(semantic.encode(found.mask)).model_dump(mode="json")
    box3d: Box3D | None = None
    if args.flag("box3d") or (save and kind is AnnotationKind.BOX3D):
        box3d = lift_object(repo, record.path, found.mask, model=args.maybe_text("model"))
        result["box3d"] = box3d_out(box3d)
    item: Annotation | None = None
    if kind is AnnotationKind.MASK:
        # A label map takes the pixels themselves; the class is the agent's to name.
        item, described = _painted(found, save or "")
    else:
        outline = _outlined(found, kind)
        item = outline.item(save, kind, found.score, box3d) if save else None
        described = outline.described(kind)
    result |= described
    if save and item is not None:
        result["saved_as_prediction"], _ = proposals.put_predictions(
            repo, record.image_id, [item], replace_existing=False
        )
    return ToolResult(data=result)


def _painted(found: ClickResult, label: str) -> tuple[Annotation, JSON]:
    from visiofirm.services import semantic

    painted = semantic.from_instances([found.mask], [label], [found.score])
    if not painted or painted[0].bounds is None or painted[0].mask is None:
        raise ValidationFailed("Nothing was found there")
    return painted[0], {"bbox": list(painted[0].bounds.xywh), "pixels": painted[0].mask.area}


@dataclass(frozen=True, slots=True)
class _Outline:
    """What was found, as an outline and as the box around it, turned in a project of oriented boxes."""

    polygon: Polygon
    box: BBox
    rotation: float

    def described(self, kind: AnnotationKind) -> JSON:
        out: JSON = {"bbox": [round(v, 1) for v in self.box.xywh]}
        if kind is AnnotationKind.OBBOX:
            out["rotation"] = round(self.rotation, 1)
        if kind is AnnotationKind.POLYGON:
            out["polygon"] = [round(v, 1) for v in self.polygon.points]
        return out

    def item(self, label: str, kind: AnnotationKind, score: float, box3d: Box3D | None) -> Annotation:
        if kind is AnnotationKind.POLYGON:
            return Annotation(label=label, kind=kind, confidence=score, polygon=self.polygon)
        return Annotation(
            label=label, kind=kind, confidence=score, box=self.box, rotation=self.rotation, box3d=box3d
        )


def _outlined(found: ClickResult, kind: AnnotationKind) -> _Outline:
    from visiofirm.services.outlines import mask_to_polygon

    polygon = mask_to_polygon(found.mask)
    if polygon is None:
        raise ValidationFailed("Nothing was found there")
    box, rotation = _turned_box(polygon) if kind is AnnotationKind.OBBOX else (polygon.bbox, 0.0)
    return _Outline(polygon, box, rotation)


def _turned_box(polygon: Polygon) -> tuple[BBox, float]:
    """The smallest rotated rectangle around an outline: the box before turning, and the turn
    in degrees, clockwise in image coordinates as the editor and the oriented models use."""
    import cv2
    import numpy as np

    (cx, cy), (width, height), angle = cv2.minAreaRect(np.array(polygon.points, np.float32).reshape(-1, 2))
    return BBox(cx - width / 2, cy - height / 2, width, height), float(angle)


TOOLS: list[Tool] = [
    Tool(
        "segment",
        "Segment the object at one or more points (x, y in image pixels) or inside a rough box "
        "[x, y, w, h] with the click model; returns a tight box (and polygon in segmentation projects, "
        "the pixel count in semantic segmentation projects; "
        "in oriented box projects the turned box that fits it best: bbox is that box before turning, about "
        "the object's centre, so it may reach past the image edge; pass bbox and rotation on unchanged). "
        "With save_as_prediction=<label> it is stored as a suggestion.",
        parameters(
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
        unasked=True,
        keeps_with="save_as_prediction",
    ),
]
