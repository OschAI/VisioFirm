"""Which picture a file of labels is of: never the labels of two pictures on one, and what is unsure is named."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from formats.projects import empty_project
from formats.test_round_trip import exported
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.services.imports.project import import_annotations

SEVERAL = "several pictures have this name"


def _project(*names: str) -> ProjectRepository:
    """Pictures of 100 by 100 with a box each, whose place says which picture it was drawn on."""
    repo = empty_project("box", "image", ["car"])
    for number, name in enumerate(names, start=1):
        repo.images.add([(repo.images.path(name), 100, 100)])
        drawn = Annotation("car", AnnotationKind.RECT, box=BBox(number * 10, 5, 10, 10))
        repo.annotations.replace(repo.images.named(name).image_id, [drawn], user_id=None)
    for name in names:  # after the records: Windows gives a new one the name of the file that is there
        (repo.images_dir / name).write_bytes(b"")
    return repo


def _places(repo: ProjectRepository) -> dict[str, list[float]]:
    drawn = {Path(r.path).name: repo.annotations.of_image(r.image_id) for r in repo.images.all()}
    return {name: [a.box.x for a in held if a.box] for name, held in drawn.items() if held}


def _imported(repo: ProjectRepository, folder: Path) -> dict[str, str]:
    """Import into the project without its objects; what was said, by file."""
    for record in repo.images.all():
        repo.annotations.replace(record.image_id, [], user_id=None)
    rejected: list[RejectedFile] = []
    import_annotations(repo, folder, rejected=rejected)
    return {file.filename: file.reason for file in rejected}


def _write(folder: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def _yolo(place: int) -> str:
    return f"0 {(place * 10 + 5) / 100} 0.1 0.1 0.1\n"


def _labelme(image: str, place: int) -> str:
    corners = [[place * 10, 5], [place * 10 + 10, 15]]
    shape = {"label": "car", "shape_type": "rectangle", "points": corners}
    return json.dumps({"imagePath": image, "imageHeight": 100, "imageWidth": 100, "shapes": [shape]})


def _cvat(*images: tuple[str, int]) -> str:
    box = '<box label="car" xtl="{0}0" ytl="5" xbr="{0}9" ybr="15"/>'
    drawn = "".join(f'<image name="{name}">{box.format(place)}</image>' for name, place in images)
    return f"<annotations>{drawn}</annotations>"


def _coco(*images: tuple[str, int]) -> str:
    listed = [{"id": number, "file_name": name} for number, (name, _) in enumerate(images)]
    boxes = [
        {"image_id": number, "category_id": 1, "bbox": [place * 10, 5, 10, 10]}
        for number, (_, place) in enumerate(images)
    ]
    return json.dumps({"images": listed, "annotations": boxes, "categories": [{"id": 1, "name": "car"}]})


def _label_studio(*images: tuple[str, int]) -> str:
    def task(name: str, place: int) -> dict[str, object]:
        value = {"x": place * 10, "y": 5, "width": 10, "height": 10, "rectanglelabels": ["car"]}
        region = {"type": "rectanglelabels", "value": value}
        return {"data": {"image": name}, "annotations": [{"result": [region]}]}

    return json.dumps([task(*image) for image in images])


@pytest.mark.parametrize("name", ["YOLO", "LABELME", "CVAT_XML", "COCO", "LABEL_STUDIO"])
def test_names_that_differ_in_their_case_are_two(name: str, tmp_path: Path) -> None:
    repo = _project("Case.png", "case.png")
    before = _places(repo)
    folder = exported(repo, name, tmp_path)
    _imported(repo, folder)
    assert _places(repo) == before


@pytest.mark.parametrize("name", ["YOLO", "LABELME"])
@pytest.mark.parametrize(("kept", "place"), [("dup.jpg", 20), ("dup.png", 10)])
def test_a_picture_that_the_list_names_and_the_project_has_not(
    name: str, kept: str, place: int, tmp_path: Path
) -> None:
    folder = exported(_project("dup.png", "dup.jpg"), name, tmp_path)
    repo = _project(kept)
    said = _imported(repo, folder)
    assert _places(repo) == {kept: [place]}
    assert any("image not in the project" in reason for reason in said.values())


FILES = {
    "YOLO, two folders": {"train/dup.txt": _yolo(1), "val/dup.txt": _yolo(2)},
    "LabelMe": {"a.json": _labelme("dup.png", 1), "b.json": _labelme("dup.bmp", 2)},
    "CVAT": {"a.xml": _cvat(("dup.png", 1), ("dup.bmp", 2))},
    "CVAT, two folders": {"a.xml": _cvat(("train/dup.jpg", 1), ("val/dup.jpg", 2))},
    "LabelMe, two folders": {
        "train/dup.json": _labelme("dup.jpg", 1),
        "val/dup.json": _labelme("dup.jpg", 2),
    },
    "COCO, two files": {"a.json": _coco(("train/dup.jpg", 1)), "b.json": _coco(("val/dup.jpg", 2))},
    "Label Studio": {"a.json": _label_studio(("/train/dup.jpg", 1), ("/val/dup.jpg", 2))},
    "COCO, two folders": {"a.json": _coco(("train/dup.jpg", 1), ("val/dup.jpg", 2))},
}


@pytest.mark.parametrize("files", FILES.values(), ids=FILES)
def test_two_that_could_be_one_picture_are_refused_by_name(files: dict[str, str], tmp_path: Path) -> None:
    repo = _project("dup.jpg")
    said = _imported(repo, _write(tmp_path, files))
    assert _places(repo) == {}
    assert SEVERAL in " ".join(said.values())
    assert "dup" in " ".join([*said, *said.values()])


def test_the_exact_name_is_taken_and_the_like_one_is_not_in_the_project(tmp_path: Path) -> None:
    repo = _project("dup.jpg")
    said = _imported(repo, _write(tmp_path, {"a.xml": _cvat(("dup.png", 1), ("dup.jpg", 2))}))
    assert _places(repo) == {"dup.jpg": [20]}
    assert said == {"a.xml": "1 annotation left out, as image not in the project: dup.png"}


def test_labels_beside_another_picture_of_the_name_are_refused(tmp_path: Path) -> None:
    repo = _project("dup.jpg")
    (tmp_path / "dup.png").write_bytes(b"not a picture, so it is not in the project")
    said = _imported(repo, _write(tmp_path, {"dup.txt": _yolo(1)}))
    assert _places(repo) == {}
    assert SEVERAL in said["dup.txt"]


def test_what_is_left_out_of_a_coco_file_is_told_when_the_rest_is_kept(tmp_path: Path) -> None:
    repo = _project("a.png", "dup.jpg")
    text = _coco(("a.png", 1), ("train/dup.jpg", 1), ("val/dup.jpg", 2))
    said = _imported(repo, _write(tmp_path, {"a.json": text}))
    assert _places(repo) == {"a.png": [10]}
    assert "train/dup.jpg" in said["a.json"]


OTHER_CASE = {
    "YOLO": {"IMG_1.txt": _yolo(3)},
    "LabelMe": {"a.json": _labelme("IMG_1.JPG", 3)},
    "CVAT": {"a.xml": _cvat(("train/IMG_1.JPG", 3))},
    "COCO": {"a.json": _coco(("IMG_1.JPG", 3))},
    "Label Studio": {"a.json": _label_studio(("/data/IMG_1.JPG", 3))},
}


@pytest.mark.parametrize("files", OTHER_CASE.values(), ids=OTHER_CASE)
def test_a_name_in_another_case_finds_the_only_picture(files: dict[str, str], tmp_path: Path) -> None:
    repo = _project("img_1.jpg")
    assert _imported(repo, _write(tmp_path, files)) == {}
    assert _places(repo) == {"img_1.jpg": [30]}


@pytest.mark.parametrize("files", OTHER_CASE.values(), ids=OTHER_CASE)
def test_a_name_in_another_case_that_fits_two_pictures_is_refused(
    files: dict[str, str], tmp_path: Path
) -> None:
    repo = _project("img_1.jpg", "Img_1.jpg")
    said = _imported(repo, _write(tmp_path, files))
    assert _places(repo) == {}
    assert "IMG_1" in " ".join([*said, *said.values()])
    assert "several" in " ".join(said.values())


def test_of_two_names_that_differ_in_their_case_the_exact_one_is_taken(tmp_path: Path) -> None:
    files = {"a/IMG_1.txt": _yolo(1), "b/img_1.txt": _yolo(2)}
    repo = _project("img_1.jpg")
    said = _imported(repo, _write(tmp_path / "labels", files))
    assert _places(repo) == {"img_1.jpg": [20]}
    assert said.keys() == {"a/IMG_1.txt"}

    repo = _project("Img_1.jpg")
    said = _imported(repo, tmp_path / "labels")
    assert _places(repo) == {}
    assert said.keys() == files.keys()


def test_one_picture_of_the_name_is_found_whatever_its_suffix(tmp_path: Path) -> None:
    repo = _project("one.jpg")
    _imported(repo, _write(tmp_path, {"labels/one.txt": _yolo(3)}))
    assert _places(repo) == {"one.jpg": [30]}
