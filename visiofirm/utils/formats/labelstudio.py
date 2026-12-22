"""Label Studio JSON: export and import, with predictions kept as predictions.

Label Studio stores regions as percentages of the image (0 to 100). We write
rectangles (with rotation for oriented boxes), polygons, polylines, keypoints
(single points), choices (image classification), and carry each region's
object attributes in the region's ``meta.attributes`` field. Human work goes in
``annotations``; model proposals go in ``predictions`` with their confidence
as ``score``, so importing a Label Studio export keeps them as predictions.

A Label Studio task's ``data.image`` may be a local-files path, a URL or a
plain filename; the importer matches it to the project's image by basename.
"""

from __future__ import annotations

import json
import logging
import zipfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, unquote, urlparse

from visiofirm.domain import Annotation, AnnotationKind, BBox, ImageRecord, Polygon
from visiofirm.errors import ValidationFailed
from visiofirm.fields import ClassSchema, load_values
from visiofirm.utils.export_utils import _add_image, _context
from visiofirm.utils.formats import apply_attributes

if TYPE_CHECKING:  # pragma: no cover - typing only
    from visiofirm.db.repository import ProjectRepository

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ writing
def _pct(value: float, span: int) -> float:
    return value / float(span) * 100.0 if span else 0.0


def _region(annotation: Annotation, width: int, height: int, index: int) -> dict[str, Any] | None:
    base = {
        "id": f"r{annotation.annotation_id or index}",
        "from_name": "label",
        "to_name": "image",
        "original_width": width,
        "original_height": height,
    }
    values = load_values(annotation.attributes) if annotation.attributes else {}
    kind = annotation.kind
    if kind is AnnotationKind.CLASSIFICATION:
        region = {**base, "type": "choices", "value": {"choices": [annotation.label]}}
    elif kind in (AnnotationKind.RECT, AnnotationKind.OBBOX) and annotation.box is not None:
        box = annotation.box
        region = {
            **base,
            "type": "rectanglelabels",
            "value": {
                "x": _pct(box.x, width),
                "y": _pct(box.y, height),
                "width": _pct(box.width, width),
                "height": _pct(box.height, height),
                "rotation": float(annotation.rotation or 0.0),
                "rectanglelabels": [annotation.label],
            },
        }
    elif kind is AnnotationKind.POLYGON and annotation.polygon is not None:
        pts = list(annotation.polygon.points)
        region = {
            **base,
            "type": "polygonlabels",
            "value": {
                "points": [[_pct(pts[i], width), _pct(pts[i + 1], height)] for i in range(0, len(pts), 2)],
                "polygonlabels": [annotation.label],
            },
        }
    elif kind is AnnotationKind.POLYLINE:
        from visiofirm.annotypes.polyline import points_of

        region = {
            **base,
            "type": "polyline",
            "value": {
                "points": [[_pct(x, width), _pct(y, height)] for x, y in points_of(annotation)],
                "polylinelabels": [annotation.label],
                "closed": False,
            },
        }
    elif kind is AnnotationKind.POINT:
        from visiofirm.annotypes.point import point_of

        x, y = point_of(annotation)
        region = {
            **base,
            "type": "keypointlabels",
            "value": {
                "x": _pct(x, width),
                "y": _pct(y, height),
                "keypointlabels": [annotation.label],
                "width": 1.0,
            },
        }
    else:
        return None
    if values:
        region["meta"] = {"attributes": values}
    if annotation.confidence is not None:
        region["score"] = float(annotation.confidence)
    return region


def _task_entry(
    record: ImageRecord,
    split_name: str,
    human: Sequence[Annotation],
    predictions: Sequence[Annotation],
) -> dict[str, Any]:
    name = Path(record.path).name
    task: dict[str, Any] = {
        "id": record.image_id,
        "data": {
            "image": f"/data/local-files/?d=images/{split_name}/{name}",
            "filename": name,
        },
        "annotations": [],
        "predictions": [],
    }
    human_results = [
        region
        for index, annotation in enumerate(human)
        if (region := _region(annotation, record.width, record.height, index)) is not None
    ]
    if human_results:
        task["annotations"] = [{"id": 1, "result": human_results, "was_cancelled": False}]
    prediction_results = [
        region
        for index, annotation in enumerate(predictions)
        if (region := _region(annotation, record.width, record.height, index)) is not None
    ]
    if prediction_results:
        score = max((a.confidence or 0.0 for a in predictions), default=0.0)
        task["predictions"] = [
            {
                "id": 1,
                "model_version": "visiofirm",
                "result": prediction_results,
                "score": score,
            }
        ]
    return task


def generate_label_studio_export(repo: ProjectRepository, splits: dict[str, list[ImageRecord]]) -> BytesIO:
    """Label Studio JSON, one file per split, with the images alongside."""
    context = _context(repo, splits)
    identifiers = [record.image_id for records in context.splits.values() for record in records]
    predictions = repo.annotations_by_image(identifiers, predictions=True)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for split_name, records in context.splits.items():
            tasks = []
            for record in records:
                _add_image(archive, f"images/{split_name}/{Path(record.path).name}", record.path)
                task = _task_entry(
                    record,
                    split_name,
                    context.of(record),
                    predictions.get(record.image_id, []),
                )
                if task["annotations"] or task["predictions"]:
                    tasks.append(task)
            archive.writestr(
                f"annotations/labelstudio_{split_name}.json",
                json.dumps(tasks, indent=2, ensure_ascii=False),
            )
    buffer.seek(0)
    return buffer


# ------------------------------------------------------------------ reading
def _image_name(task: Mapping[str, Any]) -> str | None:
    data = task.get("data")
    if not isinstance(data, Mapping):
        return None
    for key in ("image", "image_url", "imageUrl", "filename", "file"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return _from_source(value)
    for value in data.values():
        if isinstance(value, str) and value.strip():
            name = _from_source(value)
            if name.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp")):
                return name
    return None


def _from_source(value: str) -> str:
    parsed = urlparse(value)
    if parsed.query:
        query = parse_qs(parsed.query)
        if "d" in query and query["d"]:
            return Path(unquote(query["d"][0])).name
    return Path(unquote(parsed.path or value)).name


def _label_of(region: Mapping[str, Any], value: Mapping[str, Any]) -> str | None:
    kind = str(region.get("type") or "")
    if kind == "choices":
        choices = value.get("choices")
        if isinstance(choices, list) and choices:
            return str(choices[0])
        return None
    for key in ("rectanglelabels", "polygonlabels", "keypointlabels", "polylinelabels", "labels"):
        labels = value.get(key)
        if isinstance(labels, list) and labels:
            return str(labels[0])
    return None


def _label_names(tasks: Iterable[object]) -> Iterator[str]:
    """The class names of a file's regions."""
    for task in tasks:
        for key in ("annotations", "predictions"):
            entries = task.get(key) if isinstance(task, Mapping) else None
            for entry in entries if isinstance(entries, list) else ():
                regions = entry.get("result") if isinstance(entry, Mapping) else None
                for region in regions if isinstance(regions, list) else ():
                    value = region.get("value") if isinstance(region, Mapping) else None
                    if isinstance(value, Mapping) and (name := _label_of(region, value)):
                        yield name


def _points_from_percent(raw: object, width: int, height: int) -> list[tuple[float, float]]:
    if not isinstance(raw, list):
        raise ValueError("points must be a list")
    pairs: list[tuple[float, float]] = []
    for pair in raw:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            raise ValueError("each point is [x, y]")
        x, y = float(pair[0]) / 100.0 * width, float(pair[1]) / 100.0 * height
        pairs.append((x, y))
    return pairs


def _region_annotation(
    type_key: str,
    label: str,
    region: Mapping[str, Any],
    width: int,
    height: int,
) -> Annotation | None:
    kind = str(region.get("type") or "")
    value = region.get("value")
    if not isinstance(value, Mapping):
        return None
    if kind in ("rectanglelabels", "rectangle"):
        if type_key not in ("box", "obb"):
            return None
        x = float(value.get("x", 0.0)) / 100.0 * width
        y = float(value.get("y", 0.0)) / 100.0 * height
        w = float(value.get("width", 0.0)) / 100.0 * width
        h = float(value.get("height", 0.0)) / 100.0 * height
        rotation = float(value.get("rotation", 0.0) or 0.0)
        box = BBox(x, y, max(w, 1e-3), max(h, 1e-3))
        if type_key == "obb":
            return Annotation(label=label, kind=AnnotationKind.OBBOX, box=box, rotation=rotation)
        return Annotation(label=label, kind=AnnotationKind.RECT, box=box)
    if kind in ("polygonlabels", "polygon"):
        if type_key != "polygon":
            return None
        pairs = _points_from_percent(value.get("points"), width, height)
        if len(pairs) < 3:
            return None
        flat = [coordinate for pair in pairs for coordinate in pair]
        return Annotation(label=label, kind=AnnotationKind.POLYGON, polygon=Polygon.from_flat(flat))
    if kind == "polyline":
        if type_key != "polyline":
            return None
        from visiofirm.annotypes.extended import derived_bbox
        from visiofirm.annotypes.polyline import PolylineGeometry

        pairs = _points_from_percent(value.get("points"), width, height)
        if len(pairs) < 2:
            return None
        geometry = PolylineGeometry.model_validate({"points": pairs})
        return Annotation(
            label=label,
            kind=AnnotationKind.POLYLINE,
            box=derived_bbox([tuple(p) for p in geometry.points]),
            geometry=geometry.model_dump_json(),
        )
    if kind in ("keypointlabels", "keypoint"):
        if type_key != "point":
            return None
        from visiofirm.annotypes.point import PointGeometry

        x = float(value.get("x", 0.0)) / 100.0 * width
        y = float(value.get("y", 0.0)) / 100.0 * height
        geometry = PointGeometry.model_validate({"x": x, "y": y})
        return Annotation(label=label, kind=AnnotationKind.POINT, geometry=geometry.model_dump_json())
    if kind == "choices":
        if type_key != "classification":
            return None
        return Annotation(label=label, kind=AnnotationKind.CLASSIFICATION)
    return None


def _results_of(
    type_key: str,
    entries: object,
    record: ImageRecord,
    matcher: Any,
    schemas: Mapping[str, ClassSchema],
    counts: dict[str, int],
    left_out: dict[str, int],
    *,
    prediction: bool,
) -> list[Annotation]:
    from visiofirm.services.importing import _bump
    from visiofirm.utils.file_utils import BAD_GEOMETRY, MALFORMED, NO_CLASS, NO_GEOMETRY

    if not isinstance(entries, list):
        return []
    found: list[Annotation] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            _bump(counts, MALFORMED)
            continue
        regions = entry.get("result")
        if not isinstance(regions, list):
            _bump(counts, MALFORMED)
            continue
        entry_score = entry.get("score")
        for region in regions:
            if not isinstance(region, Mapping):
                _bump(counts, MALFORMED)
                continue
            value = region.get("value")
            if not isinstance(value, Mapping):
                _bump(counts, MALFORMED)
                continue
            raw_label = _label_of(region, value)
            label = matcher.match(raw_label) if raw_label else None
            if not label:
                _bump(counts, NO_CLASS)
                continue
            try:
                annotation = _region_annotation(type_key, label, region, record.width, record.height)
            except (TypeError, ValueError, ValidationFailed):
                _bump(counts, BAD_GEOMETRY)
                continue
            if annotation is None:
                _bump(counts, NO_GEOMETRY)
                continue
            meta = region.get("meta")
            raw_attributes = meta.get("attributes") if isinstance(meta, Mapping) else None
            annotation = apply_attributes(annotation, raw_attributes, schemas.get(label), left_out)
            if prediction:
                raw_score = region.get("score", entry_score)
                try:
                    confidence = float(raw_score) if raw_score is not None else 1.0
                except (TypeError, ValueError):
                    confidence = 1.0
                annotation = replace(
                    annotation,
                    confidence=max(0.0, min(1.0, confidence)),
                    origin="import",
                )
            found.append(annotation)
    return found


def import_label_studio_files(
    repo: ProjectRepository,
    files: Sequence[Path],
    by_name: Mapping[str, ImageRecord],
    matcher: Any,
    schemas: Mapping[str, ClassSchema],
    rejected: list[Any] | None = None,
) -> dict[int, list[Annotation]]:
    """Read Label Studio JSON files; annotations stay human, predictions stay predictions."""
    from visiofirm.services.importing import _bump, _ignore_file, _report_left_out, _report_skips
    from visiofirm.utils.file_utils import MALFORMED, NO_MATCHING_IMAGE, load_json

    type_key = repo.task.type_key
    pending: dict[int, list[Annotation]] = {}
    root = Path(files[0]).parent if files else Path(".")
    for path in files:
        filename = str(path.relative_to(root)) if path.is_relative_to(root) else path.name
        try:
            document = load_json(path)
        except ValueError as exc:
            _ignore_file(rejected, filename, str(exc))
            continue
        tasks = document if isinstance(document, list) else [document]
        counts: dict[str, int] = {}
        left_out: dict[str, int] = {}
        imported = 0
        labels = matcher.among(_label_names(tasks))
        for task in tasks:
            if not isinstance(task, Mapping):
                _bump(counts, MALFORMED)
                continue
            image_name = _image_name(task)
            record = by_name.get(Path(image_name).name.lower()) if image_name else None
            if record is None:
                for key in ("annotations", "predictions"):
                    entries = task.get(key)
                    if not isinstance(entries, list):
                        continue
                    for entry in entries:
                        if isinstance(entry, Mapping) and isinstance(entry.get("result"), list):
                            for _region in entry["result"]:
                                _bump(counts, NO_MATCHING_IMAGE)
                        else:
                            _bump(counts, MALFORMED)
                continue
            for key, prediction in (("annotations", False), ("predictions", True)):
                found = _results_of(
                    type_key, task.get(key), record, labels, schemas, counts, left_out, prediction=prediction
                )
                if found:
                    pending.setdefault(record.image_id, []).extend(found)
                    imported += len(found)
        total = imported + sum(counts.values())
        _report_skips(rejected, filename, total, counts, imported=imported)
        _report_left_out(rejected, filename, left_out)
    return pending


__all__ = [
    "generate_label_studio_export",
    "import_label_studio_files",
]
