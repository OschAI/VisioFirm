"""Unit tests for the COCO, YOLO and classes.json parsers on unexpected files."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from visiofirm.domain import BBox, Polygon
from visiofirm.errors import ValidationFailed
from visiofirm.services.imports.coco import box_of, geometry_problem, polygon_of, read_file
from visiofirm.services.imports.report import BAD_GEOMETRY, MALFORMED, NO_CATEGORY, NO_GEOMETRY, NO_IMAGE_ID
from visiofirm.services.imports.values import Unreadable
from visiofirm.services.imports.yolo import read_names


def _write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.write_text(text, encoding="utf-8")
    return path


def test_coco_caption_entries_are_counted_not_kept(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "captions.json",
        json.dumps(
            {
                "images": [{"id": 1, "file_name": "im0.png"}],
                "annotations": [
                    {"id": i, "image_id": 1, "caption": "A car in a street."} for i in range(1, 4)
                ],
            }
        ),
    )
    parser = read_file(path)
    assert parser.captions is True
    assert parser.total == 3
    assert parser.skipped == {NO_CATEGORY: 3}
    assert list(parser) == []


def test_coco_tolerates_malformed_entries_and_keeps_good_ones(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "mixed.json",
        json.dumps(
            {
                "images": [{"id": 1, "file_name": "im0.png"}],
                "categories": [{"id": 1, "name": "car"}],
                "annotations": [
                    "not an object",
                    {"image_id": 1, "bbox": [0, 0, 10, 10]},
                    {"category_id": 1, "bbox": [0, 0, 10, 10]},
                    {"image_id": 1, "category_id": [], "bbox": [0, 0, 10, 10]},
                    {"image_id": 1, "category_id": 1, "bbox": [10, 20, 30, 40]},
                ],
            }
        ),
    )
    parser = read_file(path)
    assert parser.total == 5
    assert parser.skipped == {MALFORMED: 2, NO_CATEGORY: 1, NO_IMAGE_ID: 1}
    assert [(name, parser.category(entry), entry["bbox"]) for name, entry in parser] == [
        ("im0.png", "car", [10, 20, 30, 40])
    ]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("{", "malformed JSON"),
        ("[]", "expected a JSON object"),
        ('"text"', "expected a JSON object"),
        ('{"foo": 1}', "no images, annotations or categories"),
        ('{"annotations": {}}', "annotations is not a list"),
    ],
)
def test_coco_rejects_malformed_or_unrecognisable_files(tmp_path: Path, content: str, message: str) -> None:
    path = _write(tmp_path, "file.json", content)
    with pytest.raises(Unreadable, match=message):
        read_file(path)


def test_coco_geometry_helpers_handle_bad_and_missing_values() -> None:
    assert box_of({}) is None
    assert box_of({"bbox": [10, 20, 30, 40]}) == BBox(10, 20, 30, 40)
    for bad in ([10, 10, 30, 0], [10, 10, None, 20], [10, 10, "wide", 20], [10, 10]):
        with pytest.raises((TypeError, ValueError, ValidationFailed)):
            box_of({"bbox": bad})

    points = [0, 0, 10, 0, 10, 10]
    assert polygon_of({"segmentation": [points]}) == Polygon(tuple(points))
    assert polygon_of({"segmentation": points}) == Polygon(tuple(points))
    assert polygon_of({"segmentation": {"counts": [1, 2], "size": [2, 2]}}) is None
    assert polygon_of({"segmentation": [0, 1, 2]}) is None
    with pytest.raises((TypeError, ValueError, ValidationFailed)):
        polygon_of({"segmentation": [[*points, 10]]})

    assert geometry_problem({}) == NO_GEOMETRY
    assert geometry_problem({"bbox": [10, 20, 30, 40]}) is None
    assert geometry_problem({"segmentation": [[*points, 10]]}) == BAD_GEOMETRY
    assert geometry_problem({"bbox": [1, 2, 0, 4], "segmentation": [points]}) is None


def test_yolo_config_names_as_list_or_mapping(tmp_path: Path) -> None:
    listed = _write(tmp_path, "list.yaml", "names: [person, car]\n")
    assert read_names(listed) == {0: "person", 1: "car"}

    mapped = _write(tmp_path, "map.yaml", "names:\n  '0': person\n  1: car\n")
    assert read_names(mapped) == {0: "person", 1: "car"}


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("names: [person, car\n", "malformed YAML"),
        ("- person\n- car\n", "expected a mapping"),
        ("path: .\n", "no class names"),
        ("names: []\n", "missing class names"),
        ("names: person\n", "no class names"),
    ],
)
def test_yolo_config_rejects_unusable_files(tmp_path: Path, content: str, message: str) -> None:
    path = _write(tmp_path, "data.yaml", content)
    with pytest.raises(Unreadable, match=message):
        read_names(path)
