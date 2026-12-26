"""What the seeded projects have no room for: DOTA's marks and names, turned boxes, and proposals beside work."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from formats.projects import empty_project
from formats.rows import Row, rows
from formats.shapes import FORMULA, RESEARCH, TWO_LINES
from formats.test_round_trip import exported
from visiofirm.core.fields import dump_values
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.schemas import RejectedFile
from visiofirm.services.imports.project import import_annotations

PLAIN = "plain.png"


def _turned(label: str, rotation: float = 30.0, **values: bool) -> Annotation:
    drawn = dump_values(values) if values else None
    return Annotation(label, AnnotationKind.OBBOX, box=BBox(8, 8, 12, 5), rotation=rotation, attributes=drawn)


def _with(kind: str, objects: list[Annotation], classes: list[str]) -> ProjectRepository:
    repo = empty_project(kind, "image", classes)
    repo.annotations.replace(repo.images.named(PLAIN).image_id, objects, user_id=None)
    return repo


def _read_into(kind: str, classes: list[str], folder: Path) -> list[Row]:
    repo = empty_project(kind, "image", classes)
    import_annotations(repo, folder)
    return rows(repo)[PLAIN]


@pytest.mark.parametrize("name", ["DOTA", "LABEL_STUDIO", "YOLO"])
@pytest.mark.parametrize("rotation", [0.0, 30.0, -45.0, 90.0])
def test_a_box_comes_back_as_it_was_turned(name: str, rotation: float, tmp_path) -> None:
    folder = exported(_with("obb", [_turned(TWO_LINES, rotation)], [TWO_LINES]), name, tmp_path)
    (found,) = _read_into("obb", [TWO_LINES], folder)
    assert found["box"] == pytest.approx([8, 8, 12, 5])
    assert found.get("rotation", 0.0) == pytest.approx(rotation, abs=1e-6)


def test_dotas_mark_is_the_classs_own_attribute(tmp_path) -> None:
    """The mark travels with a true/false attribute named difficult, and is 0 without one."""
    repo = _with("obb", [_turned(FORMULA, difficult=True), _turned(FORMULA, difficult=False)], [FORMULA])
    folder = exported(repo, "DOTA", tmp_path)
    (written,) = [path.read_text().splitlines() for path in folder.rglob("plain.txt")]
    assert [row.split()[-1] for row in written] == ["1", "0"]
    marks = [row["attributes"] for row in _read_into("obb", [FORMULA], folder)]
    assert marks == [{"difficult": True}, {"difficult": False}]


def test_a_mark_that_the_class_has_no_attribute_for_is_reported(tmp_path) -> None:
    (tmp_path / "plain.txt").write_text("8 8 20 8 20 13 8 13 ship 1\n", encoding="utf-8")
    rejected: list[RejectedFile] = []
    repo = empty_project("obb", "image", ["ship"])
    assert import_annotations(repo, tmp_path, rejected=rejected) == 1
    assert "attributes" not in rows(repo)[PLAIN][0]
    assert [file.reason.split(":")[0] for file in rejected] == ["1 difficult mark dropped"]


@pytest.mark.parametrize("name", ["small vehicle", "small\tvehicle", "small\nvehicle"])
def test_dota_writes_a_name_as_one_token_and_reads_it_back(name: str, tmp_path) -> None:
    """A row is ten space-separated tokens: a name of two words would lose its object."""
    folder = exported(_with("obb", [_turned(name)], [name]), "DOTA", tmp_path)
    (written,) = [path.read_text().split() for path in folder.rglob("plain.txt")]
    assert written[8:] == ["small_vehicle", "0"]
    assert [row["class"] for row in _read_into("obb", [name], folder)] == [name]


def test_proposals_alone_do_not_replace_a_persons_work(tmp_path) -> None:
    repo = _with("box", [Annotation(RESEARCH, AnnotationKind.RECT, box=BBox(1, 2, 3, 4))], [RESEARCH])
    value = {"x": 50, "y": 25, "width": 25, "height": 25, "rectanglelabels": [RESEARCH]}
    result = [{"type": "rectanglelabels", "value": value}]
    task = {
        "data": {"image": f"/data/local-files/?d={PLAIN}"},
        "predictions": [{"score": 0.7, "result": result}],
    }
    (tmp_path / "predictions.json").write_text(json.dumps([task]), encoding="utf-8")
    for _ in range(2):
        assert import_annotations(repo, tmp_path) == 1
    image_id = repo.images.named(PLAIN).image_id
    (work,), (proposal,) = (repo.annotations.of_image(image_id, predictions=p) for p in (False, True))
    assert work.box == BBox(1, 2, 3, 4)
    assert (proposal.box, proposal.confidence) == (BBox(16, 6, 8, 6), 0.7)


@pytest.mark.parametrize("name", ["COCO_TEXT", "ICDAR_2015", "PAGE_XML", "PADDLEOCR"])
def test_a_text_of_a_project_without_classes_is_a_text(name: str, tmp_path) -> None:
    text = Annotation("text", AnnotationKind.RECT, box=BBox(1, 2, 9, 4), text="Main St", reading_order=1)
    folder = exported(_with("text_region", [text], []), name, tmp_path)
    (found,) = _read_into("text_region", [], folder)
    assert (found["class"], found["text"], found["reading order"]) == ("text", "Main St", 1)
