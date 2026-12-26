"""What VisioFirm's formats once got wrong. Each test says what is right."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from formats.pictures import draw
from formats.projects import empty_project, seeded
from formats.rows import Row, rows
from formats.shapes import CLASSES, FORMULA, OBJECTS, RESEARCH, VALUES
from formats.test_round_trip import exported
from visiofirm import plugins
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, ImageRecord, Media, Polygon
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.services.exports.picture_names import shared_names
from visiofirm.services.imports.project import import_annotations

PLAIN = "plain.png"


def _with(kind: str, objects: list[Annotation], classes: list[str] = CLASSES) -> ProjectRepository:
    """A project with these objects on the plain picture."""
    repo = empty_project(kind, "image", classes)
    repo.annotations.replace(repo.images.named(PLAIN).image_id, objects, user_id=None)
    return repo


def _read_again(
    repo: ProjectRepository, kind: str, name: str, folder: Path, media: Media = "image"
) -> dict[str, list[Row]]:
    after = empty_project(kind, media, repo.classes.names())
    import_annotations(after, exported(repo, name, folder))
    return rows(after)


def test_label_studio_finds_the_pictures_whatever_their_names(tmp_path) -> None:
    repo = seeded("box", "image")
    assert _read_again(repo, "box", "LABEL_STUDIO", tmp_path).keys() == rows(repo).keys()


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        ("box", "YOLO"),
        ("obb", "DOTA"),
        ("mask", "MASK"),
        ("text_region", "ICDAR_2015"),
        ("text_region", "PAGE_XML"),
        ("polygon", "LABELME"),
    ],
)
def test_pictures_that_differ_in_their_suffix_keep_their_own_objects(kind, name: str, tmp_path) -> None:
    repo = _with(kind, OBJECTS[kind][0])
    draw(repo.images_dir / "plain.jpg", 32, 24, 5)
    repo.images.add([(str((repo.images_dir / "plain.jpg").resolve()), 32, 24)])
    repo.annotations.replace(repo.images.named("plain.jpg").image_id, OBJECTS[kind][2][:1], user_id=None)
    before = {item: len(objects) for item, objects in rows(repo).items()}
    folder = exported(repo, name, tmp_path)
    assert (folder / "picture_names.txt").read_text() == "plain.png\tplain.png\nplain_jpg.jpg\tplain.jpg\n"
    assert [path.name for path in folder.rglob("plain_jpg.jpg")]
    for held in repo.images.all():
        repo.annotations.replace(held.image_id, [], user_id=None)
    import_annotations(repo, folder)
    assert {item: len(objects) for item, objects in rows(repo).items()} == before


def test_page_xml_keeps_the_language(tmp_path) -> None:
    repo = _with("text_region", [OBJECTS["text_region"][0][0]])
    assert _read_again(repo, "text_region", "PAGE_XML", tmp_path)[PLAIN][0]["language"] == "de-CH"


def test_page_xml_gives_no_two_regions_the_same_place(tmp_path) -> None:
    repo = _with("text_region", OBJECTS["text_region"][0])
    found = _read_again(repo, "text_region", "PAGE_XML", tmp_path)[PLAIN]
    assert sorted(row["reading order"] for row in found) == [1, 2, 3]


def test_page_xml_keeps_a_class_with_a_semicolon(tmp_path) -> None:
    classes = ["left; right", "other"]
    repo = _with("text_region", [replace(OBJECTS["text_region"][0][0], label=classes[0])], classes)
    assert _read_again(repo, "text_region", "PAGE_XML", tmp_path)[PLAIN][0]["class"] == classes[0]


@pytest.mark.parametrize("name", ["ICDAR_2013", "ICDAR_2015", "PADDLEOCR"])
def test_a_text_gets_a_class_of_the_project(name: str, tmp_path) -> None:
    repo = _with("text_region", OBJECTS["text_region"][0][:1])
    assert _read_again(repo, "text_region", name, tmp_path)[PLAIN][0]["class"] in CLASSES


@pytest.mark.parametrize("mark", ["\u2028", "\x85"])
def test_paddleocr_reads_a_text_with_a_line_separator(mark: str, tmp_path) -> None:
    repo = _with("text_region", [replace(OBJECTS["text_region"][0][0], text=f"one{mark}two")])
    assert _read_again(repo, "text_region", "PADDLEOCR", tmp_path).keys() == {PLAIN}


def test_coco_masks_keep_their_attributes(tmp_path) -> None:
    repo = _with("mask", OBJECTS["mask"][0][1:])
    assert _read_again(repo, "mask", "COCO", tmp_path)[PLAIN][0].get("attributes") == VALUES


def test_coco_finds_a_picture_named_with_its_folder(tmp_path) -> None:
    repo = _with("box", OBJECTS["box"][0])
    folder = exported(repo, "COCO", tmp_path)
    for path in folder.rglob("*.json"):
        path.write_text(path.read_text(encoding="utf-8").replace(PLAIN, f"val/{PLAIN}"), encoding="utf-8")
    after = empty_project("box", "image")
    import_annotations(after, folder)
    assert rows(after).keys() == {PLAIN}


def test_cvat_video_says_which_tracks_it_left_out(tmp_path) -> None:
    folder = exported(seeded("box", "video"), "CVAT_XML", tmp_path)
    rejected: list[RejectedFile] = []
    import_annotations(empty_project("box", "video", ["zebra"]), folder, rejected=rejected)
    assert rejected


def test_yolo_says_which_files_it_left_out(tmp_path) -> None:
    (tmp_path / "plain.txt").write_text("0 0.5 0.5\n", encoding="utf-8")
    rejected: list[RejectedFile] = []
    import_annotations(empty_project("box", "image"), tmp_path, rejected=rejected)
    assert rejected


def test_cvat_video_keeps_a_frame_without_values(tmp_path) -> None:
    repo = seeded("box", "video")
    found = _read_again(repo, "box", "CVAT_XML", tmp_path, "video")
    by_class = {row["class"]: row for row in found["a & b, 'c'.mp4, frame 12"]}
    assert "attributes" not in by_class[RESEARCH]


def test_a_mask_sequence_numbers_every_object(tmp_path) -> None:
    folder = exported(seeded("polygon", "video"), "MASK_SEQUENCE", tmp_path)
    numbers = set(np.unique(np.asarray(Image.open(folder / "masks" / "a & b, 'c'.mp4_000000.png"))).tolist())
    assert len(numbers - {0}) == 2


def test_coco_text_has_no_regions_of_a_picture_that_is_not_in_it(tmp_path) -> None:
    repo = seeded("text_region", "image")
    (repo.images_dir / PLAIN).unlink()
    folder = exported(repo, "COCO_TEXT", tmp_path)
    for path in folder.rglob("coco_text_*.json"):
        written = json.loads(path.read_text(encoding="utf-8"))
        listed = {image["id"] for image in written["images"]}
        assert {region["image_id"] for region in written["annotations"]} <= listed


@pytest.mark.parametrize("name", ["COCO", "YOLO", "CVAT_XML", "LABEL_STUDIO", "LABELME"])
def test_a_plain_box_among_polygons_comes_back(name: str, tmp_path) -> None:
    repo = _with("polygon", [Annotation(FORMULA, AnnotationKind.RECT, box=BBox(1, 1, 5, 4))])
    assert _read_again(repo, "polygon", name, tmp_path).keys() == {PLAIN}


class _Bucket:
    """An object storage in a folder."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def fetch_to(self, path: str, local: str) -> None:
        shutil.copyfile(self.folder / Path(path).name, local)


def test_paddleocr_crops_pictures_that_only_the_storage_has(tmp_path, monkeypatch) -> None:
    repo = seeded("text_region", "image")
    bucket = tmp_path / "bucket"
    shutil.move(repo.images_dir, bucket)
    monkeypatch.setattr(plugins.registry, "storage", _Bucket(bucket))
    folder = exported(repo, "PADDLEOCR", tmp_path)
    assert len(list(folder.rglob("det/images/*/*.png"))) == 3
    assert len(list(folder.rglob("*.jpg"))) == 5


def test_of_an_outline_in_parts_the_largest_is_kept_and_the_others_counted(tmp_path) -> None:
    small, large = [1, 1, 3, 1, 3, 3], [4, 4, 20, 4, 20, 20]
    entry = {"image_id": 1, "category_id": 1, "segmentation": [small, large, small]}
    images, categories = [{"id": 1, "file_name": PLAIN}], [{"id": 1, "name": CLASSES[0]}]
    document = {"images": images, "categories": categories, "annotations": [entry]}
    (tmp_path / "instances.json").write_text(json.dumps(document), encoding="utf-8")
    repo = empty_project("polygon", "image")
    rejected: list[RejectedFile] = []
    import_annotations(repo, tmp_path, rejected=rejected)
    assert rows(repo)[PLAIN][0]["polygon"] == large
    assert [file.reason for file in rejected] == [
        "imported without what cannot be stored: part of a shape in several parts: 2"
    ]


def test_an_outline_among_the_boxes_of_a_video_is_written_as_in_pictures(tmp_path) -> None:
    repo = seeded("box", "video")
    video = repo.videos.annotated()[0]
    corners = (1.0, 1.0, 9.0, 1.0, 5.0, 7.0)
    drawn = Annotation(FORMULA, AnnotationKind.POLYGON, polygon=Polygon(corners))
    repo.annotations.replace(repo.videos.frame_image_id(video.video_id, 0), [drawn], user_id=None)
    written = json.loads((exported(repo, "COCO_VIDEO", tmp_path) / "annotations/coco_video.json").read_text())
    found = [entry for entry in written["annotations"] if "segmentation" in entry]
    assert [(entry["segmentation"], entry["bbox"]) for entry in found] == [([list(corners)], [1, 1, 8, 6])]


def _two_plain(kind: str) -> ProjectRepository:
    repo = _with(kind, OBJECTS[kind][0])
    path = draw(repo.images_dir / "plain.jpg", 32, 24, 5) or repo.images_dir / "plain.jpg"
    repo.images.add([(str(Path(path).resolve()), 32, 24)])
    repo.annotations.replace(repo.images.named("plain.jpg").image_id, OBJECTS[kind][2][:1], user_id=None)
    return repo


def test_a_label_file_that_fits_two_pictures_is_refused_with_both_names(tmp_path) -> None:
    repo = _two_plain("box")
    before = rows(repo)
    (tmp_path / "plain.txt").write_text("0 0.5 0.5 0.25 0.5\n", encoding="utf-8")
    rejected: list[RejectedFile] = []
    import_annotations(repo, tmp_path, rejected=rejected)
    assert rows(repo) == before
    reasons = [(file.filename, file.reason) for file in rejected]
    assert reasons == [("plain.txt", "plain fits several images of the project: plain.png, plain.jpg")]


@pytest.mark.parametrize(
    ("kind", "name", "members"),
    [
        ("box", "PASCAL_VOC", {"plain.xml", "plain_jpg.xml", "plain.png", "plain_jpg.jpg"}),
        ("text_region", "TXT", {"plain.txt", "plain_jpg.txt"}),
        ("text_region", "PADDLEOCR", {"plain_1.jpg", "plain_jpg_1.jpg"}),
    ],
)
def test_no_file_of_an_export_is_that_of_two_pictures(kind, name, members: set[str], tmp_path) -> None:
    folder = exported(_two_plain(kind), name, tmp_path)
    assert members <= {path.name for path in folder.rglob("*")}


def test_the_name_given_to_a_picture_is_nobody_elses() -> None:
    names = ["a.png", "a_jpg.png", "a.jpg", "A.jpg", "b.png"]
    records = [ImageRecord(n, f"/p/{name}", 1, 1) for n, name in enumerate(names, start=1)]
    assert shared_names(records) == {1: "a.png", 3: "a_jpg_2.jpg", 4: "A_jpg_3.jpg"}
