"""The library that most training programs read COCO with takes the files as they are.

It is no requirement of VisioFirm: the test runs where pycocotools is installed.
"""

from __future__ import annotations

import pytest

from formats.projects import empty_project
from formats.shapes import CLASSES, OBJECTS
from formats.test_round_trip import exported
from visiofirm.domain import Annotation, AnnotationKind, BBox


def test_pycocotools_reads_a_plain_box_among_polygons(tmp_path) -> None:
    coco = pytest.importorskip("pycocotools.coco", reason="pycocotools is not installed")
    repo = empty_project("polygon", "image", CLASSES)
    box = Annotation(CLASSES[0], AnnotationKind.RECT, box=BBox(4, 6, 10, 8))
    polygon = next(a for a in OBJECTS["polygon"][0] if a.polygon is not None)
    repo.annotations.replace(repo.images.named("plain.png").image_id, [box, polygon], user_id=None)
    files = exported(repo, "COCO", tmp_path).rglob("instances_*.json")
    [read] = [read for read in (coco.COCO(str(path)) for path in files) if read.getAnnIds()]

    [plain] = [entry for entry in read.loadAnns(read.getAnnIds()) if entry.get("shape") == "box"]
    assert len(read.getAnnIds()) == 2
    assert plain["bbox"] == [4, 6, 10, 8]
    mask = read.annToMask(plain)
    assert mask.sum() == 80
    assert mask[6:14, 4:14].all()
