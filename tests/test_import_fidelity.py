"""YOLO labels must land on their image with the right geometry.

Like the exports, a mistake here is silent: the project looks annotated, and
objects are missing or have another size than the files say.
"""

from __future__ import annotations

import io
import uuid
import zipfile
from pathlib import Path

import numpy as np
import pytest
from conftest import ensure_organisation
from PIL import Image

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.exporter import VFExporter
from visiofirm.services.importing import import_annotations

WIDTH, HEIGHT = 160, 120


def _project(root: Path, setup: SetupType, classes: list[str], image: str = "im0.png") -> ProjectRepository:
    repo = ProjectRepository.create(
        root / f"Import-{uuid.uuid4().hex[:8]}", name="Import", setup_type=setup, org_id=ensure_organisation()
    )
    repo.add_classes(classes)
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    path = repo.images_dir / image
    Image.fromarray(np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)).save(path)
    repo.add_images([(str(path.resolve()), WIDTH, HEIGHT)])
    return repo


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _imported(repo: ProjectRepository) -> list[Annotation]:
    return repo.annotations(repo.images()[0].image_id)


def test_label_file_is_matched_whatever_the_case(tmp_path):
    repo = _project(tmp_path, SetupType.BOUNDING_BOX, ["car"], image="IMG_001.png")
    assert import_annotations(repo, _write(tmp_path / "in", {"IMG_001.txt": "0 0.5 0.5 0.25 0.5\n"})) == 1


@pytest.mark.parametrize("rotation", [0.0, 30.0, 90.0, -45.0])
def test_oriented_box_survives_a_round_trip(tmp_path, rotation):
    drawn = Annotation(label="ship", kind=AnnotationKind.OBBOX, box=BBox(40, 50, 60, 20), rotation=rotation)
    first = _project(tmp_path, SetupType.ORIENTED_BOUNDING_BOX, ["ship"])
    first.replace_annotations(first.images()[0].image_id, [drawn], user_id=1)
    payload = VFExporter(project=first, path=str(tmp_path), format="YOLO")._generate_export()
    with zipfile.ZipFile(io.BytesIO(payload.getvalue())) as archive:
        archive.extractall(tmp_path / "export")

    second = _project(tmp_path, SetupType.ORIENTED_BOUNDING_BOX, ["ship"])
    import_annotations(second, tmp_path / "export")
    (back,) = _imported(second)
    assert back.box.xywh == pytest.approx(drawn.box.xywh)
    assert back.rotation == pytest.approx(rotation)


def test_four_point_polygon_stays_a_polygon(tmp_path):
    """Eight numbers are a turned box only where the project holds turned boxes."""
    repo = _project(tmp_path, SetupType.SEGMENTATION, ["road"])
    row = "0 0.25 0.25 0.75 0.25 0.5 0.75 0.25 0.5\n"
    import_annotations(repo, _write(tmp_path / "in", {"im0.txt": row}))
    (road,) = _imported(repo)
    assert road.polygon.points == pytest.approx((40, 30, 120, 30, 80, 90, 40, 60))


def test_turned_box_becomes_its_extents_in_a_box_project(tmp_path):
    repo = _project(tmp_path, SetupType.BOUNDING_BOX, ["ship"])
    row = "0 0.5 0.25 0.75 0.5 0.5 0.75 0.25 0.5\n"
    import_annotations(repo, _write(tmp_path / "in", {"im0.txt": row}))
    (ship,) = _imported(repo)
    assert ship.box.xywh == pytest.approx((40, 30, 80, 60))


def test_a_bad_row_does_not_stop_the_import(tmp_path):
    repo = _project(tmp_path, SetupType.BOUNDING_BOX, ["car"])
    rows = "0 0.5 0.5 0 0.5\n0 0.5 0.5 x 0.5\n0 0.5 0.5 0.25 0.5\n"
    assert import_annotations(repo, _write(tmp_path / "in", {"im0.txt": rows})) == 1
    (car,) = _imported(repo)
    assert car.box.xywh == pytest.approx((60, 30, 40, 60))
