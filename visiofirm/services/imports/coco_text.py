"""Reading COCO-Text JSON."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

from visiofirm.domain import BBox, Polygon
from visiofirm.errors import ValidationFailed
from visiofirm.services.imports.coco import image_names
from visiofirm.services.imports.reading import Reading, Target, each
from visiofirm.services.imports.report import BAD_GEOMETRY
from visiofirm.services.imports.text_regions import Places, Region, add, shape_of
from visiofirm.services.imports.values import Entry, Pair, items, json_of, mapping, numbers, pair

_OF_TEXTS = ("utf8_string", "text", "polygon", "reading_order")


def is_coco_text(document: object) -> bool:
    """COCO whose annotations have what only texts have."""
    entries = map(mapping, items(mapping(document).get("annotations")))
    return any(key in entry for entry in entries for key in _OF_TEXTS)


def read(files: list[Path], target: Target) -> Iterator[Reading]:
    return each(files, target.among({name} for name in image_names(files)), _read_regions)


def _read_regions(path: Path, reading: Reading) -> None:
    document = mapping(json_of(path))
    images = _by_id(document.get("images"))
    categories = _by_id(document.get("categories"))
    places: defaultdict[int, Places] = defaultdict(Places)
    for entry in map(mapping, items(document.get("annotations"))):
        image = images.get(_id(entry.get("image_id")), {"file_name": entry.get("file_name")})
        size = image.get("width"), image.get("height")
        name = str(image.get("file_name") or "")
        picture = reading.picture(name, reading.target.pictures.named, size=size)
        if picture is None:
            continue
        text = entry.get("utf8_string", entry.get("text"))
        shape = _shape(entry)
        if shape is None:
            reading.skip(BAD_GEOMETRY)
            continue
        category = categories.get(_id(entry.get("category_id")), {}).get("name")
        region = Region(
            shape,
            str(text) if text is not None else "",
            name=category if isinstance(category, str) else None,
            order=places[picture.image_id].take(entry.get("reading_order")),
            meta={key: entry.get(key) for key in ("language", "script", "legibility", "granularity")},
        )
        add(reading, picture, region)


def _by_id(entries: object) -> dict[str, Entry]:
    return {_id(entry.get("id")): entry for entry in map(mapping, items(entries))}


def _id(value: object) -> str:
    """An id as a key, whatever it is: 1 and "1" are not the same."""
    return repr(value)


def _shape(entry: Entry) -> BBox | Polygon | None:
    """The outline if it can be read, else the box; None for neither."""
    points = _outline(entry.get("polygon", entry.get("segmentation")))
    try:
        if found := shape_of(points):
            return found
    except ValidationFailed:
        return None
    try:
        return BBox.from_sequence(numbers(entry.get("bbox")))
    except (ValueError, ValidationFailed):
        return None


def _outline(value: object) -> list[Pair]:
    """The points of ``[x1, y1, ...]``, ``[[x1, y1, ...]]``, ``[[x, y], ...]`` or ``[[[x, y], ...]]``."""
    ring = items(value)
    first = items(ring[0]) if ring else []
    if first and (len(first) >= 6 or isinstance(first[0], list)):
        ring = first
    try:
        if ring and isinstance(ring[0], list):
            return [pair(point) for point in ring]
        flat = numbers(ring)
    except ValueError:
        return []
    return list(zip(flat[0::2], flat[1::2]))
