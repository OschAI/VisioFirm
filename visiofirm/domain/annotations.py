"""An annotation: one label on one image, drawn by a person or proposed by a model."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self

from pydantic import JsonValue

from visiofirm.domain.box3d import Box3D
from visiofirm.domain.shapes import BBox, Mask, Polygon
from visiofirm.domain.vocabulary import AnnotationKind
from visiofirm.errors import ValidationFailed

# What a column of a row holds.
Cell = str | int | float | None


@dataclass(frozen=True, slots=True)
class AnnotationHead:
    """An annotation but for its geometry: all that a change to many at once checks and records.

    A label map's pixels are most of a project's data, and slow to read.
    """

    annotation_id: int
    image_id: int
    task_id: int
    track_id: int | None
    label: str
    confidence: float | None
    origin: str | None
    attributes: str | None

    @property
    def is_prediction(self) -> bool:
        return self.confidence is not None


@dataclass(frozen=True, slots=True)
class Annotation:
    """One label on one image.

    A ``confidence`` of ``None`` means a human drew it; a value means a model
    proposed it.  That single flag is what used to be two parallel tables'
    worth of duplicated mapping code.
    """

    label: str
    kind: AnnotationKind
    box: BBox | None = None
    polygon: Polygon | None = None
    box3d: Box3D | None = None
    mask: Mask | None = None
    rotation: float = 0.0
    confidence: float | None = None
    annotation_id: int | None = None
    image_id: int | None = None
    user_id: int | None = None
    # Provenance: "human", "model:<name>", "agent:<session>", "import".
    origin: str | None = None
    # The project task it answers; ``None`` until the repository files it
    # under one (a single-task project's only task, or the task named).
    task_id: int | None = None
    # The geometry of a registry type beyond the built-in ones, as canonical JSON:
    # keypoints, polyline and point read it, and so does any plugin type (GEOMETRY).
    geometry: str | None = None
    # Values for the class's attributes, as canonical JSON; None when none are set.
    attributes: str | None = None
    # OCR text regions: the transcription, its place in reading order (1..n),
    # and its metadata (language, script, legibility, granularity) as JSON.
    text: str | None = None
    reading_order: int | None = None
    text_meta: str | None = None
    # The persistent track this object belongs to in a video; None for images and untracked rows.
    track_id: int | None = None
    # The prediction run (``prediction_run``) that wrote this proposal; kept on
    # an accepted annotation too. None for human work and older predictions.
    run_id: str | None = None

    @property
    def meta(self) -> dict[str, JsonValue]:
        """The text metadata, parsed; empty when the annotation carries none."""
        if not self.text_meta:
            return {}
        try:
            found = json.loads(self.text_meta)
        except (TypeError, json.JSONDecodeError):
            return {}
        return found if isinstance(found, dict) else {}

    def __post_init__(self) -> None:
        if self.kind is AnnotationKind.POLYGON and self.polygon is None:
            raise ValidationFailed("Polygon annotation requires points", label=self.label)
        if self.kind in (AnnotationKind.RECT, AnnotationKind.OBBOX) and self.box is None:
            raise ValidationFailed("Box annotation requires a bbox", label=self.label, kind=self.kind)
        if self.kind is AnnotationKind.BOX3D and self.box3d is None:
            raise ValidationFailed("3D annotation requires a 3D box", label=self.label)
        if self.kind is AnnotationKind.MASK and self.mask is None:
            raise ValidationFailed("Mask annotation requires its pixels", label=self.label)
        if (
            self.kind
            in (
                AnnotationKind.GEOMETRY,
                AnnotationKind.KEYPOINTS,
                AnnotationKind.POLYLINE,
                AnnotationKind.POINT,
            )
            and self.geometry is None
        ):
            raise ValidationFailed("This annotation type requires its geometry", label=self.label)

    @property
    def is_prediction(self) -> bool:
        return self.confidence is not None

    @property
    def bounds(self) -> BBox | None:
        """Best available box, deriving one from the polygon or the mask when needed."""
        if self.box is not None:
            return self.box
        drawn = self.polygon or self.mask
        return drawn.bbox if drawn is not None else None

    @classmethod
    def from_row(cls, row: Mapping[str, Cell]) -> Self:
        """Build from an ``annotations`` row.

        The ``kind`` column is CHECK-constrained by the schema, so unlike the
        old reader this needs no setup-type argument to guess the geometry.
        """
        shape = _drawn(_text(row["segmentation"]))
        box3d = _box3d(_text(row.get("box3d")))
        width, height = _number(row["width"]), _number(row["height"])
        box = None
        if width is not None and height is not None:
            box = BBox(_number(row["x"]) or 0.0, _number(row["y"]) or 0.0, width, height)
        return cls(
            label=str(row["label"]),
            kind=AnnotationKind(str(row["kind"])),
            box=box,
            polygon=shape if isinstance(shape, Polygon) else None,
            box3d=box3d,
            mask=shape if isinstance(shape, Mask) else None,
            rotation=_number(row["rotation"]) or 0.0,
            confidence=_score(_number(row["confidence"])),
            annotation_id=_whole(row["id"]),
            image_id=_whole(row["image_id"]),
            user_id=_whole(row.get("user_id")),
            origin=_text(row.get("origin")),
            task_id=_whole(row.get("task_id")),
            geometry=_text(row.get("geometry")),
            attributes=_text(row.get("attributes")),
            text=_text(row.get("text")),
            reading_order=_whole(row.get("reading_order")),
            text_meta=_text(row.get("text_meta")),
            track_id=_whole(row.get("track_id")),
            run_id=_text(row.get("run_id")),
        )


def _text(cell: Cell) -> str | None:
    return None if cell is None else str(cell)


def _whole(cell: Cell) -> int | None:
    return None if cell is None else int(cell)


def _number(cell: Cell) -> float | None:
    return None if cell is None else float(cell)


def _score(stored: float | None) -> float | None:
    """A model's score as one from 0 to 1, whatever a model that scored otherwise had stored before 2.0."""
    if stored is None or 0 <= stored <= 1:
        return stored
    return 1.0 if stored > 1 else 0.0


def _drawn(stored: str | None) -> Polygon | Mask | None:
    """The ``segmentation`` column: a polygon as its flat points, a mask as COCO's RLE."""
    if not stored:
        return None
    try:
        found = json.loads(stored)
    except json.JSONDecodeError:
        return None
    if isinstance(found, dict):
        return Mask.from_values(found)
    return Polygon.from_flat(found) if isinstance(found, list) and len(found) >= 6 else None


def _box3d(stored: str | None) -> Box3D | None:
    if not stored:
        return None
    try:
        return Box3D.from_values(json.loads(stored))
    except (TypeError, KeyError, json.JSONDecodeError):
        return None
