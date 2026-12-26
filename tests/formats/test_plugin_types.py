"""Types of other packages: with exports of their own, and built on VisioFirm's."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from formats.projects import empty_project
from formats.shapes import CLASSES, FORMULA
from visiofirm import annotypes
from visiofirm.annotypes import AnnotationType, ExportJob, TaskExporter, get_type
from visiofirm.annotypes.builtin import BoxType
from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.errors import ValidationFailed
from visiofirm.exporter import VFExporter
from visiofirm.services.annotation_tasks import annotation_types


def _count(job: ExportJob) -> io.BytesIO:
    """A plugin's own format: how many pictures it is of, and how many classes the task has."""
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        pictures = [path for paths in (job.splits or {}).values() for path in paths]
        archive.writestr("count.txt", f"{len(pictures)} of {len(job.repo.classes.names())} classes")
    packed.seek(0)
    return packed


class CarBox(BoxType):
    """Built on VisioFirm's own type, and says nothing of formats."""

    key, label = "car_box", "Car"


class Borrowing(BoxType):
    """Its own format, its own COCO, and VisioFirm's YOLO taken from the registry."""

    key, label = "borrowing", "Borrowing"

    def __init__(self) -> None:
        own = TaskExporter(frozenset({"image"}), _count)
        self.exporters = {"COUNT": own, "COCO": own, "YOLO": get_type("box").exporters["YOLO"]}


@pytest.fixture
def registered(monkeypatch: pytest.MonkeyPatch) -> dict[str, AnnotationType]:
    get_type("box")  # VisioFirm's own first, as when an installed plugin is loaded
    for kind in (CarBox(), Borrowing()):
        monkeypatch.setitem(annotypes._types, kind.key, kind)
    return annotypes._types


def _exported(kind: str, name: str, folder: Path) -> dict[str, bytes]:
    repo = empty_project(kind, "image", CLASSES)
    drawn = [Annotation(FORMULA, AnnotationKind.RECT, box=BBox(1, 1, 5, 4))]
    repo.annotations.replace(repo.images.named("plain.png").image_id, drawn, user_id=None)
    folder.mkdir()
    written = VFExporter(project=repo, path=folder, format=name).export()
    with zipfile.ZipFile(written) as archive:
        return {member: archive.read(member) for member in archive.namelist() if not member.endswith(".json")}


@pytest.mark.usefixtures("registered")
@pytest.mark.parametrize("name", ["YOLO", "PASCAL_VOC", "CVAT_XML", "CSV"])
def test_a_type_built_on_a_box_exports_as_a_box_does(name: str, tmp_path: Path) -> None:
    assert (
        _exported("car_box", name, tmp_path / "car").keys() == _exported("box", name, tmp_path / "b").keys()
    )


@pytest.mark.usefixtures("registered")
def test_the_types_that_are_listed_have_their_formats() -> None:
    listed = {kind.key: kind.export_formats for kind in annotation_types()}
    assert listed["car_box"] == listed["box"]
    assert {"COCO", "YOLO", "MOT", "CVAT_XML"} <= listed["car_box"].keys()
    assert listed["borrowing"] == {"COUNT": ["image"], "COCO": ["image"], "YOLO": ["image"]}


@pytest.mark.usefixtures("registered")
@pytest.mark.parametrize("name", ["COUNT", "COCO"])
def test_a_plugin_writes_its_own_formats(name: str, tmp_path: Path) -> None:
    expected = {"count.txt": f"1 of {len(CLASSES)} classes".encode()}
    assert _exported("borrowing", name, tmp_path / "own") == expected


@pytest.mark.usefixtures("registered")
def test_a_plugin_takes_one_of_ours_and_no_other(tmp_path: Path) -> None:
    assert any(member.endswith(".txt") for member in _exported("borrowing", "YOLO", tmp_path / "yolo"))
    with pytest.raises(ValidationFailed, match="cannot export as PASCAL_VOC"):
        _exported("borrowing", "PASCAL_VOC", tmp_path / "voc")
