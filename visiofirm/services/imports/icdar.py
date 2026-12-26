"""Reading ICDAR's text files, of 2013 and 2015."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path

from visiofirm.errors import ValidationFailed
from visiofirm.services.imports.reading import Reading, Target, each
from visiofirm.services.imports.report import BAD_GEOMETRY, MALFORMED, NO_MATCHING_IMAGE
from visiofirm.services.imports.text_regions import Region, add, shape_of
from visiofirm.services.imports.values import Pair, rows_of


def read(files: list[Path], target: Target) -> Iterator[Reading]:
    return each(files, target.named_after(files), _read_lines)


def _read_lines(path: Path, reading: Reading) -> None:
    picture = reading.target.pictures.of_stem(path.name)
    reading.one_of_many = True
    for line in filter(str.strip, rows_of(path)):
        points, text = parse_line(line)
        try:
            shape = shape_of(points)
        except ValidationFailed:
            shape = None
        if picture is None:
            reading.skip(NO_MATCHING_IMAGE, times=bool(points))
        elif shape is None:
            reading.skip(BAD_GEOMETRY if points else MALFORMED)
        else:
            add(reading, picture, Region(shape, text, order=reading.kept + 1))


def parse_line(line: str) -> tuple[list[Pair], str]:
    """Eight coordinates of four corners, or four of a box, then the text; no points when it is neither.

    ICDAR 2015 separates them with commas; 2013 with spaces, or with commas and the text in quotes.
    """
    line = line.strip()
    ways = [(line.split(None, 8), 8), (line.split(None, 4), 4)]
    if line.count(",") >= 8:  # there is one before the text too, even when that is empty
        ways.insert(0, (line.split(",", 8), 8))
    elif line.count(",") >= 4:
        *corners, text = line.split(",", 4)
        ways.append(([*corners, _unquoted(text.strip())], 4))
    for cells, count in ways:
        if len(cells) < count:
            continue
        try:
            values = [float(cell) for cell in cells[:count]]
        except ValueError:
            continue
        return _corners(values), cells[count].strip() if len(cells) > count else ""
    return [], ""


def _unquoted(text: str) -> str:
    return text[1:-1] if len(text) > 1 and text[0] == text[-1] == '"' else text


def _corners(values: Sequence[float]) -> list[Pair]:
    if len(values) == 4:
        left, top, right, bottom = values
        return [(left, top), (right, top), (right, bottom), (left, bottom)]
    return list(zip(values[0::2], values[1::2]))
