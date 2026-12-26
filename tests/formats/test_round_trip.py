"""An export read back into an empty project of the same type gives the same objects.

What a format cannot carry is in ``LOST``; what became of it, value by value, is in ``golden/read_back``.
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import pytest

from formats.golden import compare, names_in
from formats.projects import empty_project, seeded
from formats.rows import Row, rows
from formats.shapes import CLASSES
from formats.written import laid_out
from visiofirm.annotypes import all_types, export_formats
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Media
from visiofirm.exporter import VFExporter
from visiofirm.services.imports.project import import_annotations

# Formats that VisioFirm writes and does not read, for any type.
WRITTEN_ONLY = {
    "COCO_SEG_VIDEO", "COCO_VIDEO", "CSV", "JSONL", "KITTI_3D", "MASK_SEQUENCE", "MASK_VIDEO",
    "MOT", "NUSCENES", "PASCAL_VOC", "TXT",
}  # fmt: skip
# These are read by the name of the family, or although the type does not list them.
READ_AS = {"ICDAR_2013": "ICDAR", "ICDAR_2015": "ICDAR"}
_WORDS = {"text", "class", "script", "language", "legibility", "granularity"}
_TURNED = {"kind", "box", "polygon", "rotation"}  # a turned box comes back as a polygon of four corners
_NO_PLACE = "reading order"  # a text that had no place in the order has one, the last
# By type and format, what is not the same afterwards. A proposal of a model is not work: it is in none
# but Label Studio's.
LOST: dict[tuple[str, str], set[str]] = {
    ("box-image", "COCO"): {"proposals"},
    ("box-image", "CVAT_XML"): {"proposals"},
    ("box-image", "LABELME"): {"proposals"},
    ("box-image", "LABEL_STUDIO"): set(),
    ("box-image", "YOLO"): {"proposals", "attributes"},
    ("obb-image", "DOTA"): {"proposals", "attributes"},  # all but "difficult"
    ("obb-image", "LABEL_STUDIO"): set(),
    ("obb-image", "YOLO"): {"proposals", "attributes"},
    ("polygon-image", "COCO"): {"proposals"},
    ("polygon-image", "CVAT_XML"): {"proposals"},
    ("polygon-image", "LABELME"): {"proposals"},
    ("polygon-image", "LABEL_STUDIO"): set(),
    ("polygon-image", "YOLO"): {
        "proposals",
        "attributes",
        "kind",
        "box",
        "polygon",
    },  # a plain box is an outline
    ("classification-image", "LABEL_STUDIO"): set(),
    ("mask-image", "COCO"): {"proposals", "mask"},  # a pixel of two masks is the first class's
    ("mask-image", "MASK"): {"proposals", "mask", "attributes"},
    ("keypoints-image", "COCO"): {"proposals", "geometry"},  # a box around the points is now a drawn one
    ("keypoints-image", "CVAT_XML"): {"proposals", "geometry", "box"},  # the drawn box is gone
    ("keypoints-image", "YOLO"): {"proposals", "geometry", "attributes"},
    ("polyline-image", "COCO"): {"proposals"},
    ("polyline-image", "CVAT_XML"): {"proposals"},
    ("polyline-image", "LABELME"): {"proposals"},
    ("polyline-image", "LABEL_STUDIO"): set(),
    ("point-image", "COCO"): {"proposals"},
    ("point-image", "CVAT_XML"): {"proposals"},
    ("point-image", "LABELME"): {"proposals"},
    ("point-image", "LABEL_STUDIO"): set(),
    # The text of an illegible region is written as ###, and the reader's confidence by none of them.
    ("text_region-image", "COCO_TEXT"): {"proposals", "text", "confidence", _NO_PLACE} | _TURNED,
    ("text_region-image", "PAGE_XML"): {"proposals", "text", "confidence", _NO_PLACE} | _TURNED,
    ("text_region-image", "ICDAR_2013"): {"proposals", "confidence", _NO_PLACE} | _TURNED | _WORDS,
    ("text_region-image", "ICDAR_2015"): {"proposals", "confidence", _NO_PLACE} | _TURNED | _WORDS,
    ("text_region-image", "PADDLEOCR"): {"proposals", "confidence", _NO_PLACE} | _TURNED | _WORDS,
    # An object of no track gets a track of its own, and an attribute without a value its default.
    ("box-video", "CVAT_XML"): {"proposals", "track", "attributes"},
    ("polygon-video", "CVAT_XML"): {"proposals", "track", "attributes"},
    ("keypoints-video", "CVAT_XML"): {"proposals", "track", "attributes"},
}


def _round_trips() -> Iterator[tuple[str, Media, str]]:
    for kind in all_types():
        for media in sorted(kind.media):
            for name in export_formats(kind, media):
                if READ_AS.get(name, name) in kind.importers and (media != "video" or name == "CVAT_XML"):
                    yield kind.key, media, name


ROUND_TRIPS = list(_round_trips())


def exported(repo: ProjectRepository, name: str, folder: Path) -> Path:
    archive = VFExporter(project=repo, path=str(folder), format=name).export()
    with zipfile.ZipFile(archive) as opened:
        opened.extractall(folder / "read")
    return folder / "read"


def _quote_names(folder: Path) -> None:
    """Write the pictures' names into a Label Studio file as Label Studio does."""
    for path in folder.rglob("labelstudio_*.json"):
        text = path.read_text(encoding="utf-8")
        text = re.sub(r"(\?d=)([^\"]+)", lambda found: found[1] + quote(found[2]), text)
        path.write_text(text, encoding="utf-8")


def _changes(before: dict[str, list[Row]], after: dict[str, list[Row]]) -> Iterator[tuple[str, str, str]]:
    """What is not as it was: where, what of the object, and from what to what."""
    for item in sorted(before.keys() | after.keys()):
        old, new = before.get(item, []), after.get(item, [])
        for place in range(max(len(old), len(new))):
            was = old[place] if place < len(old) else {}
            now = new[place] if place < len(new) else {}
            where = f"{item}, object {place + 1}"
            if not was or not now:
                what = "proposals" if item.endswith("proposed") else "objects"
                yield where, what, "is gone" if was else f"is new: {laid_out(now)}"
                continue
            for what in sorted(was.keys() | now.keys()):
                if was.get(what) != now.get(what):
                    yield where, what, f"{laid_out(was.get(what))}\n  -> {laid_out(now.get(what))}"


def _in_the_order_written(kind: str, media: Media, held: dict[str, list[Row]]) -> None:
    """Tracks and masks are written class by class, texts in their reading order."""
    for objects in held.values():
        if media == "video" or kind == "mask":
            objects.sort(key=lambda row: str(row["class"]))
        elif kind == "text_region":
            objects.sort(key=lambda row: float(row.get("reading order", "inf")))


@pytest.mark.parametrize(("kind", "media", "name"), ROUND_TRIPS)
def test_what_is_exported_comes_back(kind: str, media: Media, name: str, tmp_path) -> None:
    before = seeded(kind, media)
    folder = exported(before, name, tmp_path)
    if name == "LABEL_STUDIO":
        _quote_names(folder)
    after = empty_project(kind, media, CLASSES[::-1])  # a class is found by its name, not its place
    rejected = []
    images = import_annotations(after, folder, rejected=rejected)

    old, new = rows(before), rows(after)
    _in_the_order_written(kind, media, old)
    if kind != "text_region":
        _in_the_order_written(kind, media, new)
    changes = list(_changes(old, new))
    asked = (f"{kind}-{media}", name)
    assert {what for _, what, _ in changes} == LOST[asked]
    text = [f"{images} pictures or frames", *(f"{file.filename}: {file.reason}" for file in rejected)]
    text += [f"{where}, {what}: {change}" for where, what, change in changes]
    compare(f"read_back/{kind}-{media}/{name}", "\n".join(text) + "\n")


def test_there_is_no_text_of_a_round_trip_that_is_gone() -> None:
    assert names_in("read_back") == {f"{kind}-{media}/{name}" for kind, media, name in ROUND_TRIPS}


def test_what_is_written_only_is_known() -> None:
    """A format that gets a reader is a round trip from then on."""
    read = {name for kind in all_types() for name in kind.importers}
    names = {name for kind in all_types() for media in kind.media for name in export_formats(kind, media)}
    assert {name for name in names if READ_AS.get(name, name) not in read} == WRITTEN_ONLY
