"""What the text formats write of a region: its text, order, corners and metadata.

A region's transcription is ``###`` in every export when its legibility is ``illegible``; its metadata
(language, script, legibility, granularity) travels with it where the format has a place for it.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from visiofirm.core.geometry import rotated_corners
from visiofirm.domain import Annotation, ImageRecord
from visiofirm.services.exports.contents import bounds

DEFAULT_META: dict[str, object] = {
    "language": "en",
    "script": "printed",
    "legibility": "legible",
    "granularity": "line",
}
ILLEGIBLE = "###"


def meta_of(annotation: Annotation) -> dict[str, object]:
    """The region's metadata, complete."""
    return {**DEFAULT_META, **{key: value for key, value in annotation.meta.items() if value is not None}}


def transcribed(annotation: Annotation) -> str:
    """The text an export writes: the transcription, or ``###`` when illegible."""
    return ILLEGIBLE if meta_of(annotation)["legibility"] == "illegible" else annotation.text or ""


def one_line(text: str) -> str:
    """A transcription on one line, for line-oriented formats (tabs and newlines become spaces)."""
    return " ".join(text.replace("\t", " ").replace("\r", "\n").split("\n")).strip()


def in_order(annotations: Iterable[Annotation]) -> list[Annotation]:
    """In reading order, those without a place in it last."""

    def place(a: Annotation) -> tuple[bool, int, int]:
        return (a.reading_order is None, a.reading_order or 10**9, a.annotation_id or 0)

    return sorted(annotations, key=place)


def corners(annotation: Annotation) -> list[float]:
    """The region's outline, flat: a polygon's own points, else a box's four corners."""
    if annotation.polygon is not None:
        return list(annotation.polygon.points)
    if annotation.rotation:
        return rotated_corners(annotation)
    box = annotation.box
    return _rectangle(*box.xywh) if box is not None else []


def quad(annotation: Annotation) -> list[float]:
    """Exactly four corners: a polygon's bounds, else the rotated or axis-aligned corners."""
    if annotation.polygon is not None:
        return _rectangle(*annotation.polygon.bbox.xywh)
    return corners(annotation) or [0.0] * 8


def extent(annotation: Annotation) -> tuple[float, float, float, float]:
    """``(x, y, width, height)`` of what the region covers, turned or not."""
    if annotation.polygon is not None:
        return annotation.polygon.bbox.xywh
    if annotation.box is None:
        return 0.0, 0.0, 1.0, 1.0
    return bounds(rotated_corners(annotation)) if annotation.rotation else annotation.box.xywh


def _rectangle(x: float, y: float, width: float, height: float) -> list[float]:
    return [x, y, x + width, y, x + width, y + height, x, y + height]


def region_record(split: str, record: ImageRecord, annotation: Annotation) -> dict[str, object]:
    """One region with all that is known of it: a line of the JSONL, and of the CSV but for the outline."""
    meta = meta_of(annotation)
    x, y, width, height = extent(annotation)
    return {
        "split": split,
        "image": Path(record.path).name,
        "annotation_id": annotation.annotation_id,
        "label": annotation.label,
        "text": transcribed(annotation),
        "language": meta["language"],
        "script": meta["script"],
        "legibility": meta["legibility"],
        "granularity": meta["granularity"],
        "reading_order": annotation.reading_order,
        "confidence": _confidence(annotation, meta),
        "x": round(x, 2),
        "y": round(y, 2),
        "width": round(width, 2),
        "height": round(height, 2),
        "rotation": annotation.rotation,
        "polygon": corners(annotation),
    }


def _confidence(annotation: Annotation, meta: dict[str, object]) -> float | None:
    value = meta.get("confidence")
    if isinstance(value, int | float):
        return round(float(value), 4)
    return round(annotation.confidence, 4) if annotation.confidence is not None else None
