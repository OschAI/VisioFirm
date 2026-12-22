"""LabelMe JSON: one ``.json`` beside each image, with rectangles, polygons, polylines and points.

LabelMe's shapes carry ``shape_type`` (``rectangle``, ``polygon``,
``linestrip``, ``point``), absolute pixel ``points`` and a free-form ``label``.
Object attributes travel in the shape's ``attributes`` object; the importer
also reads LabelMe's ``flags`` when no ``attributes`` is present.
"""

from __future__ import annotations

import json
import logging
import zipfile
from collections.abc import Mapping, Sequence
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any

from visiofirm.domain import Annotation, AnnotationKind, BBox, ImageRecord, Polygon
from visiofirm.errors import ValidationFailed
from visiofirm.fields import ClassSchema, load_values
from visiofirm.utils.export_utils import _add_image, _context
from visiofirm.utils.formats import apply_attributes

if TYPE_CHECKING:  # pragma: no cover - typing only
    from visiofirm.db.repository import ProjectRepository

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ writing
def _shape(annotation: Annotation) -> dict[str, Any] | None:
    kind = annotation.kind
    shape: dict[str, Any]
    if kind is AnnotationKind.RECT and annotation.box is not None:
        box = annotation.box
        shape = {
            "label": annotation.label,
            "points": [[box.x, box.y], [box.x + box.width, box.y + box.height]],
            "group_id": None,
            "description": "",
            "shape_type": "rectangle",
            "flags": {},
        }
    elif kind is AnnotationKind.POLYGON and annotation.polygon is not None:
        pts = list(annotation.polygon.points)
        shape = {
            "label": annotation.label,
            "points": [[pts[i], pts[i + 1]] for i in range(0, len(pts), 2)],
            "group_id": None,
            "description": "",
            "shape_type": "polygon",
            "flags": {},
        }
    elif kind is AnnotationKind.POLYLINE:
        from visiofirm.annotypes.polyline import points_of

        shape = {
            "label": annotation.label,
            "points": [[x, y] for x, y in points_of(annotation)],
            "group_id": None,
            "description": "",
            "shape_type": "linestrip",
            "flags": {},
        }
    elif kind is AnnotationKind.POINT:
        from visiofirm.annotypes.point import point_of

        x, y = point_of(annotation)
        shape = {
            "label": annotation.label,
            "points": [[x, y]],
            "group_id": None,
            "description": "",
            "shape_type": "point",
            "flags": {},
        }
    else:
        return None
    values = load_values(annotation.attributes) if annotation.attributes else {}
    if values:
        shape["attributes"] = values
    return shape


def generate_labelme_export(repo: ProjectRepository, splits: dict[str, list[ImageRecord]]) -> BytesIO:
    """LabelMe JSON files beside their images, under ``images/``."""
    context = _context(repo, splits)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for split_name, records in context.splits.items():
            for record in records:
                name = Path(record.path).name
                _add_image(archive, f"images/{split_name}/{name}", record.path)
                shapes = [
                    shape for annotation in context.of(record) if (shape := _shape(annotation)) is not None
                ]
                document = {
                    "version": "5.4.1",
                    "flags": {},
                    "shapes": shapes,
                    "imagePath": name,
                    "imageData": None,
                    "imageHeight": record.height,
                    "imageWidth": record.width,
                }
                archive.writestr(
                    f"images/{split_name}/{Path(name).stem}.json",
                    json.dumps(document, indent=2, ensure_ascii=False),
                )
    buffer.seek(0)
    return buffer


# ------------------------------------------------------------------ reading
def _pair(value: object) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        raise ValueError("a point is [x, y]")
    return float(value[0]), float(value[1])


def _shape_annotation(type_key: str, label: str, shape: Mapping[str, Any]) -> Annotation | None:
    raw_type = str(shape.get("shape_type") or "polygon")
    raw_points = shape.get("points")
    if not isinstance(raw_points, list):
        return None
    points = [_pair(item) for item in raw_points]
    if raw_type in ("rectangle", "box") and type_key == "box":
        if len(points) < 2:
            return None
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        x1, x2 = min(xs), max(xs)
        y1, y2 = min(ys), max(ys)
        return Annotation(
            label=label,
            kind=AnnotationKind.RECT,
            box=BBox(x1, y1, max(x2 - x1, 1e-3), max(y2 - y1, 1e-3)),
        )
    if raw_type == "polygon" and type_key == "polygon":
        if len(points) < 3:
            return None
        flat = [coordinate for pair in points for coordinate in pair]
        return Annotation(label=label, kind=AnnotationKind.POLYGON, polygon=Polygon.from_flat(flat))
    if raw_type in ("linestrip", "line_strip", "polyline") and type_key == "polyline":
        if len(points) < 2:
            return None
        from visiofirm.annotypes.extended import derived_bbox
        from visiofirm.annotypes.polyline import PolylineGeometry

        geometry = PolylineGeometry.model_validate({"points": points})
        return Annotation(
            label=label,
            kind=AnnotationKind.POLYLINE,
            box=derived_bbox([tuple(p) for p in geometry.points]),
            geometry=geometry.model_dump_json(),
        )
    if raw_type == "point" and type_key == "point":
        if not points:
            return None
        from visiofirm.annotypes.point import PointGeometry

        x, y = points[0]
        geometry = PointGeometry.model_validate({"x": x, "y": y})
        return Annotation(label=label, kind=AnnotationKind.POINT, geometry=geometry.model_dump_json())
    return None


def import_labelme_files(
    repo: ProjectRepository,
    files: Sequence[Path],
    by_name: Mapping[str, ImageRecord],
    matcher: Any,
    schemas: Mapping[str, ClassSchema],
    rejected: list[Any] | None = None,
) -> dict[int, list[Annotation]]:
    """Read LabelMe JSON files into pending annotations keyed by image id."""
    from visiofirm.services.importing import _bump, _ignore_file, _report_left_out, _report_skips
    from visiofirm.utils.file_utils import (
        BAD_GEOMETRY,
        MALFORMED,
        NO_CLASS,
        NO_GEOMETRY,
        NO_MATCHING_IMAGE,
        load_json,
    )

    type_key = repo.task.type_key
    pending: dict[int, list[Annotation]] = {}
    by_stem = {Path(record.path).stem.lower(): record for record in by_name.values()}
    root = Path(files[0]).parent if files else Path(".")
    for path in files:
        filename = str(path.relative_to(root)) if path.is_relative_to(root) else path.name
        try:
            document = load_json(path)
        except ValueError as exc:
            _ignore_file(rejected, filename, str(exc))
            continue
        if not isinstance(document, dict) or not isinstance(document.get("shapes"), list):
            _ignore_file(rejected, filename, "not a LabelMe file: no shapes list")
            continue
        image_path = document.get("imagePath")
        image_name = Path(str(image_path)).name if isinstance(image_path, str) and image_path else path.name
        record = by_name.get(image_name.lower())
        if record is None and isinstance(image_path, str) and image_path:
            record = by_stem.get(Path(image_path).stem.lower())
        if record is None:
            record = by_stem.get(path.stem.lower())
        counts: dict[str, int] = {}
        left_out: dict[str, int] = {}
        shapes = document["shapes"]
        imported = 0
        found: list[Annotation] = []
        for shape in shapes:
            if not isinstance(shape, Mapping):
                _bump(counts, MALFORMED)
                continue
            label = matcher.match(str(shape.get("label") or ""))
            if not label:
                _bump(counts, NO_CLASS)
                continue
            if record is None:
                _bump(counts, NO_MATCHING_IMAGE)
                continue
            try:
                annotation = _shape_annotation(type_key, label, shape)
            except (TypeError, ValueError, ValidationFailed):
                _bump(counts, BAD_GEOMETRY)
                continue
            if annotation is None:
                _bump(counts, NO_GEOMETRY)
                continue
            raw_attrs = shape.get("attributes")
            if raw_attrs is None:
                raw_attrs = shape.get("flags")
            found.append(apply_attributes(annotation, raw_attrs, schemas.get(label), left_out))
            imported += 1
        if found and record is not None:
            pending.setdefault(record.image_id, []).extend(found)
        _report_skips(rejected, filename, len(shapes), counts, imported=imported)
        _report_left_out(rejected, filename, left_out)
    return pending


__all__ = ["generate_labelme_export", "import_labelme_files"]
