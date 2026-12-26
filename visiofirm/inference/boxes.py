"""A model's boxes as objects."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from visiofirm.domain import BBox
from visiofirm.errors import ValidationFailed
from visiofirm.inference.detection import Found


def box_of(corners: Sequence[float]) -> BBox | None:
    """The box between two corners; None for one without area, which a model gives now and then."""
    left, top, right, bottom = corners
    try:
        return BBox.from_xyxy(left, top, right, bottom)
    except ValidationFailed:
        return None


def objects(
    labels: Iterable[str | None], scores: Iterable[float], boxes: Iterable[Sequence[float]]
) -> list[Found]:
    """Those that have a label and an area."""
    return [
        Found(label, score, box)
        for label, score, corners in zip(labels, scores, boxes, strict=True)
        if label is not None and (box := box_of(corners)) is not None
    ]


def cut(box: BBox, size: tuple[int, int]) -> BBox | None:
    """The part of a drawn box that lies in the picture, or ``None``; the rest of it stays where it is."""
    left, top, right, bottom = box.xyxy
    return box_of((max(0.0, left), max(0.0, top), min(size[0], right), min(size[1], bottom)))


def in_frame(xywh: Sequence[float], size: tuple[int, int]) -> BBox | None:
    """A tracker's box pulled back into the frame; ``None`` when it collapsed."""
    x, y, width, height = (float(v) for v in xywh)
    return BBox(x, y, width, height).clamped(*size) if width > 0 and height > 0 else None
