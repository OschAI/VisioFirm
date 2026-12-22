"""Round trips for the interoperability formats: export, then import, gives back
the same geometry, attributes, skeleton points and (for CVAT XML) video tracks.

Covers the new formats (CVAT XML 1.1 images and video tracks, Label Studio
JSON with predictions kept as predictions, LabelMe JSON, DOTA) and the older
ones (COCO, YOLO pose/obb) where attributes or skeletons travel.
"""

from __future__ import annotations

import io
import json
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from conftest import ensure_organisation
from PIL import Image

from visiofirm.annotypes.extended import derived_bbox
from visiofirm.annotypes.keypoints import KeypointsGeometry
from visiofirm.annotypes.keypoints import points_of as kp_points
from visiofirm.annotypes.point import PointGeometry, point_of
from visiofirm.annotypes.polyline import PolylineGeometry
from visiofirm.annotypes.polyline import points_of as line_points
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import (
    Annotation,
    AnnotationKind,
    BBox,
    Polygon,
    SetupType,
    VideoRecord,
)
from visiofirm.exporter import VFExporter
from visiofirm.fields import AttributeDef, dump_values, load_values
from visiofirm.schemas import RejectedFile
from visiofirm.services.importing import import_annotations
from visiofirm.skeletons import COCO17, Skeleton

WIDTH, HEIGHT = 160, 120

ATTRS = [
    AttributeDef(key="occluded", type="bool"),
    AttributeDef(key="color", type="select", options=["red", "blue"]),
    AttributeDef(key="tags", type="multi", options=["a", "b", "c"]),
    AttributeDef(key="score", type="number"),
    AttributeDef(key="note", type="text"),
]
VALUES = {"occluded": True, "color": "red", "tags": ["a", "c"], "score": 2, "note": "hello"}


def _close(actual, expected, abs=1e-6) -> bool:
    """Point lists compare coordinate by coordinate with a tolerance."""
    if len(actual) != len(expected):
        return False
    return all(tuple(a) == pytest.approx(tuple(e), abs=abs) for a, e in zip(actual, expected, strict=True))


def _project(
    root: Path,
    setup: SetupType,
    classes: list[str],
    *,
    attrs: list[AttributeDef] | None = None,
    skeleton: Skeleton | None = None,
    images: int = 1,
) -> ProjectRepository:
    folder = f"fmt-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        root / folder, name=folder, setup_type=setup, org_id=ensure_organisation()
    )
    repo.add_classes(classes)
    if attrs is not None or skeleton is not None:
        for name in classes:
            repo.set_class_schema(name, attributes=attrs or [], skeleton=skeleton)
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    for index in range(images):
        path = repo.images_dir / f"im{index}.png"
        rng = np.random.default_rng(index)
        Image.fromarray(rng.integers(0, 255, (HEIGHT, WIDTH, 3), dtype=np.uint8)).save(path)
        entries.append((str(path.resolve()), WIDTH, HEIGHT))
    repo.add_images(entries)
    return repo


def _export(repo: ProjectRepository, fmt: str, tmp_path: Path) -> Path:
    payload = VFExporter(project=repo, path=str(tmp_path), format=fmt)._generate_export()
    target = tmp_path / f"export-{fmt}-{uuid.uuid4().hex[:6]}"
    target.mkdir()
    with zipfile.ZipFile(io.BytesIO(payload.getvalue())) as archive:
        archive.extractall(target)
    return target


def _seed(repo: ProjectRepository, items: list[Annotation], image_index: int = 0) -> None:
    image_id = repo.images()[image_index].image_id
    repo.replace_annotations(image_id, items, user_id=1)


def _only(repo: ProjectRepository, image_index: int = 0) -> list[Annotation]:
    return repo.annotations(repo.images()[image_index].image_id, predictions=False)


def _with_attrs(annotation: Annotation, values: dict[str, object] | None = None) -> Annotation:
    from dataclasses import replace

    return replace(annotation, attributes=dump_values(values or VALUES))


def _box(label: str = "car", *, attrs: bool = True, box: BBox | None = None) -> Annotation:
    base = Annotation(label=label, kind=AnnotationKind.RECT, box=box or BBox(12, 15, 40, 30))
    return _with_attrs(base) if attrs else base


def _polygon(label: str = "road", *, attrs: bool = True) -> Annotation:
    base = Annotation(
        label=label,
        kind=AnnotationKind.POLYGON,
        polygon=Polygon.from_flat([10, 10, 80, 12, 60, 70, 15, 50]),
    )
    return _with_attrs(base) if attrs else base


def _line(label: str = "route", *, attrs: bool = True) -> Annotation:
    points = [(10.0, 20.0), (40.0, 50.0), (90.0, 45.0)]
    base = Annotation(
        label=label,
        kind=AnnotationKind.POLYLINE,
        box=derived_bbox([tuple(p) for p in points]),
        geometry=PolylineGeometry(points=points).model_dump_json(),
    )
    return _with_attrs(base) if attrs else base


def _point(label: str = "dot", *, attrs: bool = True) -> Annotation:
    base = Annotation(
        label=label,
        kind=AnnotationKind.POINT,
        geometry=PointGeometry(x=25.5, y=33.25).model_dump_json(),
    )
    return _with_attrs(base) if attrs else base


def _pose_values() -> list[tuple[float, float, int]]:
    return [
        (10.0 + index * 2, 20.0 + index, 0 if index % 5 == 0 else (1 if index % 4 == 0 else 2))
        for index in range(len(COCO17.points))
    ]


def _pose(label: str = "person", *, attrs: bool = True) -> Annotation:
    points = _pose_values()
    placed = [p for p in points if p[2] > 0] or points
    base = Annotation(
        label=label,
        kind=AnnotationKind.KEYPOINTS,
        box=derived_bbox([tuple(p) for p in placed]),
        geometry=KeypointsGeometry(points=points).model_dump_json(exclude_none=True),
    )
    return _with_attrs(base) if attrs else base


def _assert_attrs(annotation: Annotation, expected: dict[str, object] | None = None) -> None:
    assert load_values(annotation.attributes) == (expected or VALUES)


# ------------------------------------------------------------------ CVAT images
def test_cvat_box_round_trip_with_attributes(tmp_path):
    first = _project(tmp_path, SetupType.BOUNDING_BOX, ["car"], attrs=ATTRS)
    _seed(first, [_box()])
    folder = _export(first, "CVAT_XML", tmp_path)
    xml = ET.parse(folder / "annotations" / "annotations.xml").getroot()
    box = xml.find("image/box")
    assert box is not None and box.get("label") == "car"
    assert box.find("attribute[@name='color']").text == "red"

    second = _project(tmp_path, SetupType.BOUNDING_BOX, ["car"], attrs=ATTRS)
    assert import_annotations(second, folder) == 1
    (back,) = _only(second)
    assert back.kind is AnnotationKind.RECT and back.label == "car"
    assert back.box.xywh == pytest.approx((12, 15, 40, 30))
    _assert_attrs(back)


def test_cvat_polygon_round_trip(tmp_path):
    first = _project(tmp_path, SetupType.SEGMENTATION, ["road"], attrs=ATTRS)
    _seed(first, [_polygon()])
    folder = _export(first, "CVAT_XML", tmp_path)
    second = _project(tmp_path, SetupType.SEGMENTATION, ["road"], attrs=ATTRS)
    assert import_annotations(second, folder) == 1
    (back,) = _only(second)
    assert back.kind is AnnotationKind.POLYGON
    assert back.polygon.points == pytest.approx((10, 10, 80, 12, 60, 70, 15, 50))
    _assert_attrs(back)


def test_cvat_polyline_and_point_round_trip(tmp_path):
    for type_key, classes, annotation, check in (
        (
            "polyline",
            ["route"],
            _line(),
            lambda a: _close(line_points(a), [(10, 20), (40, 50), (90, 45)]),
        ),
        ("point", ["dot"], _point(), lambda a: point_of(a) == pytest.approx((25.5, 33.25))),
    ):
        first = _multi_task_project(tmp_path, type_key, classes)
        _seed(first, [annotation])
        folder = _export(first, "CVAT_XML", tmp_path)
        second = _multi_task_project(tmp_path, type_key, classes)
        assert import_annotations(second, folder) == 1
        (back,) = _only(second)
        assert check(back), (type_key, back)
        _assert_attrs(back)


def _multi_task_project(
    root: Path,
    type_key: str,
    classes: list[str],
    *,
    attrs: list[AttributeDef] | None = ATTRS,
    skeleton: Skeleton | None = None,
) -> ProjectRepository:
    folder = f"fmt-mt-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        root / folder, name=folder, setup_type=SetupType.MULTI_TASK, org_id=ensure_organisation()
    )
    repo.add_task(type_key, type_key, type_key.title())
    repo.for_task(type_key).add_classes(classes)
    if attrs is not None or skeleton is not None:
        repo.for_task(type_key).set_class_schema(classes[0], attributes=attrs or [], skeleton=skeleton)
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    path = repo.images_dir / "im0.png"
    Image.fromarray(np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)).save(path)
    repo.add_images([(str(path.resolve()), WIDTH, HEIGHT)])
    return repo


def test_cvat_skeleton_round_trip(tmp_path):
    project = _multi_task_project(tmp_path, "keypoints", ["person"], skeleton=COCO17)
    _seed(project, [_pose()])
    folder = _export(project, "CVAT_XML", tmp_path)
    xml = ET.parse(folder / "annotations" / "annotations.xml").getroot()
    skeleton = xml.find("image/skeleton")
    assert skeleton is not None and skeleton.get("label") == "person"
    assert skeleton.find("points").get("label") == "nose"
    label_meta = xml.find("meta/task/labels/label")
    assert label_meta is not None and label_meta.findtext("type") == "skeleton"
    assert label_meta.find("sublabels/label/name").text == "nose"

    second = _multi_task_project(tmp_path, "keypoints", ["person"], skeleton=COCO17)
    assert import_annotations(second, folder) == 1
    (back,) = _only(second)
    assert back.kind is AnnotationKind.KEYPOINTS
    assert _close(kp_points(back), _pose_values())
    assert back.box.xywh == pytest.approx(_pose().box.xywh)
    _assert_attrs(back)


# ------------------------------------------------------------------ video CVAT
def _video_project(root: Path, setup: SetupType, classes: list[str]):
    folder = f"fmt-video-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        root / folder, name=folder, setup_type=setup, org_id=ensure_organisation()
    )
    repo.add_classes(classes)
    return repo


def _add_clip(repo: ProjectRepository, tmp_path: Path, name: str = "clip.mp4") -> tuple[int, VideoRecord]:
    path = tmp_path / name
    record = VideoRecord(
        video_id=0,
        path=str(path),
        name=name,
        duration=4.0,
        fps=5.0,
        frame_count=20,
        width=WIDTH,
        height=HEIGHT,
    )
    video_id = repo.add_video(record)
    repo.register_frames(video_id, target_fps=5.0)
    return video_id, record


def test_cvat_video_tracks_attributes_and_import(tmp_path):
    attrs = [
        AttributeDef(key="color", type="select", options=["red", "blue"], scope="track"),
        AttributeDef(key="occluded", type="bool", scope="frame"),
    ]
    first = _video_project(tmp_path, SetupType.VIDEO_DETECTION, ["car", "bus"])
    first.set_class_schema("car", attributes=attrs, skeleton=None)
    first.set_class_schema("bus", attributes=attrs, skeleton=None)
    video_id, _ = _add_clip(first, tmp_path)
    track = first.create_track(video_id, "car", attributes=dump_values({"color": "red"}), created_by=1)
    frames = [0, 2, 4]
    for index, frame in enumerate(frames):
        image_id = first.frame_image_id(video_id, frame)
        first.replace_annotations(
            image_id,
            [
                Annotation(
                    label="car",
                    kind=AnnotationKind.RECT,
                    box=BBox(10 + index * 5, 20, 30, 20),
                    attributes=dump_values({"occluded": index % 2 == 0}),
                    track_id=track.track_id,
                )
            ],
            user_id=1,
            mark_reviewed=False,
        )

    folder = _export(first, "CVAT_XML", tmp_path)
    xml = ET.parse(folder / "annotations" / "clip.xml").getroot()
    track_el = xml.find("track")
    assert track_el is not None and track_el.get("label") == "car"
    assert [child.get("frame") for child in track_el.findall("box")] == ["0", "2", "4"]
    assert track_el.find("box/attribute[@name='color']").text == "red"

    second = _video_project(tmp_path, SetupType.VIDEO_DETECTION, ["car", "bus"])
    second.set_class_schema("car", attributes=attrs, skeleton=None)
    second.set_class_schema("bus", attributes=attrs, skeleton=None)
    new_video_id, _ = _add_clip(second, tmp_path)
    assert import_annotations(second, folder) == 3
    tracks = second.tracks(new_video_id)
    assert len(tracks) == 1 and tracks[0].label == "car"
    assert load_values(tracks[0].attributes) == {"color": "red"}
    restored = second.video_annotations(new_video_id)
    assert sorted(restored) == frames
    for index, frame in enumerate(frames):
        (item,) = restored[frame]
        assert item.label == "car" and item.track_id == tracks[0].track_id
        assert item.box.xywh == pytest.approx((10 + index * 5, 20, 30, 20))
        assert load_values(item.attributes) == {"occluded": index % 2 == 0}


def test_cvat_video_skeleton_track_round_trip(tmp_path):
    attrs = [AttributeDef(key="occluded", type="bool", scope="frame")]
    first = _video_project(tmp_path, SetupType.VIDEO_KEYPOINTS, ["person"])
    first.set_class_schema("person", attributes=attrs, skeleton=COCO17)
    video_id, _ = _add_clip(first, tmp_path)
    track = first.create_track(video_id, "person", attributes=dump_values({}), created_by=1)
    for shift in (0, 2):
        image_id = first.frame_image_id(video_id, shift)
        points = [(x + shift, y + shift * 2, v) for x, y, v in _pose_values()]
        annotation = Annotation(
            label="person",
            kind=AnnotationKind.KEYPOINTS,
            box=derived_bbox([tuple(p) for p in points if p[2] > 0] or points),
            geometry=KeypointsGeometry(points=points).model_dump_json(exclude_none=True),
            attributes=dump_values({"occluded": shift == 2}),
            track_id=track.track_id,
        )
        first.replace_annotations(image_id, [annotation], user_id=1, mark_reviewed=False)

    folder = _export(first, "CVAT_XML", tmp_path)
    second = _video_project(tmp_path, SetupType.VIDEO_KEYPOINTS, ["person"])
    second.set_class_schema("person", attributes=attrs, skeleton=COCO17)
    new_video_id, _ = _add_clip(second, tmp_path)
    assert import_annotations(second, folder) == 2
    restored = second.video_annotations(new_video_id)
    assert sorted(restored) == [0, 2]
    (tracks,) = second.tracks(new_video_id)
    for shift in (0, 2):
        (item,) = restored[shift]
        assert item.track_id == tracks.track_id
        expected = [(x + shift, y + shift * 2, v) for x, y, v in _pose_values()]
        assert _close(kp_points(item), expected)
        assert load_values(item.attributes) == {"occluded": shift == 2}


# ------------------------------------------------------------------ Label Studio
def test_label_studio_round_trip_and_predictions(tmp_path):
    first = _project(tmp_path, SetupType.BOUNDING_BOX, ["car"], attrs=ATTRS)
    human = _box()
    prediction = Annotation(
        label="car",
        kind=AnnotationKind.RECT,
        box=BBox(70, 30, 25, 25),
        confidence=0.85,
        attributes=dump_values({"color": "blue", "occluded": False}),
    )
    image_id = first.images()[0].image_id
    first.replace_annotations(image_id, [human], user_id=1)
    first.add_predictions(image_id, [prediction], origin="model:test")

    folder = _export(first, "LABEL_STUDIO", tmp_path)
    tasks = json.loads((folder / "annotations" / "labelstudio_train.json").read_text())
    assert len(tasks) == 1 and len(tasks[0]["annotations"]) == 1 and len(tasks[0]["predictions"]) == 1
    region = tasks[0]["annotations"][0]["result"][0]
    assert region["type"] == "rectanglelabels" and region["value"]["rectanglelabels"] == ["car"]
    assert region["value"]["x"] == pytest.approx(12 / WIDTH * 100)
    assert region["meta"]["attributes"]["color"] == "red"
    assert tasks[0]["predictions"][0]["result"][0]["score"] == pytest.approx(0.85)

    second = _project(tmp_path, SetupType.BOUNDING_BOX, ["car"], attrs=ATTRS)
    assert import_annotations(second, folder) == 1
    (back,) = _only(second)
    assert back.box.xywh == pytest.approx((12, 15, 40, 30))
    _assert_attrs(back)
    (pred,) = second.annotations(second.images()[0].image_id, predictions=True)
    assert pred.confidence == pytest.approx(0.85)
    assert pred.box.xywh == pytest.approx((70, 30, 25, 25))
    assert load_values(pred.attributes) == {"occluded": False, "color": "blue"}


def test_label_studio_predictions_only_keep_human_annotations(tmp_path):
    repo = _project(tmp_path, SetupType.BOUNDING_BOX, ["car"], attrs=ATTRS)
    _seed(repo, [_box()])
    folder = tmp_path / "ls-predictions"
    folder.mkdir()
    document = [
        {
            "data": {"image": "/data/local-files/?d=im0.png"},
            "predictions": [
                {
                    "id": 1,
                    "score": 0.7,
                    "result": [
                        {
                            "id": "r1",
                            "type": "rectanglelabels",
                            "from_name": "label",
                            "to_name": "image",
                            "original_width": WIDTH,
                            "original_height": HEIGHT,
                            "value": {
                                "x": 50,
                                "y": 25,
                                "width": 25,
                                "height": 25,
                                "rotation": 0,
                                "rectanglelabels": ["car"],
                            },
                            "meta": {"attributes": VALUES},
                        }
                    ],
                }
            ],
        }
    ]
    (folder / "predictions.json").write_text(json.dumps(document), encoding="utf-8")
    image_id = repo.images()[0].image_id
    assert import_annotations(repo, folder) == 1
    assert import_annotations(repo, folder) == 1
    humans = repo.annotations(image_id, predictions=False)
    predictions = repo.annotations(image_id, predictions=True)
    assert len(humans) == 1 and humans[0].box.xywh == pytest.approx((12, 15, 40, 30))
    assert len(predictions) == 1 and predictions[0].confidence == pytest.approx(0.7)
    assert predictions[0].box.xywh == pytest.approx((80, 30, 40, 30))
    assert load_values(predictions[0].attributes) == VALUES
    _assert_attrs(humans[0])


def test_label_studio_polygon_polyline_point_and_classification(tmp_path):
    polygon_project = _project(tmp_path, SetupType.SEGMENTATION, ["road"], attrs=ATTRS)
    _seed(polygon_project, [_polygon()])
    folder = _export(polygon_project, "LABEL_STUDIO", tmp_path)
    second = _project(tmp_path, SetupType.SEGMENTATION, ["road"], attrs=ATTRS)
    assert import_annotations(second, folder) == 1
    (back,) = _only(second)
    assert back.polygon.points == pytest.approx((10, 10, 80, 12, 60, 70, 15, 50))
    _assert_attrs(back)

    line_project = _multi_task_project(tmp_path, "polyline", ["route"])
    _seed(line_project, [_line()])
    folder = _export(line_project, "LABEL_STUDIO", tmp_path)
    line_back = _multi_task_project(tmp_path, "polyline", ["route"])
    assert import_annotations(line_back, folder) == 1
    (back,) = _only(line_back)
    assert _close(line_points(back), [(10, 20), (40, 50), (90, 45)])
    _assert_attrs(back)

    point_project = _multi_task_project(tmp_path, "point", ["dot"])
    _seed(point_project, [_point()])
    folder = _export(point_project, "LABEL_STUDIO", tmp_path)
    point_back = _multi_task_project(tmp_path, "point", ["dot"])
    assert import_annotations(point_back, folder) == 1
    (back,) = _only(point_back)
    assert point_of(back) == pytest.approx((25.5, 33.25))
    _assert_attrs(back)

    class_project = _project(tmp_path, SetupType.CLASSIFICATION, ["cat"])
    _seed(class_project, [Annotation(label="cat", kind=AnnotationKind.CLASSIFICATION)])
    folder = _export(class_project, "LABEL_STUDIO", tmp_path)
    class_back = _project(tmp_path, SetupType.CLASSIFICATION, ["cat"])
    assert import_annotations(class_back, folder) == 1
    (back,) = _only(class_back)
    assert back.label == "cat" and back.kind is AnnotationKind.CLASSIFICATION


# ------------------------------------------------------------------ LabelMe
def test_labelme_round_trip_box_polygon_polyline_point(tmp_path):
    box_project = _project(tmp_path, SetupType.BOUNDING_BOX, ["car"], attrs=ATTRS)
    _seed(box_project, [_box()])
    folder = _export(box_project, "LABELME", tmp_path)
    box_back = _project(tmp_path, SetupType.BOUNDING_BOX, ["car"], attrs=ATTRS)
    assert import_annotations(box_back, folder) == 1
    (back,) = _only(box_back)
    assert back.box.xywh == pytest.approx((12, 15, 40, 30))
    _assert_attrs(back)

    poly_project = _project(tmp_path, SetupType.SEGMENTATION, ["road"], attrs=ATTRS)
    _seed(poly_project, [_polygon()])
    folder = _export(poly_project, "LABELME", tmp_path)
    poly_back = _project(tmp_path, SetupType.SEGMENTATION, ["road"], attrs=ATTRS)
    assert import_annotations(poly_back, folder) == 1
    (back,) = _only(poly_back)
    assert back.polygon.points == pytest.approx((10, 10, 80, 12, 60, 70, 15, 50))
    _assert_attrs(back)

    line_project = _multi_task_project(tmp_path, "polyline", ["route"])
    _seed(line_project, [_line()])
    folder = _export(line_project, "LABELME", tmp_path)
    line_back = _multi_task_project(tmp_path, "polyline", ["route"])
    assert import_annotations(line_back, folder) == 1
    (back,) = _only(line_back)
    assert _close(line_points(back), [(10, 20), (40, 50), (90, 45)])
    _assert_attrs(back)

    point_project = _multi_task_project(tmp_path, "point", ["dot"])
    _seed(point_project, [_point()])
    folder = _export(point_project, "LABELME", tmp_path)
    point_back = _multi_task_project(tmp_path, "point", ["dot"])
    assert import_annotations(point_back, folder) == 1
    (back,) = _only(point_back)
    assert point_of(back) == pytest.approx((25.5, 33.25))
    _assert_attrs(back)


# ------------------------------------------------------------------ DOTA and OBB
@pytest.mark.parametrize("rotation", [0.0, 30.0, -45.0, 90.0])
def test_dota_obb_round_trip(tmp_path, rotation):
    first = _project(tmp_path, SetupType.ORIENTED_BOUNDING_BOX, ["ship"])
    _seed(
        first,
        [Annotation(label="ship", kind=AnnotationKind.OBBOX, box=BBox(30, 40, 50, 20), rotation=rotation)],
    )
    folder = _export(first, "DOTA", tmp_path)
    text = (folder / "labelTxt" / "im0.txt").read_text().strip()
    parts = text.split()
    assert len(parts) == 10 and parts[8] == "ship"

    second = _project(tmp_path, SetupType.ORIENTED_BOUNDING_BOX, ["ship"])
    assert import_annotations(second, folder) == 1
    (back,) = _only(second)
    assert back.kind is AnnotationKind.OBBOX
    assert back.box.xywh == pytest.approx((30, 40, 50, 20), abs=1e-6)
    assert back.rotation == pytest.approx(rotation, abs=1e-6)


def test_dota_difficult_is_the_classes_own_attribute(tmp_path):
    """The mark travels with a true/false attribute named difficult, and is 0 without one."""
    box = Annotation(label="ship", kind=AnnotationKind.OBBOX, box=BBox(30, 40, 50, 20), rotation=30.0)
    marked = [AttributeDef(key="difficult", type="bool")]
    first = _project(tmp_path, SetupType.ORIENTED_BOUNDING_BOX, ["ship"], attrs=marked)
    hard = replace(box, box=BBox(10, 10, 20, 10))
    _seed(first, [_with_attrs(hard, {"difficult": True}), _with_attrs(box, {"difficult": False})])
    folder = _export(first, "DOTA", tmp_path)
    rows = (folder / "labelTxt" / "im0.txt").read_text().splitlines()
    assert [row.split()[-1] for row in rows] == ["1", "0"]

    second = _project(tmp_path, SetupType.ORIENTED_BOUNDING_BOX, ["ship"], attrs=marked)
    assert import_annotations(second, folder) == 1
    assert [load_values(item.attributes)["difficult"] for item in _only(second)] == [True, False]

    plain = _project(tmp_path, SetupType.ORIENTED_BOUNDING_BOX, ["ship"])
    reported: list[RejectedFile] = []
    assert import_annotations(plain, folder, rejected=reported) == 1
    assert [load_values(item.attributes) for item in _only(plain)] == [{}, {}]
    assert [(file.filename, file.reason.split(":")[0]) for file in reported] == [
        ("im0.txt", "1 difficult mark dropped")
    ]
    again = _export(plain, "DOTA", tmp_path)
    assert [row.split()[-1] for row in (again / "labelTxt" / "im0.txt").read_text().splitlines()] == [
        "0",
        "0",
    ]


@pytest.mark.parametrize("name", ["small vehicle", "small\tvehicle", "small\nvehicle"])
def test_dota_writes_a_name_as_one_token_and_reads_it_back(tmp_path, name):
    """A row is ten space-separated tokens: a name of two words would lose its object."""
    box = Annotation(label=name, kind=AnnotationKind.OBBOX, box=BBox(30, 40, 50, 20), rotation=30.0)
    first = _project(tmp_path, SetupType.ORIENTED_BOUNDING_BOX, [name])
    _seed(first, [box])
    folder = _export(first, "DOTA", tmp_path)
    (row,) = (folder / "labelTxt" / "im0.txt").read_text().splitlines()
    assert row.split()[8:] == ["small_vehicle", "0"]

    second = _project(tmp_path, SetupType.ORIENTED_BOUNDING_BOX, [name])
    assert import_annotations(second, folder) == 1
    assert [item.label for item in _only(second)] == [name]


@pytest.mark.parametrize("rotation", [0.0, 30.0, -45.0])
def test_label_studio_obb_round_trip(tmp_path, rotation):
    first = _project(tmp_path, SetupType.ORIENTED_BOUNDING_BOX, ["ship"])
    _seed(
        first,
        [
            Annotation(
                label="ship",
                kind=AnnotationKind.OBBOX,
                box=BBox(30, 40, 50, 20),
                rotation=rotation,
                attributes=dump_values({"color": "blue", "occluded": False}),
            )
        ],
    )
    folder = _export(first, "LABEL_STUDIO", tmp_path)
    second = _project(
        tmp_path,
        SetupType.ORIENTED_BOUNDING_BOX,
        ["ship"],
        attrs=[
            AttributeDef(key="occluded", type="bool"),
            AttributeDef(key="color", type="select", options=["red", "blue"]),
        ],
    )
    assert import_annotations(second, folder) == 1
    (back,) = _only(second)
    assert back.kind is AnnotationKind.OBBOX
    assert back.box.xywh == pytest.approx((30, 40, 50, 20))
    assert back.rotation == pytest.approx(rotation)


# ------------------------------------------------------------------ older formats
def test_coco_box_attributes_and_keypoints_round_trip(tmp_path):
    first = _project(tmp_path, SetupType.BOUNDING_BOX, ["car"], attrs=ATTRS)
    _seed(first, [_box()])
    folder = _export(first, "COCO", tmp_path)
    coco = json.loads((folder / "annotations" / "instances_train.json").read_text())
    assert coco["annotations"][0]["attributes"]["color"] == "red"
    second = _project(tmp_path, SetupType.BOUNDING_BOX, ["car"], attrs=ATTRS)
    assert import_annotations(second, folder) == 1
    (back,) = _only(second)
    assert back.box.xywh == pytest.approx((12, 15, 40, 30))
    _assert_attrs(back)

    pose_first = _multi_task_project(tmp_path, "keypoints", ["person"], attrs=ATTRS, skeleton=COCO17)
    _seed(pose_first, [_pose()])
    folder = _export(pose_first, "COCO", tmp_path)
    pose_second = _multi_task_project(tmp_path, "keypoints", ["person"], attrs=ATTRS, skeleton=COCO17)
    assert import_annotations(pose_second, folder) == 1
    (back,) = _only(pose_second)
    assert _close(kp_points(back), _pose_values())
    _assert_attrs(back)


def test_yolo_pose_and_obb_round_trip(tmp_path):
    pose_first = _multi_task_project(tmp_path, "keypoints", ["person"], attrs=None, skeleton=COCO17)
    _seed(pose_first, [_pose(attrs=False)])
    folder = _export(pose_first, "YOLO", tmp_path)
    pose_second = _multi_task_project(tmp_path, "keypoints", ["person"], attrs=None, skeleton=COCO17)
    assert import_annotations(pose_second, folder) == 1
    (back,) = _only(pose_second)
    assert _close(kp_points(back), _pose_values(), abs=1e-4)

    obb_first = _project(tmp_path, SetupType.ORIENTED_BOUNDING_BOX, ["ship"])
    _seed(
        obb_first,
        [Annotation(label="ship", kind=AnnotationKind.OBBOX, box=BBox(30, 40, 50, 20), rotation=30.0)],
    )
    folder = _export(obb_first, "YOLO", tmp_path)
    obb_second = _project(tmp_path, SetupType.ORIENTED_BOUNDING_BOX, ["ship"])
    assert import_annotations(obb_second, folder) == 1
    (back,) = _only(obb_second)
    assert back.box.xywh == pytest.approx((30, 40, 50, 20), abs=1e-4)
    assert back.rotation == pytest.approx(30.0, abs=1e-4)


def test_formats_are_listed_in_the_registry():
    from visiofirm.annotypes import get_type

    box = get_type("box")
    assert {"CVAT_XML", "LABEL_STUDIO", "LABELME"} <= set(box.exporters)
    assert {"CVAT_XML", "LABEL_STUDIO", "LABELME"} <= box.importers
    assert {"video"} <= box.exporters["CVAT_XML"].media
    assert "DOTA" in get_type("obb").exporters
    assert "CVAT_XML" in get_type("keypoints").exporters
    assert "video" in get_type("keypoints").exporters["CVAT_XML"].media
    assert "LABEL_STUDIO" in get_type("classification").exporters
