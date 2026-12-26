"""LabelMe JSON: one ``.json`` beside each image, with rectangles, polygons, polylines and points.

LabelMe's shapes carry ``shape_type`` (``rectangle``, ``polygon``,
``linestrip``, ``point``), absolute pixel ``points`` and a free-form ``label``.
Object attributes travel in the shape's ``attributes`` object.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from zipfile import ZipFile

from visiofirm.annotypes import polyline
from visiofirm.annotypes.coordinates import point_of
from visiofirm.core.fields import load_values
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.services.exports.contents import Contents
from visiofirm.services.exports.pictures import with_pictures


def write_images(contents: Contents, archive: ZipFile) -> None:
    for split, records in contents.splits.items():
        for record in with_pictures(archive, f"images/{split}", records, contents.own_name):
            document: dict[str, object] = {
                "version": "5.4.1",
                "flags": {},
                "shapes": [shape for a in contents.of(record) if (shape := _shape(a)) is not None],
                "imagePath": contents.own_name(record),
                "imageData": None,
                "imageHeight": record.height,
                "imageWidth": record.width,
            }
            archive.writestr(
                f"images/{split}/{contents.own_stem(record)}.json",
                json.dumps(document, indent=2, ensure_ascii=False),
            )


def _shape(annotation: Annotation) -> dict[str, object] | None:
    placed = _points(annotation)
    if placed is None:
        return None
    kind, points = placed
    shape: dict[str, object] = {
        "label": annotation.label,
        "points": points,
        "group_id": None,
        "description": "",
        "shape_type": kind,
        "flags": {},
    }
    if values := load_values(annotation.attributes):
        shape["attributes"] = values
    return shape


def _points(annotation: Annotation) -> tuple[str, Sequence[Sequence[float]]] | None:
    """LabelMe's name of the shape, and its points; None for what LabelMe does not draw."""
    kind = annotation.kind
    if kind is AnnotationKind.RECT and annotation.box is not None:
        x1, y1, x2, y2 = annotation.box.xyxy
        return "rectangle", [(x1, y1), (x2, y2)]
    if kind is AnnotationKind.POLYGON and annotation.polygon is not None:
        flat = annotation.polygon.points
        return "polygon", list(zip(flat[0::2], flat[1::2]))
    if kind is AnnotationKind.POLYLINE:
        return "linestrip", polyline.points_of(annotation)
    if kind is AnnotationKind.POINT:
        return "point", [point_of(annotation)]
    return None
