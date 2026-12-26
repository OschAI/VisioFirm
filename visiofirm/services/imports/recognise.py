"""Which format a file of annotations is, by what is in it rather than by its suffix alone.

A ``.json`` may be COCO, Label Studio or LabelMe. COCO is what is left: its reader says what is wrong with a
file that is none of them.
"""

from __future__ import annotations

from collections.abc import Collection
from itertools import islice
from pathlib import Path

from visiofirm.annotypes import AnnotationType
from visiofirm.services.imports import coco_text, dota, labelstudio, yolo
from visiofirm.services.imports.files import is_label_png
from visiofirm.services.imports.label_maps import NAMES
from visiofirm.services.imports.values import Unreadable, json_of, lines_of, mapping

_TITLES = {"LABEL_STUDIO": "Label Studio", "LABELME": "LabelMe"}


def readable(kind: AnnotationType) -> frozenset[str]:
    """The formats looked for in files for a task of this type; COCO and YOLO for every type that draws."""
    if kind.importers & {"COCO_TEXT", "MASK"}:
        return kind.importers
    return kind.importers | {"COCO", "YOLO"} if kind.importers else kind.importers


def recognise(path: Path, relative: Path, formats: Collection[str]) -> str | None:
    """The format of ``path``, one of ``formats``; None for a file that holds no annotations for them.

    Raises :class:`Unreadable` for one that cannot be read or is of another format.
    """
    suffix = relative.suffix.lower()
    if suffix == ".json":
        return _of_json(path, formats)
    if suffix == ".txt" and not ("YOLO" in formats and yolo.lists_names(path)):
        return _of_text(path, relative, formats)
    found = {
        ".xml": "PAGE_XML" if "PAGE_XML" in formats else "CVAT_XML",
        ".png": "MASK" if is_label_png(relative) else "",
        ".txt": "YOLO",
        ".names": "YOLO",
        ".yaml": "YOLO",
        ".yml": "YOLO",
    }.get(suffix)
    return found if found in formats else None


def json_format(document: object) -> str:
    """What JSON of a type that draws is."""
    tasks = document if isinstance(document, list) else [document]
    if any(map(labelstudio.is_task, tasks)):
        return "LABEL_STUDIO"
    held = mapping(document)
    if isinstance(held.get("shapes"), list) and any(
        key in held for key in ("imagePath", "imageData", "imageHeight", "imageWidth")
    ):
        return "LABELME"
    return "COCO"


def _of_json(path: Path, formats: Collection[str]) -> str:
    if "MASK" in formats and path.name == NAMES:
        return "MASK"
    document = json_of(path)
    if "COCO_TEXT" in formats:
        if coco_text.is_coco_text(document):
            return "COCO_TEXT"
        raise Unreadable("not a COCO-Text file")
    if document == []:
        raise Unreadable("an empty list, as a Label Studio file without a task")
    found = json_format(document)
    if found not in formats and found in _TITLES:
        raise Unreadable(f"{_TITLES[found]} files are not imported for this task")
    return found


def _of_text(path: Path, relative: Path, formats: Collection[str]) -> str | None:
    if "PADDLEOCR" in formats:
        folders = {part.lower() for part in relative.parts[:-1]}
        if path.name == "rec_gt.txt" or "rec" in folders:
            return None
        if path.name == "det_gt.txt" or ("det" in folders and path.name.endswith("_gt.txt")):
            return "PADDLEOCR"
        return "ICDAR"
    if "DOTA" in formats and any(map(dota.is_line, islice(lines_of(path), 100))):
        return "DOTA"
    return "YOLO" if "YOLO" in formats else None
