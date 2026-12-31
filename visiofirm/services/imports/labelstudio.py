"""Reading Label Studio JSON; annotations stay human, predictions stay predictions.

A task's ``data.image`` may be a local-files path, a URL or a plain filename: its last part names the picture.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator
from contextlib import suppress
from dataclasses import replace
from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from visiofirm.core.geometry import rotated_corners
from visiofirm.domain import Annotation, AnnotationKind, ImageRecord
from visiofirm.services.imports import shapes
from visiofirm.services.imports.reading import Reading, Target, each, refusing, unsaid
from visiofirm.services.imports.report import MALFORMED
from visiofirm.services.imports.values import Entry, Pair, items, json_of, mapping, number, pair
from visiofirm.services.imports.whose import Pictures, Unsure

_LABELS = ("rectanglelabels", "polygonlabels", "keypointlabels", "polylinelabels", "labels")
# By the type of a region, the annotation types that hold it.
_HOLDERS = {
    "rectanglelabels": ("box", "obb", "polygon"),
    "rectangle": ("box", "obb", "polygon"),
    "polygonlabels": ("polygon",),
    "polygon": ("polygon",),
    "polyline": ("polyline",),
    "keypointlabels": ("point",),
    "keypoint": ("point",),
    "choices": ("classification",),
}


def is_task(entry: object) -> bool:
    task = mapping(entry)
    has_work = any(isinstance(task.get(key), list) for key in ("annotations", "predictions", "result"))
    return isinstance(task.get("data"), dict) and has_work


def read(files: list[Path], target: Target) -> Iterator[Reading]:
    addresses: set[str] = set()
    for path in files:
        with refusing(unsaid):
            addresses.update(_address(mapping(task), target.pictures) for task in _tasks(path))
    named = target.among({address} for address in addresses)
    return each(files, named, partial(_read_tasks, pictures=target.pictures))


def _tasks(path: Path) -> list[object]:
    document = json_of(path)
    return document if isinstance(document, list) else [document]


def _address(task: Entry, pictures: Pictures) -> str:
    """The first of what the task may mean by its picture that is one of the project, or fits several."""
    for name in _image_names(task):
        try:
            if pictures.named(name):
                return name
        except Unsure:
            return name
    return ""


def _read_tasks(path: Path, reading: Reading, *, pictures: Pictures) -> None:
    tasks = _tasks(path)
    reading.labels = reading.labels.among(_class_names(tasks))
    for task in tasks:
        if not isinstance(task, dict):
            reading.skip(MALFORMED)
            continue
        address = _address(task, pictures)
        for key in ("annotations", "predictions"):
            for entry in items(task.get(key)):
                regions = mapping(entry).get("result")
                if not isinstance(regions, list):
                    reading.skip(MALFORMED)
                elif picture := reading.picture(
                    address, reading.target.pictures.named, times=len(regions), size=_size(regions)
                ):
                    score = mapping(entry).get("score")
                    for region in regions:
                        _put(reading, picture, region, score, proposed=key == "predictions")


def _size(regions: list[object]) -> tuple[object, object]:
    """The width and height that the first region with them gives the picture."""
    sizes = ((held.get("original_width"), held.get("original_height")) for held in map(mapping, regions))
    return next((size for size in sizes if None not in size), (None, None))


def _put(reading: Reading, picture: ImageRecord, region: object, score: object, *, proposed: bool) -> None:
    held = mapping(region)
    if not isinstance(held.get("value"), dict):
        reading.skip(MALFORMED)
        return
    confidence = _confidence(held.get("score", score)) if proposed else None
    if confidence is not None and math.isnan(confidence):
        reading.skip(MALFORMED)
        return
    shape = partial(_shape, kind=reading.target.kind.key, region=held, confidence=confidence)
    reading.put(_label(held), picture, shape, mapping(held.get("meta")).get("attributes"))


def _confidence(score: object) -> float:
    """Sure when the file says nothing that is a number."""
    try:
        return min(1.0, max(0.0, number(score)))
    except ValueError:
        return 1.0


def _image_names(task: Entry) -> Iterator[str]:
    """What the task may mean by its picture, the surest first."""
    data = mapping(task.get("data"))
    named = [data.get(key) for key in ("filename", "image", "image_url", "imageUrl", "file")]
    for value in (*named, *data.values()):
        if isinstance(value, str) and value.strip():
            yield from _last_parts(value)


def _last_parts(address: str) -> Iterator[str]:
    """The file that an address names; as it stands too, for one that was written without escaping its name."""
    with suppress(ValueError):  # such as half an IPv6 address
        parsed = urlparse(address)
        yield from parse_qs(parsed.query).get("d", ())
        yield unquote(parsed.path)
    yield address


def _label(region: Entry) -> str | None:
    value = mapping(region.get("value"))
    keys = ("choices",) if region.get("type") == "choices" else _LABELS
    return next((str(labels[0]) for key in keys if (labels := items(value.get(key)))), None)


def _class_names(tasks: Iterable[object]) -> Iterator[str]:
    """The class names of a file's regions."""
    for task in map(mapping, tasks):
        for entry in (*items(task.get("annotations")), *items(task.get("predictions"))):
            yield from filter(None, map(_label, map(mapping, items(mapping(entry).get("result")))))


def _shape(
    label: str, picture: ImageRecord, *, kind: str, region: Entry, confidence: float | None
) -> Annotation | None:
    drawn = str(region.get("type") or "")
    if kind not in _HOLDERS.get(drawn, ()):
        return None
    found = _placed(label, kind, mapping(region["value"]), picture.width, picture.height)
    if found is None or confidence is None:
        return found
    return replace(found, confidence=confidence, origin="import")


def _placed(label: str, kind: str, value: Entry, width: int, height: int) -> Annotation | None:
    """The shape, whose numbers are percentages of the picture."""

    def pixels(point: Pair) -> Pair:
        return point[0] / 100.0 * width, point[1] / 100.0 * height

    if kind == "classification":
        return Annotation(label=label, kind=AnnotationKind.CLASSIFICATION)
    if kind == "polyline" or (kind == "polygon" and "points" in value):
        points = value.get("points")
        if not isinstance(points, list):
            raise ValueError("points must be a list")
        make = shapes.polygon if kind == "polygon" else shapes.line
        return make(label, [pixels(pair(point)) for point in points])
    place = pixels((number(value.get("x", 0.0)), number(value.get("y", 0.0))))
    if kind == "point":
        return shapes.point(label, [place])
    size = pixels((number(value.get("width", 0.0)), number(value.get("height", 0.0))))
    upright = shapes.box(label, *place, *size)
    rotation = number(value.get("rotation") or 0.0)
    if kind == "box" or upright.box is None or (kind == "polygon" and not rotation):
        return upright
    turned = shapes.turned_box(label, upright.box, rotation)
    if kind == "obb":
        return turned
    corners = rotated_corners(turned)
    return shapes.polygon(label, list(zip(corners[0::2], corners[1::2])))
