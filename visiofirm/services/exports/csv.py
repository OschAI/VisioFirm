"""CSV: one table per split, whose columns are those of the task's type and its classes' attributes."""

from __future__ import annotations

import csv
import json
from collections.abc import Iterator, Sequence
from io import StringIO
from pathlib import Path
from zipfile import ZipFile

from visiofirm.annotypes import polyline
from visiofirm.annotypes.coordinates import point_of, points_of
from visiofirm.core.fields import load_values
from visiofirm.domain import Annotation, ImageRecord
from visiofirm.services.exports.contents import Contents, bounds
from visiofirm.services.exports.pictures import pictures_listed_last
from visiofirm.services.exports.text import csv_row, value_text
from visiofirm.services.exports.text_regions import in_order, region_record

_BOX = ("x", "y", "width", "height")
_COLUMNS: dict[str, tuple[str, ...]] = {
    "classification": (),
    "obb": ("xc", "yc", "dx", "dy", "angle"),
    "keypoints": (*_BOX, "keypoints"),
    "polyline": (*_BOX, "points"),
    "point": ("x", "y"),
}
CSV_COLUMNS = [
    "split",
    "image",
    "annotation_id",
    "label",
    "text",
    "language",
    "script",
    "legibility",
    "granularity",
    "reading_order",
    "confidence",
    "x",
    "y",
    "width",
    "height",
    "rotation",
]


def write_images(contents: Contents, archive: ZipFile) -> None:
    shape = contents.shape
    # Every attribute any class asks for, in a stable order.
    keys = list(dict.fromkeys(defn.key for schema in contents.schemas.values() for defn in schema.attributes))
    header = csv_row("image_id", "image_name", "class_name", *_COLUMNS.get(shape, _BOX), *keys)
    for split, chosen in contents.splits.items():
        folder = f"{split}/images" if shape == "classification" else split
        with pictures_listed_last(archive, folder, chosen) as records:
            lines = [header, *(row for record in records for row in _rows(contents, record, keys))]
            archive.writestr(f"annotation/{split}.csv", "\n".join(lines))


def _rows(contents: Contents, record: ImageRecord, keys: Sequence[str]) -> Iterator[str]:
    name = Path(record.path).name
    held = contents.of(record)
    if contents.shape == "classification":
        # Every image has its row, with a blank class when it carries none.
        if held:
            yield csv_row(record.image_id, name, held[0].label, *_attributes(contents, held[0], keys))
        else:
            yield csv_row(record.image_id, name, "", *("" for _ in keys))
        return
    for annotation in held:
        geometry = _geometry(annotation, contents.shape)
        if geometry is not None:
            attributes = _attributes(contents, annotation, keys)
            yield csv_row(record.image_id, name, annotation.label, *geometry, *attributes)


def _geometry(annotation: Annotation, shape: str) -> tuple[object, ...] | None:
    box = annotation.box
    if shape == "obb":
        if box is None:
            return None
        centre = (box.x + box.width / 2, box.y + box.height / 2)
        return (*centre, box.width, box.height, annotation.rotation or 0)
    if shape in ("keypoints", "polyline"):
        placed = points_of(annotation) if shape == "keypoints" else polyline.points_of(annotation)
        extent = box.xywh if box is not None else ("", "", "", "")
        return (*extent, json.dumps(placed, separators=(",", ":")))
    if shape == "point":
        return point_of(annotation)
    if box is not None:
        return box.xywh
    return bounds(annotation.polygon.points) if annotation.polygon is not None else None


def _attributes(contents: Contents, annotation: Annotation, keys: Sequence[str]) -> list[str]:
    """One cell per attribute key, blank for those the object's class has not."""
    values = load_values(annotation.attributes)
    present = {defn.key for defn in contents.schemas[annotation.label].attributes}
    return [value_text(values.get(key)) if key in present else "" for key in keys]


def write_texts(contents: Contents, archive: ZipFile) -> None:
    """Every text region, one row per region and split."""
    for split, records in contents.splits.items():
        text = StringIO()
        writer = csv.DictWriter(text, fieldnames=CSV_COLUMNS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for record in records:
            writer.writerows(region_record(split, record, a) for a in in_order(contents.of(record)))
        archive.writestr(f"annotations/ocr_{split}.csv", text.getvalue())
