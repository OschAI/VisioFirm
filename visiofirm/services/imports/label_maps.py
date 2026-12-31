"""Reading semantic masks: label PNGs, and COCO files whose masks are RLE or polygons.

A PNG's index ``i`` names the class that ``classes.json`` gives it, matched to the project's by name; without
one, index ``i + 1`` is the project's ``classes[i]``. 0 and 255 are unlabelled.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray

from visiofirm.domain import ImageRecord, Mask
from visiofirm.errors import ValidationFailed
from visiofirm.services import semantic
from visiofirm.services.imports.attributes import with_values
from visiofirm.services.imports.coco import image_names, opened
from visiofirm.services.imports.reading import Reading, Target, each, refused
from visiofirm.services.imports.report import (
    BAD_GEOMETRY,
    MALFORMED,
    NO_GEOMETRY,
    NO_MATCHING_IMAGE,
)
from visiofirm.services.imports.values import (
    Entry,
    Unreadable,
    is_within_reach,
    items,
    json_of,
    mapping,
    numbers,
)

NAMES = "classes.json"


def read(files: list[Path], target: Target) -> Iterator[Reading]:
    """The names of the first ``classes.json`` that is a list, then the pictures."""
    names: dict[int, str] = {}
    listed = False

    def read_names(path: Path, reading: Reading) -> None:
        nonlocal listed
        entries = json_of(path)
        if not isinstance(entries, list) or not entries:
            raise Unreadable("not a classes.json: expected a JSON list of classes")
        listed, reading.entries = True, "entries"
        for entry in map(mapping, entries):
            number, name = entry.get("id"), entry.get("name")
            if isinstance(number, int) and isinstance(name, str):
                names[number] = name
                reading.kept += 1
            else:
                reading.skip(MALFORMED)

    lists = [path for path in files if path.name == NAMES]
    pixels = [path for path in files if path.name != NAMES]
    for path in lists:
        if not listed:
            yield from each([path], target, read_names)
    if lists and not listed:
        unread = lists[0].relative_to(target.folder).as_posix()
        yield from refused(pixels, target, f"the order of the classes is not known: {unread} was not read")
        return

    lookup = _lookup(target, names if listed else dict(enumerate(target.classes, start=1)))

    def read_pixels(path: Path, reading: Reading) -> None:
        reading.entries, reading.one_of_many = "label maps", True
        if (picture := target.pictures.of_stem(path.name)) is None:
            reading.skip(NO_MATCHING_IMAGE)
            return
        try:
            indices = semantic.read_label_png(path.read_bytes(), picture.height, picture.width)
        except ValidationFailed as exc:
            raise Unreadable(exc.detail) from exc
        _add(reading, picture, lookup[indices], {})

    yield from each(pixels, target.named_after(pixels), read_pixels)


def _lookup(target: Target, names: dict[int, str]) -> NDArray[np.uint16]:
    """A PNG's index to the project's, which counts its classes from 1."""
    labels = target.names.among(names.values())
    lookup = np.zeros(256, dtype=np.uint16)
    for index in range(1, semantic.VOID):
        if label := labels.match(names.get(index)):
            lookup[index] = target.classes.index(label) + 1
    return lookup


def _add(
    reading: Reading, picture: ImageRecord, label_map: NDArray[np.uint16], values: Mapping[str, object]
) -> None:
    """One mask per class, with the ``values`` of its attributes; a picture without any has none then."""
    schemas = reading.target.schemas
    reading.found[picture.image_id] = [
        with_values(mask, values.get(mask.label), schemas.get(mask.label), reading.leave_out)
        for mask in semantic.split(label_map, reading.target.classes)
    ]


def read_coco(files: list[Path], target: Target) -> Iterator[Reading]:
    return each(files, target.among({name} for name in image_names(files)), _read_masks)


def _read_masks(path: Path, reading: Reading) -> None:
    held = opened(path, reading)
    target = reading.target
    values: dict[int, dict[str, object]] = {}  # those of the first annotation of each class on each picture
    drawn: dict[int, tuple[ImageRecord, NDArray[np.uint16]]] = {}
    for name, entry in held:
        label = reading.labels.match(held.category(entry))
        if not label:
            reading.skip_unlisted(held.category(entry))
            continue
        picture = reading.picture(name or "", target.pictures.named, size=held.size(entry))
        if picture is None:
            continue
        try:
            pixels = _pixels(entry, picture.height, picture.width)
        except (TypeError, ValueError, ValidationFailed):
            reading.skip(BAD_GEOMETRY)
            continue
        if pixels is None:
            reading.skip(NO_GEOMETRY)
            continue
        empty = np.zeros((picture.height, picture.width), dtype=np.uint16)
        _, label_map = drawn.setdefault(picture.image_id, (picture, empty))
        label_map[pixels & (label_map == 0)] = target.classes.index(label) + 1
        if entry.get("attributes"):
            values.setdefault(picture.image_id, {}).setdefault(label, entry["attributes"])
        reading.kept += 1
    for picture, label_map in drawn.values():
        if label_map.any():
            _add(reading, picture, label_map, values.get(picture.image_id, {}))


def _whole(values: object) -> list[int]:
    return [int(value) for value in numbers(values)]


def _pixels(entry: Entry, height: int, width: int) -> NDArray[np.bool_] | None:
    """An annotation's pixels: its uncompressed RLE, or its polygons filled.

    None for compressed RLE, which is not read; runs that miss pixels and odd numbers of coordinates raise.
    """
    drawn = entry.get("segmentation")
    if isinstance(mapping(drawn).get("counts"), list):
        found = Mask.from_values({key: _whole(mapping(drawn).get(key)) for key in ("size", "counts")})
        if (found.height, found.width) != (height, width):
            raise ValueError("a mask of another size than its picture")
        return semantic.decode(found)
    if not items(drawn):
        return None
    rings = items(drawn) if isinstance(items(drawn)[0], list) else [drawn]
    corners = [numbers(ring) for ring in rings]
    if not all(map(is_within_reach, corners)):
        raise ValueError("a polygon far outside of every picture")
    outlines = [np.array(ring, dtype=np.float32).reshape(-1, 2) for ring in corners]
    canvas = np.zeros((height, width), dtype=np.uint8)
    cv2.fillPoly(canvas, [ring.round().astype(np.int32) for ring in outlines if len(ring) >= 3], 1)
    return canvas.astype(bool)
