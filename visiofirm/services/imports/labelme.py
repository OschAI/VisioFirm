"""Reading LabelMe JSON. Attributes are a shape's ``attributes``, or its ``flags`` when it has none."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from functools import partial
from pathlib import Path

from visiofirm.domain import Annotation, ImageRecord
from visiofirm.services.imports import shapes
from visiofirm.services.imports.reading import Reading, Target, each, refusing, unsaid
from visiofirm.services.imports.report import MALFORMED
from visiofirm.services.imports.values import Entry, Unreadable, items, json_of, mapping, pair
from visiofirm.services.imports.whose import from_file

# By LabelMe's name of a shape, the annotation type that holds it and how it is made.
_SHAPES = {
    "rectangle": ("box", shapes.box_around),
    "box": ("box", shapes.box_around),
    "polygon": ("polygon", shapes.polygon),
    "linestrip": ("polyline", shapes.line),
    "line_strip": ("polyline", shapes.line),
    "polyline": ("polyline", shapes.line),
    "point": ("point", shapes.point),
}


def _names(files: Iterable[Path], folder: Path) -> tuple[set[str], list[set[str]]]:
    """Every class the files name, as there is no list of them; and what each file's picture is called."""
    classes: set[str] = set()
    pictures: list[set[str]] = []
    for path in files:
        with refusing(unsaid):
            document = mapping(json_of(path))
            classes.update(_label(mapping(shape)) for shape in items(document.get("shapes")))
            pictures.append({_image_path(document, path, folder), path.name})
    return classes, pictures


def _image_path(document: Entry, path: Path, folder: Path) -> str:
    """What the file calls its picture."""
    named = document.get("imagePath")
    return from_file(path, folder, named if isinstance(named, str) and named else path.name)


def _label(shape: Entry) -> str:
    return str(shape.get("label") or "")


def read(files: list[Path], target: Target) -> Iterator[Reading]:
    classes, pictures = _names(files, target.folder)
    return each(files, target.among(pictures), _read_shapes, target.names.among(sorted(classes)))


def _read_shapes(path: Path, reading: Reading) -> None:
    document = mapping(json_of(path))
    drawn = document.get("shapes")
    if not isinstance(drawn, list):
        raise Unreadable("not a LabelMe file: no shapes list")
    pictures, named = reading.target.pictures, _image_path(document, path, reading.target.folder)
    picture = pictures.find(named)
    if picture is None and not pictures.is_told(named):  # the picture was renamed, and its file with it
        picture = pictures.of_stem(path.name)
    if picture is not None:
        pictures.check_size(picture, document.get("imageWidth"), document.get("imageHeight"))
    for shape in drawn:
        if not isinstance(shape, dict):
            reading.skip(MALFORMED)
            continue
        values = shape.get("attributes")
        reading.put(
            _label(shape),
            picture,
            partial(_shape, kind=reading.target.kind.key, shape=shape),
            values if values is not None else shape.get("flags"),
        )


def _shape(label: str, _picture: ImageRecord, *, kind: str, shape: Entry) -> Annotation | None:
    if not isinstance(shape.get("points"), list):
        return None
    points = [pair(point) for point in items(shape["points"])]
    holder, make = _SHAPES.get(str(shape.get("shape_type") or "polygon"), ("", shapes.polygon))
    return make(label, points) if shapes.holds(kind, holder) else None
