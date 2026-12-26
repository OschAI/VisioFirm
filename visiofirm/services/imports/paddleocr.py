"""Reading PaddleOCR's detection labels: a picture per line, its path, a tab and its texts as JSON."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

from visiofirm.errors import ValidationFailed
from visiofirm.services.imports.reading import Reading, Target, each, refusing, unsaid
from visiofirm.services.imports.report import BAD_GEOMETRY, MALFORMED
from visiofirm.services.imports.text_regions import Places, Region, add, shape_of
from visiofirm.services.imports.values import Unreadable, items, json_in, mapping, pair, rows_of


def read(files: list[Path], target: Target) -> Iterator[Reading]:
    return each(files, target.among({name} for name in _picture_names(files)), _read_pictures)


def _picture_names(files: list[Path]) -> set[str]:
    names: set[str] = set()
    for path in files:
        with refusing(unsaid):
            names.update(name for name, tab, _ in (line.partition("\t") for line in rows_of(path)) if tab)
    return names


def _read_pictures(path: Path, reading: Reading) -> None:
    places: defaultdict[int, Places] = defaultdict(Places)
    for line in rows_of(path):
        name, tab, texts = line.partition("\t")
        if not tab:
            continue
        try:
            entries = json_in(texts)
        except Unreadable:
            entries = None
        if isinstance(entries, dict):
            entries = [entries]
        if not isinstance(entries, list):
            reading.skip(MALFORMED)
            continue
        picture = reading.picture(name, reading.target.pictures.named, times=len(entries))
        if picture is None:
            continue
        for entry in map(mapping, entries):
            points = items(entry.get("points"))
            try:
                shape = shape_of([pair(point) for point in points])
            except (ValueError, ValidationFailed):
                shape = None
            if shape is None:
                reading.skip(BAD_GEOMETRY)
                continue
            text = str(entry.get("transcription", entry.get("text", "")))
            add(reading, picture, Region(shape, text, order=places[picture.image_id].take()))
