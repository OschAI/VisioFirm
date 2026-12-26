"""Label Studio JSON, with predictions kept as predictions.

Label Studio stores regions as percentages of the image (0 to 100). We write
rectangles (with rotation for oriented boxes), polygons, polylines, keypoints
(single points), choices (image classification), and carry each region's
object attributes in the region's ``meta.attributes`` field. Human work goes in
``annotations``; model proposals go in ``predictions`` with their confidence
as ``score``, so importing a Label Studio export keeps them as predictions.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from urllib.parse import quote
from zipfile import ZipFile

from visiofirm.annotypes import polyline
from visiofirm.annotypes.coordinates import point_of
from visiofirm.core.fields import load_values
from visiofirm.domain import Annotation, AnnotationKind, ImageRecord
from visiofirm.services.exports.contents import Contents
from visiofirm.services.exports.pictures import with_pictures

Region = dict[str, object]


def write_images(contents: Contents, archive: ZipFile) -> None:
    """One file per split, with the images alongside."""
    chosen = [record.image_id for records in contents.splits.values() for record in records]
    predictions = contents.repo.annotations.by_image(chosen, predictions=True)
    for split, records in contents.splits.items():
        tasks = [
            task
            for record in with_pictures(archive, f"images/{split}", records)
            if (task := _task(record, split, contents.of(record), predictions.get(record.image_id, [])))
        ]
        document = json.dumps(tasks, indent=2, ensure_ascii=False)
        archive.writestr(f"annotations/labelstudio_{split}.json", document)


def _task(
    record: ImageRecord, split: str, drawn: Sequence[Annotation], proposed: Sequence[Annotation]
) -> dict[str, object] | None:
    """An image's entry; None when nothing is on it."""
    human = _regions(drawn, record)
    predicted = _regions(proposed, record)
    if not human and not predicted:
        return None
    name = Path(record.path).name
    score = max((a.confidence or 0.0 for a in proposed), default=0.0)
    prediction = {"id": 1, "model_version": "visiofirm", "result": predicted, "score": score}
    return {
        "id": record.image_id,
        "data": {"image": f"/data/local-files/?d={quote(f'images/{split}/{name}')}", "filename": name},
        "annotations": [{"id": 1, "result": human, "was_cancelled": False}] if human else [],
        "predictions": [prediction] if predicted else [],
    }


def _regions(annotations: Sequence[Annotation], record: ImageRecord) -> list[Region]:
    found = (_region(a, record.width, record.height, index) for index, a in enumerate(annotations))
    return [region for region in found if region is not None]


def _region(annotation: Annotation, width: int, height: int, index: int) -> Region | None:
    drawn = _drawn(annotation, width, height)
    if drawn is None:
        return None
    kind, value = drawn
    region: Region = {
        "id": f"r{annotation.annotation_id or index}",
        "from_name": "label",
        "to_name": "image",
        "original_width": width,
        "original_height": height,
        "type": kind,
        "value": value,
    }
    if values := load_values(annotation.attributes):
        region["meta"] = {"attributes": values}
    if annotation.confidence is not None:
        region["score"] = float(annotation.confidence)
    return region


def _drawn(annotation: Annotation, width: int, height: int) -> tuple[str, Region] | None:
    """The type of the region and its value; None for a shape that Label Studio has not."""
    kind, label, box = annotation.kind, annotation.label, annotation.box
    if kind is AnnotationKind.CLASSIFICATION:
        return "choices", {"choices": [label]}
    if kind in (AnnotationKind.RECT, AnnotationKind.OBBOX) and box is not None:
        return "rectanglelabels", {
            "x": _percent(box.x, width),
            "y": _percent(box.y, height),
            "width": _percent(box.width, width),
            "height": _percent(box.height, height),
            "rotation": float(annotation.rotation or 0.0),
            "rectanglelabels": [label],
        }
    if kind is AnnotationKind.POLYGON and annotation.polygon is not None:
        flat = annotation.polygon.points
        points = _percents(zip(flat[0::2], flat[1::2]), width, height)
        return "polygonlabels", {"points": points, "polygonlabels": [label]}
    if kind is AnnotationKind.POLYLINE:
        points = _percents(polyline.points_of(annotation), width, height)
        return "polyline", {"points": points, "polylinelabels": [label], "closed": False}
    if kind is AnnotationKind.POINT:
        x, y = point_of(annotation)
        placed: Region = {"x": _percent(x, width), "y": _percent(y, height)}
        return "keypointlabels", placed | {"keypointlabels": [label], "width": 1.0}
    return None


def _percents(points: Iterable[tuple[float, float]], width: int, height: int) -> list[list[float]]:
    return [[_percent(x, width), _percent(y, height)] for x, y in points]


def _percent(value: float, span: int) -> float:
    return value / float(span) * 100.0 if span else 0.0
