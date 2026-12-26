"""No file ends an import: what cannot be read is named, and the rest is imported. Nor does one hold it up."""

from __future__ import annotations

import time
import zipfile
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from formats.projects import empty_project
from formats.rows import rows
from formats.shapes import CLASSES, FORMULA, RESEARCH
from visiofirm.db.repository import ProjectRepository
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.services.imports import page_xml, table, yolo
from visiofirm.services.imports.preview import summary_of
from visiofirm.services.imports.project import import_annotations
from visiofirm.services.imports.reading import Reading, Target
from visiofirm.services.media import incoming

PLAIN, LONG = "plain.png", "9" * 5000
NAMES = f"{FORMULA}\nunused\n"
ROW = "0 0.5 0.5 0.2 0.2\n"


def _imported(repo: ProjectRepository, folder: Path, files: dict[str, str]) -> dict[str, str]:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    rejected: list[RejectedFile] = []
    import_annotations(repo, folder, rejected=rejected)
    return {file.filename: file.reason for file in rejected}


def _count(repo: ProjectRepository) -> int:
    return sum(map(len, rows(repo).values()))


@pytest.mark.parametrize("number", ["--1", LONG, "-" + LONG])
def test_a_row_with_a_strange_class_number_is_left_out(number: str, tmp_path: Path) -> None:
    repo = empty_project("box", "image")
    _imported(repo, tmp_path, {"plain.txt": f"{number} 0.5 0.5 0.2 0.2\n0 0.5 0.5 0.2 0.2\n"})
    assert _count(repo) == 1


@pytest.mark.parametrize("value", [f"[{LONG}]", "[" * 100_000])
def test_a_strange_value_of_an_attribute_is_left_out(value: str, tmp_path: Path) -> None:
    repo = empty_project("polygon", "image")
    label = RESEARCH.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
    text = (
        f'<annotations><image name="{PLAIN}"><polygon label="{label}" points="1,1;9,1;9,9">'
        f'<attribute name="tags">{value}</attribute></polygon></image></annotations>'
    )
    _imported(repo, tmp_path, {"a.xml": text})
    assert _count(repo) == 1


@pytest.mark.parametrize("texts", [f"[{LONG}]", "[" * 100_000])
def test_a_strange_line_of_paddleocr_is_left_out(texts: str, tmp_path: Path) -> None:
    repo = empty_project("text_region", "image")
    good = '[{"transcription": "a", "points": [[1, 1], [9, 1], [9, 9], [1, 9]]}]'
    _imported(repo, tmp_path, {"det_gt.txt": f"{PLAIN}\t{texts}\n{PLAIN}\t{good}\n"})
    assert _count(repo) == 1


@pytest.mark.parametrize("fault", [ValueError("odd"), RecursionError("deep"), KeyError("x"), TypeError("t")])
def test_a_reader_with_a_fault_loses_its_file_alone(
    fault: Exception, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_files: list[Path], _target: Target) -> Iterator[Reading]:
        raise fault
        yield

    monkeypatch.setitem(table.READERS, "LABELME", broken)
    repo = empty_project("box", "image")
    labelme = '{"shapes": [], "imagePath": "plain.png"}'
    said = _imported(repo, tmp_path, {"a.json": labelme, "plain.txt": "0 0.5 0.5 0.2 0.2\n"})
    assert _count(repo) == 1
    assert "could not be read" in said["a.json"]


def test_a_long_custom_of_page_xml_takes_no_time() -> None:
    began = time.perf_counter()
    for text in ("a" * 200_000, "a" + " " * 200_000, "a {" * 50_000):
        page_xml._GROUP.sub("", text)
    assert time.perf_counter() - began < 1


def test_aliases_in_a_config_are_read_while_they_stay_small(tmp_path: Path) -> None:
    repo = empty_project("box", "image")
    text = f"x: &p /data\ntrain: *p\nval: *p\nnames: &n ['{FORMULA}', unused]\nother: *n\n"
    assert _imported(repo, tmp_path, {"data.yaml": text, "plain.txt": ROW}) == {}
    assert _labels(repo) == {FORMULA}


def _bomb(levels: int) -> str:
    grown = [f"l{n}: &l{n} [{', '.join([f'*l{n - 1}'] * 9)}]" for n in range(1, levels)]
    return "\n".join(["l0: &l0 [x, x]", *grown, f"names: *l{levels - 1}"])


@pytest.mark.parametrize("text", [_bomb(9), _bomb(300), "names: &a [*a]"], ids=["bomb", "deep", "in itself"])
def test_aliases_that_grow_are_refused(text: str, tmp_path: Path) -> None:
    repo = empty_project("box", "image")
    began = time.perf_counter()
    said = _imported(repo, tmp_path, {"data.yaml": text})
    assert time.perf_counter() - began < 2
    assert "alias" in said["data.yaml"]


UNREAD = {
    "malformed": {"data.yaml": "names: [a"},
    "names of nothing": {"data.yaml": "names: 3"},
    "grown": {"data.yaml": _bomb(9)},
    "an empty list": {"classes.txt": "\n"},
}


@pytest.mark.parametrize("files", UNREAD.values(), ids=UNREAD)
def test_labels_whose_list_of_classes_is_not_read_are_refused(files: dict[str, str], tmp_path: Path) -> None:
    repo = empty_project("box", "image")
    said = _imported(repo, tmp_path, {**files, "plain.txt": ROW})
    assert _count(repo) == 0
    assert all(name in said["plain.txt"] for name in files)


def test_another_list_of_classes_stands_in_for_one_that_is_not_read(tmp_path: Path) -> None:
    repo = empty_project("box", "image")
    said = _imported(repo, tmp_path, {"data.yaml": "names: [a", "classes.txt": NAMES, "plain.txt": ROW})
    assert said.keys() == {"data.yaml"}
    assert _labels(repo) == {FORMULA}


@pytest.mark.parametrize("names", ["{", "{}", "[]"])
def test_label_maps_whose_names_are_not_read_are_refused(names: str, tmp_path: Path) -> None:
    repo = empty_project("mask", "image")
    (tmp_path / "labels").mkdir()
    Image.fromarray(np.ones((24, 32), np.uint8)).save(tmp_path / "labels" / PLAIN)
    said = _imported(repo, tmp_path, {"classes.json": names})
    assert _count(repo) == 0
    assert "classes.json" in said[f"labels/{PLAIN}"]


def _box(attributes: str) -> str:
    box = f'<box label="{FORMULA}" xtl="10" ytl="10" xbr="20" ybr="14" {attributes}/>'
    return f'<annotations><image name="{PLAIN}">{box}</image></annotations>'


def test_a_turned_box_of_cvat(tmp_path: Path) -> None:
    text = {"a.xml": _box('rotation="90"')}
    polygons, turned, boxes = (empty_project(kind, "image") for kind in ("polygon", "obb", "box"))

    assert _imported(polygons, tmp_path, text) == {}
    [outline] = polygons.annotations.of_image(polygons.images.named(PLAIN).image_id)
    assert outline.polygon is not None
    assert outline.polygon.points == pytest.approx((17, 7, 17, 17, 13, 17, 13, 7))

    assert _imported(turned, tmp_path, text) == {}
    [held] = turned.annotations.of_image(turned.images.named(PLAIN).image_id)
    assert held.box is not None
    assert (*held.box.xywh, held.rotation) == (10, 10, 10, 4, 90)

    assert "rotation of a box: 1" in _imported(boxes, tmp_path, text)["a.xml"]
    [around] = boxes.annotations.of_image(boxes.images.named(PLAIN).image_id)
    assert around.box is not None
    assert around.box.xywh == pytest.approx((13, 7, 4, 10))


def test_a_box_turned_by_half_a_turn_is_the_same_box(tmp_path: Path) -> None:
    repo = empty_project("box", "image")
    assert _imported(repo, tmp_path, {"a.xml": _box('rotation="180"')}) == {}
    [held] = repo.annotations.of_image(repo.images.named(PLAIN).image_id)
    assert held.box is not None
    assert held.box.xywh == (10, 10, 10, 4)


def test_a_turned_box_of_a_track(tmp_path: Path) -> None:
    repo = empty_project("polygon", "video")
    [video, *_] = repo.videos.all()
    name = video.name.replace("&", "&amp;")
    box = '<box frame="0" outside="0" xtl="10" ytl="10" xbr="20" ybr="14" rotation="90"/>'
    track = f'<track id="0" label="{FORMULA}">{box}</track>'
    text = f"<annotations><meta><task><name>{name}</name></task></meta>{track}</annotations>"
    _imported(repo, tmp_path, {"a.xml": text})
    [frame] = repo.videos.frames(video.video_id)
    [drawn] = repo.annotations.of_image(frame.image_id)
    assert drawn.polygon is not None


def _labels(repo: ProjectRepository) -> set[str]:
    return {a.label for a in repo.annotations.of_image(repo.images.named(PLAIN).image_id)}


@pytest.mark.parametrize("name", ["classes.txt", "obj.names", "data/obj.names"])
def test_a_list_of_names_gives_the_order_of_the_classes(name: str, tmp_path: Path) -> None:
    repo = empty_project("box", "image")
    assert CLASSES[0] != FORMULA
    assert _imported(repo, tmp_path, {name: NAMES, "plain.txt": ROW}) == {}
    assert _labels(repo) == {FORMULA}


@pytest.mark.parametrize(
    "files",
    [
        {"classes.txt": NAMES, "obj.names": "unused\n"},
        {"classes.txt": NAMES, "data.yaml": "names: [unused, other]"},
    ],
)
def test_lists_of_names_that_differ_store_nothing(files: dict[str, str], tmp_path: Path) -> None:
    repo = empty_project("box", "image")
    said = _imported(repo, tmp_path, {**files, "plain.txt": ROW})
    assert _count(repo) == 0
    assert all(name in " ".join([*said, *said.values()]) for name in files)


def test_lists_of_names_that_agree(tmp_path: Path) -> None:
    repo = empty_project("box", "image")
    files = {"classes.txt": NAMES, "obj.names": NAMES, "data.yaml": f"names: ['{FORMULA}', unused]"}
    assert _imported(repo, tmp_path, {**files, "plain.txt": ROW}) == {}
    assert _labels(repo) == {FORMULA}


def test_the_first_config_with_names_counts(tmp_path: Path) -> None:
    repo = empty_project("box", "image")
    files = {"a.yaml": f"names: ['{FORMULA}']", "b.yaml": "names: [unused]"}
    _imported(repo, tmp_path, {**files, "plain.txt": ROW})
    assert _labels(repo) == {FORMULA}


def test_the_preview_shows_the_classes_of_a_list_of_names(tmp_path: Path) -> None:
    (tmp_path / "classes.txt").write_text(NAMES, encoding="utf-8")
    assert summary_of(tmp_path, CLASSES).class_mapping == {FORMULA: FORMULA, "unused": "unused"}


def test_a_picture_may_be_called_classes(tmp_path: Path) -> None:
    (tmp_path / "classes.txt").write_text(ROW, encoding="utf-8")
    assert not yolo.lists_names(tmp_path / "classes.txt")


@pytest.mark.parametrize(
    "name", ["C:/x.txt", "c:x.txt", "C:\\x.txt", "..\\x.txt", "a\\..\\x.txt", "\\x.txt", "/x.txt", "../x.txt"]
)
def test_a_member_whose_path_leads_out_is_refused(name: str, tmp_path: Path) -> None:
    with zipfile.ZipFile(tmp_path / "up.zip", "w") as archive:
        archive.writestr(name, "x")
        archive.writestr("good.txt", "x")
    rejected: list[RejectedFile] = []
    assert incoming.unpacked(tmp_path, rejected) == set()
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == [tmp_path / "up" / "good.txt"]
    # On Windows, zipfile itself reads a backslash as a slash.
    assert [file.filename for file in rejected] == [f"up.zip: {zipfile.ZipInfo(name).filename}"]


def test_a_zip_of_an_old_windows_program_is_unpacked(tmp_path: Path) -> None:
    with zipfile.ZipFile(tmp_path / "up.zip", "w") as archive:
        archive.writestr("images\\", "")
        archive.writestr("images\\train\\a.txt", "x")
    rejected: list[RejectedFile] = []
    assert incoming.unpacked(tmp_path, rejected) == set()
    assert (tmp_path / "up/images/train/a.txt").read_text() == "x"
    assert rejected == []


def test_an_archive_that_cannot_be_unpacked_is_named(tmp_path: Path) -> None:
    path = tmp_path / "up.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("a.txt", "x" * 100)
    raw = bytearray(path.read_bytes())
    raw[6] |= 1  # says that it is encrypted
    raw[raw.index(b"PK\x01\x02") + 8] |= 1
    path.write_bytes(raw)
    rejected: list[RejectedFile] = []
    assert incoming.unpacked(tmp_path, rejected) == {path}
    assert [file.filename for file in rejected] == ["up.zip"]


def test_icdar_2013_as_it_is_distributed(tmp_path: Path) -> None:
    repo = empty_project("text_region", "image")
    assert _imported(repo, tmp_path, {"plain.txt": '3, 4, 20, 15, "Tiredness, so"\n'}).keys() <= {"plain.txt"}
    [drawn] = repo.annotations.of_image(repo.images.named(PLAIN).image_id)
    assert drawn.box is not None
    assert (drawn.text, drawn.box.xywh) == ("Tiredness, so", (3, 4, 17, 11))


def test_a_dota_file_of_headers_alone_is_no_mistake(tmp_path: Path) -> None:
    repo = empty_project("obb", "image")
    assert _imported(repo, tmp_path, {"plain.txt": "imagesource:GoogleEarth\ngsd:0.146\n"}) == {}


def test_a_project_of_videos_says_what_it_does_not_read(tmp_path: Path) -> None:
    repo = empty_project("box", "video")
    assert "coco.json" in _imported(repo, tmp_path, {"coco.json": "{}"})
