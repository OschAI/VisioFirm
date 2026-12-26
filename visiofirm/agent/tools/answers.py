"""What tools read their arguments into, and how they show an annotation."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING

from pydantic import JsonValue, PositiveInt, TypeAdapter

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON
from visiofirm.core.fields import load_values
from visiofirm.domain import Annotation, AnnotationKind, Box3D, ImageRecord

if TYPE_CHECKING:
    from visiofirm.db.repository import ProjectRepository

LISTED = 200  # annotations in an answer, unless the call names another limit
_COUNT = TypeAdapter[int](PositiveInt)
_OBJECTS = TypeAdapter[list[JSON]](list[JSON])
_JSON_OBJECT = TypeAdapter[dict[str, JsonValue]](dict[str, JsonValue])


def image_id_of(repo: ProjectRepository, filename: str) -> int:
    return repo.images.named(filename).image_id


def photograph(repo: ProjectRepository, filename: str) -> ImageRecord:
    """An image an image model can look at: a 3D scene's file is not one."""
    from visiofirm.services.scenes.support import require_photographs

    require_photographs(repo)
    return repo.images.named(filename)


def brief(a: Annotation) -> JSON:
    return {
        "id": a.annotation_id,
        "label": a.label,
        **_shape(a),
        **_provenance(a),
        **_drawn(a),
        **({"attributes": load_values(a.attributes)} if a.attributes else {}),
        **_named({"track_id": a.track_id, "text": a.text, "reading_order": a.reading_order}),
        **({"text_meta": a.meta} if a.text_meta else {}),
    }


def listed(annotations: Sequence[Annotation], args: Arguments) -> list[JSON]:
    """The first of them, up to the call's ``limit``: an image can have tens of thousands."""
    return [brief(a) for a in annotations[: args.maybe("limit", _COUNT) or LISTED]]


def _named(values: JSON) -> JSON:
    return {key: value for key, value in values.items() if value is not None}


def _shape(a: Annotation) -> JSON:
    out: JSON = {}
    if a.box is not None:
        out["bbox"] = [round(v, 1) for v in a.box.xywh]
    elif a.polygon is not None:
        out["bbox"] = [round(v, 1) for v in a.polygon.bbox.xywh]
        out["polygon_points"] = len(a.polygon.points) // 2
    if a.box3d is not None:
        out["box3d"] = box3d_out(a.box3d)
    if a.mask is not None:
        out["pixels"] = a.mask.area
    return out


def _provenance(a: Annotation) -> JSON:
    out: JSON = {}
    if a.is_prediction and a.confidence is not None:
        out["confidence"] = round(a.confidence, 3)
    if a.origin and a.origin != "human":
        out["origin"] = a.origin
    return out


def _drawn(a: Annotation) -> JSON:
    """Keypoints, lines and points: their geometry, and once more under the name tools take it by."""
    if not a.geometry:
        return {}
    geometry = json.loads(a.geometry)
    out: JSON = {"geometry": geometry}
    if not isinstance(geometry, dict):
        return out
    if a.kind is AnnotationKind.KEYPOINTS:
        out["keypoints"] = geometry.get("points")
    elif a.kind is AnnotationKind.POLYLINE:
        out["points"] = geometry.get("points")
    elif a.kind is AnnotationKind.POINT:
        out["point"] = {"x": geometry.get("x"), "y": geometry.get("y")}
    return out


def annotations_in(repo: ProjectRepository, args: Arguments, key: str) -> list[Annotation]:
    from visiofirm.schemas.annotations import AnnotationIn
    from visiofirm.services.annotating.parsing import parse

    return parse(repo, [AnnotationIn.model_validate(item) for item in args.read(key, _OBJECTS)])


def as_json(value: object) -> dict[str, JsonValue]:
    return _JSON_OBJECT.validate_python(value)


def box3d_out(box: Box3D) -> JSON:
    return {k: round(v, 3) for k, v in box.as_values().items()}
