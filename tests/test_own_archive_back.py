"""A project's own export, put into a new project: the classes, attributes and images that were checked come back."""

from __future__ import annotations

import io
import json
import tarfile
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from media_site import Site, media_site
from PIL import Image

from visiofirm.accounts.access import project_root
from visiofirm.core.fields import AttributeDef
from visiofirm.db.repository import ProjectRepository
from visiofirm.schemas.uploads import AnnotationSummary
from visiofirm.sdk import Project
from visiofirm.services.imports.preview import summary_of
from visiofirm.services.imports.project import import_annotations

CLASSES = ["van, small", "unused", "car"]  # not by name, one that nothing has, one with a comma
ATTRIBUTES = {
    "car": [
        AttributeDef(key="color", type="select", options=["red", "blue"]),
        AttributeDef(key="parked", type="bool"),
        AttributeDef(key="doors", type="number"),
        AttributeDef(key="marks", type="multi", options=["dent", "rust"]),
    ]
}
DRAWN = {
    "a.png": [
        {
            "label": "car",
            "bbox": [2, 3, 10, 12],
            "attributes": {"color": "red", "parked": False, "doors": 3, "marks": ["dent", "rust"]},
        },
        {"label": "van, small", "bbox": [30, 5, 20, 10]},
    ],
    "b.png": [{"label": "car", "bbox": [5, 5, 8, 8], "attributes": {"color": "blue", "doors": 2.5}}],
}


@pytest.fixture(scope="module")
def site() -> Iterator[Site]:
    with media_site("ownarchive") as found:
        yield found


@pytest.fixture
def made(site: Site, tmp_path: Path) -> Project:
    """Two annotated images, one approved with nothing on it, one that nobody looked at."""
    folder = tmp_path / "pictures"
    folder.mkdir()
    for name in ("a.png", "b.png", "empty.png", "new.png"):
        Image.new("RGB", (64, 48)).save(folder / name)
    project = site.sdk.create_project(
        f"Own{uuid.uuid4().hex[:8]}",
        setup_type="Bounding Box",
        classes=CLASSES,
        attributes=ATTRIBUTES,
        files=[folder],
    )
    for name, objects in DRAWN.items():
        project.save_annotations(name, objects)
    repo = _repo(project)
    repo.images.set_reviewed([repo.images.ids_named(["empty.png"])["empty.png"]], None)
    return project


def _repo(project: Project) -> ProjectRepository:
    return ProjectRepository.open(project_root(project.name))


def _sent(site: Site, archive: Path) -> str:
    upload = site.api.post("/uploads").json()["upload_id"]
    piece = {"file_id": "own", "chunk_index": "0"}
    sent = {"chunk": ("chunk", archive.read_bytes())}
    site.api.put(f"/uploads/{upload}/chunks", data=piece, files=sent).raise_for_status()
    whole = {"file_id": "own", "filename": archive.name, "total_chunks": "1"}
    site.api.post(f"/uploads/{upload}/files", data=whole).raise_for_status()
    return upload


def _look(site: Site, archive: Path) -> AnnotationSummary:
    return site.sdk.inspect_upload(_sent(site, archive))


def _back(site: Site, archive: Path, *, unstorable: bool = False) -> tuple[Project, AnnotationSummary]:
    """As the page does it: look into the upload, then create the project with what it lists."""
    upload = _sent(site, archive)
    found = site.sdk.inspect_upload(upload)
    body = {
        "name": f"Back{uuid.uuid4().hex[:8]}",
        "setup_type": "Bounding Box",
        "classes": [item.name for item in found.classes],
        "attributes": {
            item.name: [defn.model_dump(mode="json") for defn in item.attributes] for item in found.classes
        },
        "upload_id": upload,
    }
    created = site.api.post("/projects", json=body)
    created.raise_for_status()
    assert unstorable or created.json()["rejected"] == []
    return site.sdk.project(body["name"]), found


def _objects(project: Project) -> dict[str, list[tuple[object, ...]]]:
    repo = _repo(project)
    return {
        Path(record.path).name: sorted(
            (a.label, [round(v) for v in a.box.xywh] if a.box else None, json.loads(a.attributes or "{}"))
            for a in repo.annotations.of_image(record.image_id)
        )
        for record in repo.images.all()
    }


def _labels(archive: Path) -> tuple[list[str], dict[str, bytes]]:
    """The classes by number, and every label file."""
    with zipfile.ZipFile(archive) as held:
        names = yaml.safe_load(held.read("data.yaml"))["names"]
        return names, {name: held.read(name) for name in held.namelist() if name.endswith(".txt")}


@pytest.mark.parametrize("fmt", ["COCO", "YOLO"])
def test_everything_the_format_has_comes_back(site: Site, made: Project, fmt: str, tmp_path: Path) -> None:
    back, found = _back(site, made.export(fmt, to=tmp_path / "own.zip"))
    assert found.annotated_images == 2 and not found.ignored_files
    assert back.classes() == CLASSES
    before, after = _objects(made), _objects(back)
    assert after.keys() == {"a.png", "b.png", "empty.png"} and after["empty.png"] == []
    if fmt == "COCO":
        assert after == {name: before[name] for name in after}
        kept = {
            defn.key: (defn.type, set(defn.options)) for defn in _repo(back).classes.schema("car").attributes
        }
        assert kept == {defn.key: (defn.type, set(defn.options)) for defn in ATTRIBUTES["car"]}
    else:
        assert [row[:2] for row in after["a.png"]] == [row[:2] for row in before["a.png"]]
    # The empty one is still known to be empty, and the classes have the numbers they had.
    contents = back.export_contents()
    assert (contents.annotated, contents.empty, contents.left_out) == (2, 1, 0)
    assert _labels(back.export("YOLO", to=tmp_path / "back.zip")) == _labels(
        made.export("YOLO", to=tmp_path / "first.zip")
    )


@pytest.mark.parametrize("fmt", ["COCO", "YOLO"])
def test_an_image_that_nobody_annotated_comes_back_as_such(
    site: Site, made: Project, fmt: str, tmp_path: Path
) -> None:
    back, _found = _back(site, made.export(fmt, to=tmp_path / "own.zip", unannotated=True))
    contents = back.export_contents()
    assert (contents.annotated, contents.empty, contents.left_out) == (2, 1, 1)


def _coco(entries: list[dict[str, object]], categories: list[dict[str, object]], **more: object) -> str:
    images = [{"id": 1, "file_name": "a.png", "width": 64, "height": 48}]
    return json.dumps({"images": images, "annotations": entries, "categories": categories, **more})


def _box(values: object, category: int = 1) -> dict[str, object]:
    return {"id": 1, "image_id": 1, "category_id": category, "bbox": [1, 1, 5, 5], "attributes": values}


CAR = {"id": 1, "name": "car"}


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["red", "blue", "red"], ("select", ["red", "blue"])),
        ([f"plate {n}" for n in range(30)], ("text", [])),
        (["x" * 200], ("text", [])),
        ([1, 2.5], ("number", [])),
        ([True, False], ("bool", [])),
        ([["a"], ["b", "a"]], ("multi", ["a", "b"])),
        ([1, "one"], None),
        ([{"deep": 1}], None),
        ([None, ""], None),
    ],
)
def test_an_attribute_takes_the_values_it_has(
    values: list[object], expected: tuple[str, list[str]] | None, tmp_path: Path
) -> None:
    text = _coco([_box({"key": value}) for value in values], [CAR])
    (tmp_path / "x.json").write_text(text, encoding="utf-8")
    [car] = summary_of(tmp_path, []).classes
    assert [(defn.type, defn.options) for defn in car.attributes] == ([expected] if expected else [])


def test_names_that_no_class_or_attribute_can_have_are_not_offered(tmp_path: Path) -> None:
    categories = [CAR, *({"id": n, "name": name} for n, name in enumerate(["..", "x" * 300, " "], 2))]
    values = {"not a key": 1, "\ud800": 2, "": 3, "fine": 4} | {f"k{n}": n for n in range(300)}
    (tmp_path / "x.json").write_text(_coco([_box(values)], categories), encoding="utf-8")
    [car] = summary_of(tmp_path, []).classes
    assert car.name == "car" and car.attributes[0].key == "fine" and len(car.attributes) <= 100


BROKEN_NAMES = ["bus\ud800", "ca\0r", "\ud800", "\0"]


@pytest.mark.parametrize("fmt", ["COCO", "YOLO"])
def test_a_name_with_broken_characters_is_read_without_them(site: Site, fmt: str, tmp_path: Path) -> None:
    """The same by the page's look into the upload and by the import: no database or answer can hold them."""
    Image.new("RGB", (64, 48)).save(tmp_path / "a.png")
    if fmt == "COCO":
        categories = [{"id": n, "name": name} for n, name in enumerate(BROKEN_NAMES)]
        values = {"color": "r\ud800", "k\0": 1, "tags": ["\0"], "fine": 4}
        files = {
            "x.json": _coco([{**_box(values, n), "bbox": [n * 9, 1, 5, 5]} for n in range(4)], categories)
        }
    else:
        rows = "".join(f"{n} 0.{n + 2} 0.5 0.1 0.2\n" for n in range(4))
        files = {"data.yaml": f"names: {json.dumps(BROKEN_NAMES)}", "a.txt": rows}
    archive = _zipped(tmp_path / "own.zip", files)
    with zipfile.ZipFile(archive, "a") as more:
        more.write(tmp_path / "a.png", "a.png")
    back, found = _back(site, archive, unstorable=fmt == "COCO")
    assert [item.name for item in found.classes] == back.classes() == ["bus", "car", "?"]
    assert found.class_mapping == {"bus": None, "car": None, "?": None}
    assert {defn.key for item in found.classes for defn in item.attributes} == (
        {"fine"} if fmt == "COCO" else set()
    )
    assert [label for label, *_ in _objects(back)["a.png"]] == ["?", "?", "bus", "car"]


def test_what_a_preview_tells_can_be_sent(site: Site, tmp_path: Path) -> None:
    """A TAR can name a file in bytes that are no text."""
    with tarfile.open(tmp_path / "odd.tar", "w") as tar:
        member = tarfile.TarInfo("x\udcff.xml")
        tar.addfile(member)
    [ignored] = _look(site, tmp_path / "odd.tar").ignored_files
    assert ignored.filename == "odd.tar/x.xml"


def _zipped(path: Path, files: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return path


def test_an_archive_is_looked_into_and_nothing_of_it_stays(tmp_path: Path) -> None:
    from visiofirm.config import get_settings

    upload = tmp_path / "upload"
    upload.mkdir()
    _zipped(upload / "own.zip", {"../../out.json": _coco([], [CAR]), "x/ok.json": _coco([_box({})], [CAR])})
    with tarfile.open(upload / "more.tar", "w") as tar:
        link = tarfile.TarInfo("secret.json")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        tar.addfile(link)
        listed = b"names: [bus]"
        member = tarfile.TarInfo("data.yaml")
        member.size = len(listed)
        tar.addfile(member, io.BytesIO(listed))
    (upload / "broken.zip").write_bytes(b"PK\x03\x04 nothing more")
    before = sorted((get_settings().tmp_dir / "work").glob("*"))
    found = summary_of(upload, ["car"])
    assert found.coco_files == ["own.zip/x/ok.json"] and found.yolo_files == ["more.tar/data.yaml"]
    assert [item.name for item in found.classes] == ["bus", "car"]
    assert [(f.filename, f.reason) for f in found.ignored_files] == [("broken.zip", "not a readable archive")]
    assert sorted((get_settings().tmp_dir / "work").glob("*")) == before
    assert sorted(path.name for path in tmp_path.iterdir()) == ["upload"]


def test_an_archive_too_large_for_the_disk_is_refused_before_it_is_unpacked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil

    _zipped(tmp_path / "bomb.zip", {"x.json": " " * 10_000})
    usage = shutil.disk_usage(tmp_path)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage._replace(free=9_999))
    [refused] = summary_of(tmp_path, []).ignored_files
    assert refused.reason == "Not enough disk space to extract the archive"


def test_what_is_left_out_is_said(site: Site, made: Project, tmp_path: Path) -> None:
    entries = [_box({"color": "green", "speed": 9}), _box({}, category=2), _box({}, category=2)]
    text = _coco(entries, [CAR, {"id": 2, "name": "tram"}])
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "x.json").write_text(text, encoding="utf-8")
    rejected = []
    import_annotations(_repo(made), tmp_path / "in", rejected=rejected)
    assert [item.reason for item in rejected] == [
        "imported without what cannot be stored: attribute 'color' with a value that it does not take: 1, "
        "attribute 'speed' that the class does not have: 1",
        "classes that the project does not have, left out with their annotations: tram (2)",
    ]


def test_an_empty_image_of_a_file_does_not_clear_one_that_is_annotated(made: Project, tmp_path: Path) -> None:
    before = _objects(made)
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.txt").write_text("", encoding="utf-8")
    text = _coco([], [CAR], info={"Software": "VisioFirm"})
    (tmp_path / "in" / "x.json").write_text(text, encoding="utf-8")
    import_annotations(_repo(made), tmp_path / "in")
    assert _objects(made) == before


def test_another_programs_coco_file_does_not_say_that_an_image_was_checked(
    made: Project, tmp_path: Path
) -> None:
    repo = _repo(made)
    images = [{"id": 1, "file_name": "new.png"}]
    for number, info in enumerate(({"description": "COCO 2017"}, {"Software": "VisioFirm"})):
        folder = tmp_path / str(number)
        folder.mkdir()
        (folder / "x.json").write_text(json.dumps({"info": info, "images": images, "categories": [CAR]}))
        import_annotations(repo, folder)
        assert made.export_contents().empty == 1 + number
