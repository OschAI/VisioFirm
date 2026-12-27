"""Export correctness across every geometry and format.

These writers were ported off raw SQL against the pre-1.4 table names, where
annotation rows were indexed positionally (``row[5]`` x, ``row[9]`` rotation).
The assertions below pin the actual numbers -- class ids, normalised YOLO
coordinates, rotated-box corners -- because a positional mistake produces a
well-formed file full of wrong values, which no smoke test would catch.
"""

from __future__ import annotations

import csv
import io
import json
import uuid
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import pytest
from conftest import ensure_organisation
from PIL import Image

from visiofirm.core.fields import AttributeDef, dump_values
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon, SetupType, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.exporter import VFExporter
from visiofirm.services.exports.text import one_token, xml_text

WIDTH, HEIGHT = 160, 120


def _write_image(path: Path, seed: int) -> None:
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(0, 255, (HEIGHT, WIDTH, 3), dtype=np.uint8)).save(path)


def _project(root: Path, name: str, setup: SetupType, classes: list[str]) -> ProjectRepository:
    # Folder names are unique across an install, because every project lives in
    # one directory; tests build several with the same display name.
    folder = f"{name}-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(root / folder, name=name, setup_type=setup, org_id=ensure_organisation())
    repo.classes.add(classes)
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    for index in range(2):
        path = repo.images_dir / f"im{index}.png"
        _write_image(path, index)
        entries.append((str(path.resolve()), WIDTH, HEIGHT))
    repo.images.add(entries)
    return repo


def _entries(repo: ProjectRepository, fmt: str, tmp_path: Path, **kwargs) -> dict[str, bytes]:
    payload = VFExporter(project=repo, path=str(tmp_path), format=fmt, **kwargs)._generate_export()
    with zipfile.ZipFile(io.BytesIO(payload.getvalue())) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


@pytest.fixture
def bbox_project(cache_dir: Path) -> ProjectRepository:
    repo = _project(cache_dir / "fidelity-bbox", "Bbox", SetupType.BOUNDING_BOX, ["car", "bus"])
    repo.annotations.replace(
        repo.images.all()[0].image_id,
        [
            Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(10, 20, 40, 30)),
            Annotation(label="bus", kind=AnnotationKind.RECT, box=BBox(60, 10, 20, 20)),
        ],
        user_id=1,
    )
    return repo


def test_coco_geometry_and_category_ids(bbox_project, tmp_path):
    entries = _entries(bbox_project, "COCO", tmp_path)
    coco = json.loads(entries["annotations/instances_train.json"])

    assert {c["name"]: c["id"] for c in coco["categories"]} == {"car": 1, "bus": 2}
    by_category = {a["category_id"]: a for a in coco["annotations"]}
    assert by_category[1]["bbox"] == [10.0, 20.0, 40.0, 30.0]
    assert by_category[1]["area"] == 40.0 * 30.0
    assert by_category[2]["bbox"] == [60.0, 10.0, 20.0, 20.0]
    assert coco["images"][0]["width"] == WIDTH and coco["images"][0]["height"] == HEIGHT


def test_yolo_normalises_against_image_size(bbox_project, tmp_path):
    entries = _entries(bbox_project, "YOLO", tmp_path)
    rows = [line.split() for line in entries["train/labels/im0.txt"].decode().splitlines()]
    car = next(r for r in rows if r[0] == "0")

    assert float(car[1]) == pytest.approx((10 + 40 / 2) / WIDTH)
    assert float(car[2]) == pytest.approx((20 + 30 / 2) / HEIGHT)
    assert float(car[3]) == pytest.approx(40 / WIDTH)
    assert float(car[4]) == pytest.approx(30 / HEIGHT)

    manifest = entries["data.yaml"].decode()
    assert "car" in manifest and "nc: 2" in manifest
    # Ultralytics does not start without images to validate on.
    assert "train: train/images" in manifest and "val: train/images" in manifest


def test_pascal_voc_emits_corner_coordinates(bbox_project, tmp_path):
    entries = _entries(bbox_project, "PASCAL_VOC", tmp_path)
    xml = entries["VOC2007/Annotations/im0.xml"].decode()

    assert "<xmin>10</xmin>" in xml or "<xmin>10.0</xmin>" in xml
    assert "<xmax>50</xmax>" in xml or "<xmax>50.0</xmax>" in xml
    assert "<width>160</width>" in xml
    # Only annotated images belong to a dataset; im1 has no annotations.
    assert entries["VOC2007/ImageSets/Main/train.txt"].decode().split() == ["im0"]


def test_csv_header_and_rows(bbox_project, tmp_path):
    rows = _entries(bbox_project, "CSV", tmp_path)["annotation/train.csv"].decode().splitlines()
    assert rows[0] == "image_id,image_name,class_name,x,y,width,height"
    assert any(r.endswith("car,10.0,20.0,40.0,30.0") for r in rows)


# Windows refuses a double quote in a file name, so only the class has one.
AWKWARD_CLASS, AWKWARD_FILE = 'R&D <east>, 12" pipe', "cats & dogs, 1.png"


def _awkward(root: Path, setup: SetupType, annotation: Annotation) -> ProjectRepository:
    repo = _project(root / "fidelity-names", "Cats & dogs", setup, [annotation.label])
    path = repo.images_dir / AWKWARD_FILE
    _write_image(path, 2)
    repo.images.add([(str(path.resolve()), WIDTH, HEIGHT)])
    image = next(i for i in repo.images.all() if Path(i.path).name == AWKWARD_FILE)
    repo.annotations.replace(image.image_id, [annotation], user_id=1)
    return repo


def test_pascal_voc_stays_xml_whatever_the_names(cache_dir, tmp_path):
    box = Annotation(label=AWKWARD_CLASS, kind=AnnotationKind.RECT, box=BBox(10, 20, 40, 30))
    entries = _entries(_awkward(cache_dir, SetupType.BOUNDING_BOX, box), "PASCAL_VOC", tmp_path)
    root = ElementTree.fromstring(entries["VOC2007/Annotations/cats & dogs, 1.xml"].decode())
    assert root.findtext("folder") == "Cats & dogs"
    assert root.findtext("filename") == AWKWARD_FILE
    assert root.findtext("object/name") == AWKWARD_CLASS


def _xml_texts(document: bytes) -> list[str]:
    """Every text and attribute value of a well-formed document."""
    elements = list(ElementTree.fromstring(document).iter())
    return [text for element in elements for text in (element.text, *element.attrib.values()) if text]


@pytest.mark.parametrize(
    "fmt, setup, member",
    [
        ("PASCAL_VOC", SetupType.BOUNDING_BOX, "VOC2007/Annotations/im0.xml"),
        ("CVAT_XML", SetupType.BOUNDING_BOX, "annotations/annotations.xml"),
        ("PAGE_XML", SetupType.OCR, "train/im0.xml"),
    ],
)
def test_xml_drops_the_characters_it_cannot_hold(cache_dir, tmp_path, fmt, setup, member):
    """A vertical tab or U+FFFE, escaped or not, makes the whole file unreadable."""
    name, value = "cl\x0bass", "no\x0cte\ufffe"
    repo = _project(cache_dir / "fidelity-controls", "Controls", setup, [name])
    repo.classes.set_schema(name, attributes=[AttributeDef(key="note", type="text")], skeleton=None)
    box = Annotation(
        label=name,
        kind=AnnotationKind.RECT,
        box=BBox(10, 20, 40, 30),
        text="tran\x01script",  # PostgreSQL stores no NUL
        attributes=dump_values({"note": value}),
    )
    repo.annotations.replace(repo.images.all()[0].image_id, [box], user_id=1)

    texts = _xml_texts(_entries(repo, fmt, tmp_path)[member])
    if fmt == "PAGE_XML":
        assert "transcript" in texts
        assert any("label class;" in text for text in texts)
    else:
        assert "class" in texts and "note" in texts


def test_export_text_keeps_what_the_formats_can_hold():
    assert xml_text("a\x00\ud800b\uffffc\t\r\né\U0001f600") == "abc\t\r\né\U0001f600"
    assert one_token(" \n ") == "_", "a row must keep its field"


@pytest.mark.parametrize("label", [AWKWARD_CLASS, "two\nlines"], ids=["punctuation", "line-break"])
@pytest.mark.parametrize(
    "setup, kind, geometry, columns",
    [
        (SetupType.BOUNDING_BOX, AnnotationKind.RECT, {"box": BBox(10, 20, 40, 30)}, [10, 20, 40, 30]),
        (
            SetupType.ORIENTED_BOUNDING_BOX,
            AnnotationKind.OBBOX,
            {"box": BBox(10, 20, 40, 30), "rotation": 15.0},
            [30, 35, 40, 30, 15],
        ),
        # Written by generate_classification_labels rather than the geometry writer.
        (SetupType.CLASSIFICATION, AnnotationKind.CLASSIFICATION, {}, []),
    ],
)
def test_csv_keeps_a_name_in_its_column(cache_dir, tmp_path, label, setup, kind, geometry, columns):
    repo = _awkward(cache_dir, setup, Annotation(label=label, kind=kind, **geometry))
    text = _entries(repo, "CSV", tmp_path)["annotation/train.csv"].decode()
    header, *rows = csv.reader(io.StringIO(text, newline=""))
    # A classification export lists unlabelled images too.
    (row,) = [row for row in rows if row[2]]
    assert len(row) == len(header)
    assert row[1:3] == [AWKWARD_FILE, label]
    assert [float(value) for value in row[3:]] == columns


def test_oriented_box_corners_are_rotated_about_the_centre(cache_dir, tmp_path):
    repo = _project(cache_dir / "fidelity-obb", "Obb", SetupType.ORIENTED_BOUNDING_BOX, ["ship"])
    repo.annotations.replace(
        repo.images.all()[0].image_id,
        [Annotation(label="ship", kind=AnnotationKind.OBBOX, box=BBox(10, 10, 40, 20), rotation=90.0)],
        user_id=1,
    )

    row = _entries(repo, "YOLO", tmp_path)["train/labels/im0.txt"].decode().split()
    assert row[0] == "0"
    xs = [float(v) * WIDTH for v in row[1::2]]
    ys = [float(v) * HEIGHT for v in row[2::2]]

    # A 90-degree turn swaps the extents about the centre (30, 20).
    assert min(xs) == pytest.approx(20.0) and max(xs) == pytest.approx(40.0)
    assert min(ys) == pytest.approx(0.0) and max(ys) == pytest.approx(40.0)

    csv = _entries(repo, "CSV", tmp_path)["annotation/train.csv"].decode().splitlines()
    assert csv[0].endswith("xc,yc,dx,dy,angle")
    assert csv[1].endswith("ship,30.0,20.0,40.0,20.0,90.0")


def test_segmentation_polygon_survives_coco_and_mask(cache_dir, tmp_path):
    repo = _project(cache_dir / "fidelity-seg", "Seg", SetupType.SEGMENTATION, ["road"])
    points = [10, 10, 60, 10, 60, 50, 10, 50]
    repo.annotations.replace(
        repo.images.all()[0].image_id,
        [Annotation(label="road", kind=AnnotationKind.POLYGON, polygon=Polygon.from_flat(points))],
        user_id=1,
    )

    coco = json.loads(_entries(repo, "COCO", tmp_path)["annotations/instances_train.json"])
    annotation = coco["annotations"][0]
    assert annotation["segmentation"] == [[float(v) for v in points]]
    assert annotation["bbox"] == [10.0, 10.0, 50.0, 40.0]

    mask_png = _entries(repo, "MASK", tmp_path)["train/labels/im0.png"]
    mask = np.array(Image.open(io.BytesIO(mask_png)))
    assert mask.shape == (HEIGHT, WIDTH)
    assert mask.max() == 255 and mask.min() == 0
    assert mask[30, 30] == 255, "polygon interior should be filled"
    assert mask[5, 5] == 0, "outside the polygon should stay background"


def test_coco_area_is_what_the_polygon_encloses(cache_dir, tmp_path):
    """Evaluation sorts objects into small, medium and large by this number."""
    repo = _project(cache_dir / "fidelity-area", "Area", SetupType.SEGMENTATION, ["road"])
    triangle = Polygon.from_flat([10, 10, 60, 10, 10, 50])
    repo.annotations.replace(
        repo.images.all()[0].image_id,
        [Annotation(label="road", kind=AnnotationKind.POLYGON, polygon=triangle)],
        user_id=1,
    )
    coco = json.loads(_entries(repo, "COCO", tmp_path)["annotations/instances_train.json"])
    (annotation,) = coco["annotations"]
    assert annotation["bbox"] == [10.0, 10.0, 50.0, 40.0]
    assert annotation["area"] == 50 * 40 / 2


def test_coco_text_area_is_what_the_region_encloses(cache_dir, tmp_path):
    repo = _project(cache_dir / "fidelity-text-area", "Text", SetupType.OCR, ["text"])
    box = BBox(40, 40, 40, 20)
    repo.annotations.replace(
        repo.images.all()[0].image_id,
        [Annotation(label="text", kind=AnnotationKind.OBBOX, box=box, rotation=45.0, text="hi")],
        user_id=1,
    )
    coco = json.loads(_entries(repo, "COCO_TEXT", tmp_path)["annotations/coco_text_train.json"])
    (annotation,) = coco["annotations"]
    assert annotation["area"] == pytest.approx(box.area)


def test_classification_csv_exports(cache_dir, tmp_path):
    """Regression: this raised AttributeError because the image list was
    passed where the splits mapping was expected."""
    repo = _project(cache_dir / "fidelity-cls", "Cls", SetupType.CLASSIFICATION, ["cat", "dog"])
    first, second = repo.images.all()[:2]
    repo.annotations.replace(
        first.image_id, [Annotation(label="cat", kind=AnnotationKind.CLASSIFICATION)], user_id=1
    )
    repo.annotations.replace(
        second.image_id, [Annotation(label="dog", kind=AnnotationKind.CLASSIFICATION)], user_id=1
    )

    rows = _entries(repo, "CSV", tmp_path)["annotation/train.csv"].decode().splitlines()
    assert rows[0] == "image_id,image_name,class_name"
    assert {r.rsplit(",", 1)[1] for r in rows[1:]} == {"cat", "dog"}


def test_rejects_formats_a_geometry_cannot_express(bbox_project, cache_dir, tmp_path):
    with pytest.raises(ValidationFailed):
        VFExporter(project=bbox_project, path=str(tmp_path), format="NONSENSE")

    obb = _project(cache_dir / "fidelity-obb-reject", "ObbReject", SetupType.ORIENTED_BOUNDING_BOX, ["ship"])
    with pytest.raises(ValidationFailed):
        VFExporter(project=obb, path=str(tmp_path), format="COCO")


def test_bounding_box_may_request_any_image_format(bbox_project, tmp_path):
    """Long-standing behaviour: a box project can ask for MASK. Its boxes are filled, where they were left out."""
    entries = _entries(bbox_project, "MASK", tmp_path)
    mask = np.array(Image.open(io.BytesIO(entries["train/labels/im0.png"])))
    assert mask[35, 30] == mask[20, 70] == 255
    assert mask[5, 5] == 0


def test_export_writes_a_zip_to_disk(bbox_project, tmp_path):
    written = Path(VFExporter(project=bbox_project, path=str(tmp_path), format="COCO").export())
    assert written.exists() and zipfile.is_zipfile(written)
    assert written.name == "Bbox_COCO.zip"


def test_exporter_accepts_a_repository(tmp_path) -> None:
    """The legacy project model is gone; the exporter takes a repository.

    Replaces an earlier test that pinned duck-typing against
    ``visiofirm.models.project.Project``, which no longer exists.
    """
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.exporter import VFExporter

    repo = ProjectRepository.create(
        tmp_path / f"Dup-{uuid.uuid4().hex[:8]}",
        name="Dup",
        setup_type=SetupType.BOUNDING_BOX,
        org_id=ensure_organisation(),
    )
    repo.classes.add(["car"])
    exported = VFExporter(project=repo, path=str(tmp_path), format="COCO").repo
    assert exported.project_id == repo.project_id


@pytest.fixture
def video_project(cache_dir: Path) -> ProjectRepository:
    import cv2

    root = cache_dir / "fidelity-video"
    repo = ProjectRepository.create(
        root / f"Vid-{uuid.uuid4().hex[:8]}",
        name="Vid",
        setup_type=SetupType.VIDEO_SEGMENTATION,
        org_id=ensure_organisation(),
    )
    repo.classes.add(["road"])
    repo.videos_dir.mkdir(parents=True, exist_ok=True)
    path = repo.videos_dir / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (WIDTH, HEIGHT))
    rng = np.random.default_rng(4)
    for _ in range(10):
        writer.write(rng.integers(0, 255, (HEIGHT, WIDTH, 3), dtype=np.uint8))
    writer.release()

    video_id = repo.videos.add(VideoRecord(0, str(path.resolve()), "clip.mp4", 1.0, 10.0, 10, WIDTH, HEIGHT))
    repo.videos.register_frames(video_id, target_fps=5.0)
    for frame in (2, 4):
        repo.annotations.replace(
            repo.videos.frame_image_id(video_id, frame),
            [
                Annotation(
                    label="road",
                    kind=AnnotationKind.POLYGON,
                    polygon=Polygon.from_flat([5, 5, 50, 5, 50, 40, 5, 40]),
                )
            ],
            user_id=1,
        )
    return repo


def test_coco_video_keys_frames_by_number(video_project, tmp_path):
    entries = _entries(video_project, "COCO_SEG_VIDEO", tmp_path)
    coco = json.loads(entries["annotations/coco_video.json"])

    assert sorted(image["frame_index"] for image in coco["images"]) == [2, 4]
    assert all(image["id"].startswith("clip.mp4_") for image in coco["images"])
    assert coco["annotations"][0]["segmentation"] == [[5.0, 5.0, 50.0, 5.0, 50.0, 40.0, 5.0, 40.0]]
    assert "videos/clip.mp4" in entries


def test_coco_video_area_is_what_the_polygon_encloses(video_project, tmp_path):
    video_id = video_project.videos.all()[0].video_id
    triangle = Polygon.from_flat([5, 5, 50, 5, 5, 40])
    video_project.annotations.replace(
        video_project.videos.frame_image_id(video_id, 2),
        [Annotation(label="road", kind=AnnotationKind.POLYGON, polygon=triangle)],
        user_id=1,
    )
    coco = json.loads(_entries(video_project, "COCO_SEG_VIDEO", tmp_path)["annotations/coco_video.json"])
    frames = {image["id"]: image["frame_index"] for image in coco["images"]}
    areas = {frames[annotation["image_id"]]: annotation["area"] for annotation in coco["annotations"]}
    assert areas == {2: 45 * 35 / 2, 4: 45 * 35}


def test_mask_sequence_exports(video_project, tmp_path):
    """Regression: cv2 was imported in only two of the three functions that
    used it, so this raised NameError."""
    entries = _entries(video_project, "MASK_SEQUENCE", tmp_path)
    masks = sorted(name for name in entries if name.startswith("masks/"))
    assert len(masks) == 2

    mask = np.array(Image.open(io.BytesIO(entries[masks[0]])))
    assert mask.shape == (HEIGHT, WIDTH)
    assert mask[20, 20] > 0, "polygon interior should carry an instance id"


def test_mask_video_exports_one_file_per_video(video_project, tmp_path):
    entries = _entries(video_project, "MASK_VIDEO", tmp_path)
    assert "masks/clip.mp4_mask_video.mp4" in entries
    assert len(entries["masks/clip.mp4_mask_video.mp4"]) > 0


def test_mot_requires_a_detection_project(video_project, tmp_path):
    with pytest.raises(ValidationFailed):
        VFExporter(project=video_project, path=str(tmp_path), format="MOT")


@pytest.mark.parametrize(
    ("title", "written"),
    [
        ("Cars / night 2026", "Cars _ night 2026_COCO.zip"),
        ("../../beside", "_.._beside_COCO.zip"),
        ('a:b*"c"', "a_b__c__COCO.zip"),
        ("街景", "街景_COCO.zip"),
        ("y" * 300, "y" * 200 + "_COCO.zip"),
    ],
)
def test_a_project_of_any_title_is_exported(bbox_project, tmp_path, title: str, written: str) -> None:
    exporter = VFExporter(project=bbox_project, path=str(tmp_path / "in" / "out"), format="COCO")
    exporter.project_name = title
    out = Path(exporter.export())
    assert out == tmp_path / "in" / "out" / written and out.is_file()
