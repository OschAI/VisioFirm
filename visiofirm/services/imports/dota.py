"""Reading DOTA's label files.

They match pictures by stem; the corners become the box's centre form and rotation again (the inverse of
:func:`visiofirm.core.geometry.rotated_corners`). The last number of a row marks a hard object: the class's
true/false attribute ``difficult``. For a class without one the mark is dropped, and the report says so.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from functools import partial
from pathlib import Path

from visiofirm.core.geometry import obb_from_corners
from visiofirm.domain import Annotation, BBox, ImageRecord
from visiofirm.services.exports.dota import DIFFICULT
from visiofirm.services.imports import shapes
from visiofirm.services.imports.reading import Reading, Target, each, refusing, unsaid
from visiofirm.services.imports.report import MALFORMED
from visiofirm.services.imports.values import Unreadable, lines_of, text_of

_HEADERS = ("imagesource:", "gsd:")  # DOTA 1.0's, which are no annotations


def is_line(line: str) -> bool:
    """Eight coordinates, a class name, then a difficult flag; or a header."""
    return _row(line) is not None or line.startswith(_HEADERS)


def _row(line: str) -> tuple[list[float], str, bool] | None:
    cells = line.split()
    if len(cells) != 10:
        return None
    try:
        corners = [float(cell) for cell in cells[:8]]
    except ValueError:
        return None
    return corners, cells[8], cells[9] != "0"


def _class_names(files: Iterable[Path]) -> set[str]:
    """Every class the label files name: there is a file per image, and no list of them."""
    names: set[str] = set()
    for path in files:
        with refusing(unsaid):
            names.update(row[1] for row in map(_row, lines_of(path)) if row is not None)
    return names


def read(files: list[Path], target: Target) -> Iterator[Reading]:
    names = target.names.among(sorted(_class_names(files)))
    return each(files, target.named_after(files), _read_labels, names)


def _read_labels(path: Path, reading: Reading) -> None:
    lines = [
        line for line in text_of(path).splitlines() if line.strip() and not line.lstrip().startswith("#")
    ]
    if lines and not any(map(is_line, lines)):
        raise Unreadable("not a DOTA label file")
    picture = reading.target.pictures.of_stem(path.name)
    unkept = 0
    for line in lines:
        if (row := _row(line)) is None:
            reading.skip(MALFORMED, times=":" not in line)
            continue
        corners, name, difficult = row
        schema = reading.target.schemas.get(reading.labels.match(name) or "")
        has_mark = schema is not None and any(defn.key == DIFFICULT for defn in schema.attributes)
        values = {DIFFICULT: difficult} if has_mark else None
        if reading.put(name, picture, partial(_shape, corners=corners), values):
            unkept += difficult and not has_mark
    if unkept:
        marks = "mark" if unkept == 1 else "marks"
        reading.notes.append(
            f"{unkept} difficult {marks} dropped: the class has no true/false attribute 'difficult'"
        )


def _shape(label: str, _picture: ImageRecord, *, corners: list[float]) -> Annotation:
    upright, rotation = obb_from_corners(corners)
    return shapes.turned_box(label, BBox(*upright), rotation)
