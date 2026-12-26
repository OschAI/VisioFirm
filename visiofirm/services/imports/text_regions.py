"""What the text formats share when they are read: a region's shape, class, order and metadata."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import ValidationError

from visiofirm.core.fields import json_fault, readable_text
from visiofirm.domain import Annotation, AnnotationKind, BBox, ImageRecord, Polygon
from visiofirm.schemas.annotations import TextMeta
from visiofirm.services.exports.text_regions import DEFAULT_META, ILLEGIBLE
from visiofirm.services.imports.reading import Reading
from visiofirm.services.imports.shapes import LEAST
from visiofirm.services.imports.values import Pair

_LAST_PLACE = 2**31 - 1  # what a database keeps
META = ("language", "script", "legibility", "granularity", "confidence")


@dataclass(frozen=True, slots=True)
class Region:
    """A text of a file, before it is one of the project's."""

    shape: BBox | Polygon
    text: str
    name: str | None = None
    """Its class, as the file names it."""
    order: int | None = None
    meta: Mapping[str, object] = field(default_factory=dict)


def add(reading: Reading, picture: ImageRecord, region: Region) -> None:
    """Put the region on its picture; characters that no database keeps are left out of its text."""
    text = region.text
    if fault := json_fault(text):
        reading.leave_out(f"text {fault}")
        text = readable_text(text)
    illegible = {"legibility": "illegible"} if region.text == ILLEGIBLE else {}
    boxed = isinstance(region.shape, BBox)
    annotation = Annotation(
        label=_label(reading, region.name),
        kind=AnnotationKind.RECT if boxed else AnnotationKind.POLYGON,
        box=region.shape if isinstance(region.shape, BBox) else None,
        polygon=region.shape if isinstance(region.shape, Polygon) else None,
        text=text,
        reading_order=region.order if region.order and 0 < region.order <= _LAST_PLACE else None,
        text_meta=_meta({**region.meta, **illegible}),
    )
    reading.add(picture, annotation)


def _meta(values: Mapping[str, object]) -> str:
    """Validated text metadata JSON: unknown keys are dropped, bad values fall back to defaults."""
    given = {key: value for key, value in values.items() if key in META and value is not None}
    try:
        meta = TextMeta.model_validate(DEFAULT_META | given)
    except ValidationError:
        meta = TextMeta()
    return json.dumps(meta.model_dump(mode="json"), sort_keys=True)


def _label(reading: Reading, name: str | None) -> str:
    """The project's class of this name; else its class "text", its only one, or the first, which is counted."""
    classes = reading.target.classes
    if not classes:
        return "text"
    if found := reading.labels.match(name) or reading.labels.match("text"):
        return found
    reading.unnamed += len(classes) > 1
    return classes[0]


def shape_of(points: Sequence[Pair]) -> BBox | Polygon | None:
    """An upright rectangle is stored as a box, anything else as a polygon; None for fewer than three points.

    Raises ``ValidationFailed`` for points that enclose nothing.
    """
    if len(points) < 3:
        return None
    xs, ys = [x for x, _y in points], [y for _x, y in points]
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    upright = {(round(x, 1), round(y, 1)) for x in (left, right) for y in (top, bottom)}
    if len(points) == 4 and {(round(x, 1), round(y, 1)) for x, y in points} == upright:
        return BBox(left, top, max(LEAST, right - left), max(LEAST, bottom - top))
    return Polygon.from_pairs(points).enclosing("text")


class Places:
    """Reading orders given out in one picture: a place that is free, else the next one."""

    def __init__(self) -> None:
        self._taken: set[int] = set()
        self._last = 0

    def take(self, wanted: object = None) -> int:
        if isinstance(wanted, int) and wanted >= 1 and wanted not in self._taken:
            place, self._last = wanted, max(self._last, wanted)
        else:
            place = next(self._free())
            self._last = place
        self._taken.add(place)
        return place

    def _free(self) -> Iterator[int]:
        place = self._last
        while True:
            place += 1
            if place not in self._taken:
                yield place
