"""Reading COCO JSON.

An annotation without a ``category_id``, or a malformed one, is counted; it does not stop the file.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterator
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Protocol, runtime_checkable

from visiofirm.annotypes import AnnotationType
from visiofirm.domain import Annotation, AnnotationKind, BBox, ImageRecord, Polygon
from visiofirm.errors import ValidationFailed
from visiofirm.services.exports.coco import NOT_ANNOTATED, PLAIN_BOX
from visiofirm.services.exports.contents import SOFTWARE
from visiofirm.services.imports import shapes
from visiofirm.services.imports.reading import Reading, Target, each, refusing, unsaid
from visiofirm.services.imports.report import (
    BAD_GEOMETRY,
    MALFORMED,
    NO_CATEGORY,
    NO_GEOMETRY,
    NO_IMAGE_ID,
)
from visiofirm.services.imports.values import Entry, Unreadable, items, json_of, mapping, names_in, numbers

_LISTS = ("images", "annotations", "categories")


@runtime_checkable
class ReadsCoco(Protocol):
    """An annotation type that has its own way to be written in COCO."""

    def from_coco(self, label: str, raw: Entry) -> Annotation | None: ...


@dataclass(slots=True)
class CocoFile:
    """A file's annotations by the id of their image, and what its ids stand for."""

    categories: dict[object, str]
    images: dict[object, str]
    sizes: dict[object, tuple[object, object]]
    annotations: dict[object, list[Entry]] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    total: int = 0
    captions: bool = False
    empty: list[str] = field(default_factory=list)
    """The images that the file says have nothing on them, which only our own exports do."""

    def category(self, annotation: Entry) -> str:
        return self.categories.get(annotation.get("category_id"), "unknown")

    def size(self, annotation: Entry) -> tuple[object, object]:
        """The width and height that the file gives the annotation's image."""
        return self.sizes.get(annotation["image_id"], (None, None))

    def __iter__(self) -> Iterator[tuple[str | None, Entry]]:
        """Every annotation that has an image and a category, with the image's name."""
        for image_id, entries in self.annotations.items():
            name = self.images.get(image_id)
            for entry in entries:
                yield name, entry


def read_file(path: Path) -> CocoFile:
    data = json_of(path)
    if not isinstance(data, dict):
        raise Unreadable("not a COCO file: expected a JSON object")
    if not any(key in data for key in _LISTS):
        raise Unreadable("not a COCO file: no images, annotations or categories")
    for key in _LISTS:
        if key in data and not isinstance(data[key], list):
            raise Unreadable(f"not a COCO file: {key} is not a list")
    entries = items(data.get("annotations"))
    images = data.get("images")
    held = CocoFile(
        names_in(_named(data.get("categories"), "name")), _named(images, "file_name"), _sizes(images)
    )
    held.total = len(entries)
    held.captions = not held.categories and any("caption" in mapping(entry) for entry in entries)
    for entry in entries:
        if fault := _fault(entry):
            held.skipped[fault] = held.skipped.get(fault, 0) + 1
        else:
            found = mapping(entry)
            held.annotations.setdefault(found["image_id"], []).append(found)
    if mapping(data.get("info")).get("Software") == SOFTWARE and not held.skipped:
        unseen = {
            str(e.get("file_name"))
            for e in map(mapping, items(data.get("images")))
            if NOT_ANNOTATED.items() <= e.items()
        }
        held.empty = [
            n for number, n in held.images.items() if number not in held.annotations and n not in unseen
        ]
    return held


def image_names(files: list[Path]) -> set[str]:
    """What COCO's files call their pictures, all together."""
    names: set[str] = set()
    for path in files:
        with refusing(unsaid):
            names.update(_named(mapping(json_of(path)).get("images"), "file_name").values())
    return names


def _named(entries: object, key: str) -> dict[object, str]:
    """What the ids of these entries stand for: the text that each has as ``key``."""
    found: dict[object, str] = {}
    for entry in map(mapping, items(entries)):
        name, number = entry.get(key), entry.get("id")
        if "id" in entry and isinstance(number, Hashable) and isinstance(name, str):
            found[number] = name
    return found


def _sizes(images: object) -> dict[object, tuple[object, object]]:
    return {
        entry["id"]: (entry.get("width"), entry.get("height"))
        for entry in map(mapping, items(images))
        if "id" in entry and isinstance(entry["id"], Hashable)
    }


def _fault(entry: object) -> str | None:
    if not isinstance(entry, dict):
        return MALFORMED
    for key, reason in (("image_id", NO_IMAGE_ID), ("category_id", NO_CATEGORY)):
        if entry.get(key) is None:
            return reason
        if not isinstance(entry[key], Hashable):
            return MALFORMED
    return None


def opened(path: Path, reading: Reading) -> CocoFile:
    """The file, with its classes looked for in the project's and what it has already left out counted."""
    held = read_file(path)
    reading.skipped, reading.captions = held.skipped, held.captions
    reading.labels = reading.labels.among(held.categories.values())
    return held


def read(files: list[Path], target: Target) -> Iterator[Reading]:
    def read_annotations(path: Path, reading: Reading) -> None:
        held = opened(path, reading)
        for blank in held.empty:
            if found := reading.picture(blank, target.pictures.named, times=0):
                reading.empty.add(found.image_id)
        for name, entry in held:
            shape = partial(_shape, kind=target.kind, entry=entry)
            picture = reading.picture(name or "", reading.target.pictures.named, size=held.size(entry))
            if picture is None:
                continue
            kept = reading.put(held.category(entry), picture, shape, entry.get("attributes"))
            if kept and target.kind.kind in (AnnotationKind.POLYGON, AnnotationKind.POLYLINE):
                reading.leave_out("part of a shape in several parts", times=len(rings_of(entry)) - 1)

    return each(files, target.among({name} for name in image_names(files)), read_annotations)


def _shape(label: str, _picture: ImageRecord, *, kind: AnnotationType, entry: Entry) -> Annotation | None:
    """What the task's type keeps of the annotation, reading only the geometry it holds."""
    if isinstance(kind, ReadsCoco):
        return kind.from_coco(label, entry)
    if kind.kind is AnnotationKind.POLYGON:
        if PLAIN_BOX.items() <= entry.items() and (box := box_of(entry)) is not None:
            return shapes.box(label, *box.xywh)
        held = polygon_of(entry)
        return shapes.kept_by(kind, label, points=held.points if held is not None else None)
    return shapes.kept_by(kind, label, box=box_of(entry))


def box_of(entry: Entry) -> BBox | None:
    """The bbox of an annotation, or None when it has none. Raises on a bad one."""
    values = entry.get("bbox")
    return BBox.from_sequence(numbers(values)) if values else None


def polygon_of(entry: Entry) -> Polygon | None:
    """The largest polygon of an annotation, or None when it has none. Raises when there are only bad ones.

    A crowd's RLE mask (a dict) has no polygon; its bbox still serves box projects.
    """
    usable: list[Polygon] = []
    problem: Exception | None = None
    for ring in rings_of(entry):
        if len(ring) >= 6:
            try:
                usable.append(Polygon.from_flat(numbers(ring)))
            except (ValueError, ValidationFailed) as exc:
                problem = exc
    if problem is not None and not usable:
        raise problem
    return max(usable, key=lambda polygon: polygon.area, default=None)


def rings_of(entry: Entry) -> list[list[object]]:
    """The coordinates of each ring; a file may give a single one without a list around it."""
    rings = items(entry.get("segmentation"))
    return [items(ring) for ring in rings] if rings and isinstance(rings[0], list) else [rings]


def geometry_problem(entry: Entry) -> str | None:
    """None when an annotation has a usable bbox, polygon, polyline or keypoints, else why it is skipped."""
    malformed = False
    for usable in (_has_points, box_of, polygon_of, _is_line):
        try:
            if usable(entry):
                return None
        except (TypeError, ValueError, ValidationFailed):
            malformed = True
    return BAD_GEOMETRY if malformed else NO_GEOMETRY


def _has_points(entry: Entry) -> bool:
    values = entry.get("keypoints")
    if values is None:
        return False
    if not _are_numbers(values) or len(items(values)) % 3 or not values:
        raise ValueError("keypoints are x, y, v triples")
    return True


def _is_line(entry: Entry) -> bool:
    """A polyline is stored as an open segmentation ring: two points are valid."""
    ring = rings_of(entry)[0]
    return len(ring) >= 4 and len(ring) % 2 == 0 and _are_numbers(ring)


def _are_numbers(values: object) -> bool:
    return isinstance(values, list) and all(
        isinstance(value, int | float) and not isinstance(value, bool) for value in values
    )
