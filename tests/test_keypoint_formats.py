"""Attributes, keypoints and skeletons in exports, imports and pose pre-annotation."""

from __future__ import annotations

import io
import json
import zipfile

import attribute_fixtures
import pytest
from attribute_fixtures import HEIGHT, WIDTH, _new_project, _points

from visiofirm.core.skeletons import COCO17
from visiofirm.domain import AnnotationKind

client = attribute_fixtures.client
project = attribute_fixtures.project


# ------------------------------------------------------- exports and imports
@pytest.fixture
def labelled(client, project) -> str:
    """A pose on the first picture, a polyline and a point on the second."""
    pose = {
        "label": "person",
        "keypoints": _points(),
        "attributes": {"activity": "Walking", "occluded": True},
    }
    first = client.put(
        f"/projects/{project}/images/attrpose0.png/annotations",
        params={"task": "pose"},
        json={"annotations": [pose]},
    )
    assert first.status_code == 200, first.text
    route = {"label": "route", "task": "lines", "points": [[1, 2], [9, 8]], "attributes": {"lanes": 3}}
    dot = {"label": "dot", "task": "dots", "points": [{"x": 40, "y": 18}]}
    second = client.put(
        f"/projects/{project}/images/attrpose1.png/annotations", json={"annotations": [route, dot]}
    )
    assert second.status_code == 200, second.text
    return project


def test_exports_carry_attributes_keypoints_and_skeletons(client, labelled):
    project = labelled

    def export(tasks: dict[str, str]) -> dict[str, bytes]:
        response = client.post(f"/projects/{project}/exports", json={"tasks": tasks})
        assert response.status_code == 200, response.text
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    # COCO pose task: attributes on each annotation, keypoints and skeleton in categories.
    coco = json.loads(export({"pose": "COCO"})["annotations/instances_train.json"])
    category = next(c for c in coco["categories"] if c["name"] == "person")
    assert category["keypoints"] == [point.name for point in COCO17.points]
    assert category["skeleton"][0] == [16, 14]
    pose_image_id = next(image["id"] for image in coco["images"] if image["file_name"] == "attrpose0.png")
    pose_annotation = next(
        a for a in coco["annotations"] if a["image_id"] == pose_image_id and "keypoints" in a
    )
    assert len(pose_annotation["keypoints"]) == 51
    assert pose_annotation["num_keypoints"] == sum(1 for _, _, v in _points() if v > 0)
    assert pose_annotation["attributes"]["activity"] in ("Standing", "Walking")
    assert pose_annotation["bbox"] == [11.0, 21.0, 15.0, 15.0]

    # YOLO pose: kpt_shape, flip_idx and the normalised joint triples.
    yolo = export({"pose": "YOLO"})
    manifest = yolo["data.yaml"].decode()
    assert "kpt_shape" in manifest and "- 17" in manifest and "flip_idx" in manifest
    line = yolo["train/labels/attrpose0.txt"].decode().split()
    assert len(line) == 5 + 17 * 3
    assert float(line[1]) == pytest.approx((11 + 15 / 2) / WIDTH)
    assert float(line[5]) == pytest.approx(10 / WIDTH)
    assert line[7] == "0"

    # CSV: one column per attribute key, geometry columns for the new kinds.
    import csv as csv_module

    pose_csv = list(
        csv_module.DictReader(io.StringIO(export({"pose": "CSV"})["annotation/train.csv"].decode()))
    )
    for key in ("occluded", "activity", "carrying", "posture", "note"):
        assert key in pose_csv[0]
    row = next(entry for entry in pose_csv if entry["image_name"] == "attrpose0.png")
    assert row["activity"] in ("Walking", "Standing")
    assert row["keypoints"].startswith("[[")
    assert row["keypoints"].endswith("]]")

    line_rows = list(
        csv_module.DictReader(io.StringIO(export({"lines": "CSV"})["annotation/train.csv"].decode()))
    )
    assert "lanes" in line_rows[0]
    polyline_row = next(entry for entry in line_rows if entry["class_name"] == "route")
    assert json.loads(polyline_row["points"]) == [[1.0, 2.0], [9.0, 8.0]]

    # COCO polyline and point.
    lines_coco = json.loads(export({"lines": "COCO"})["annotations/instances_train.json"])
    polyline = next(a for a in lines_coco["annotations"] if a["category_id"] == 1)
    assert polyline["segmentation"] == [[1.0, 2.0, 9.0, 8.0]]
    assert polyline["attributes"] == {"lanes": 3.0}
    dots_coco = json.loads(export({"dots": "COCO"})["annotations/instances_train.json"])
    point_annotation = dots_coco["annotations"][0]
    assert point_annotation["keypoints"] == [40.0, 18.0, 2.0]
    assert dots_coco["categories"][0]["keypoints"] == ["point"]

    # VOC attributes on the box task, and CSV columns from the class schema.
    box_path = f"/projects/{project}/images/attrpose0.png/annotations"
    assert (
        client.put(
            box_path,
            params={"task": "boxes"},
            json={
                "annotations": [
                    {
                        "label": "person",
                        "bbox": [2, 3, 20, 24],
                        "attributes": {"occluded": True, "note": "a<b"},
                    }
                ]
            },
        ).status_code
        == 200
    )
    voc = export({"boxes": "PASCAL_VOC"})["VOC2007/Annotations/attrpose0.xml"].decode()
    assert "<attributes>" in voc and "<name>occluded</name>" in voc
    assert "<value>true</value>" in voc and "a&lt;b" in voc


def test_coco_keypoints_attributes_and_yolo_pose_import(client):
    # COCO: keypoints + attributes into a pose task with a skeleton and schema.
    folder = _new_project(
        client, "ImportCocoPose", [{"key": "pose", "type": "keypoints", "classes": ["person"]}]
    )
    schema = client.put(
        f"/projects/{folder}/classes/person/schema",
        params={"task": "pose"},
        json={
            "attributes": [
                {"key": "activity", "type": "select", "options": ["Standing", "Walking"]},
                {"key": "occluded", "type": "bool"},
                {
                    "key": "posture",
                    "type": "select",
                    "options": ["Standing", "Walking"],
                    "default": "Standing",
                },
            ],
            "skeleton": "coco17",
        },
    )
    assert schema.status_code == 200, schema.text
    coco = {
        "images": [{"id": 1, "file_name": "importcocopose0.png", "width": WIDTH, "height": HEIGHT}],
        "categories": [{"id": 1, "name": "person", "keypoints": [p.name for p in COCO17.points]}],
        "annotations": [
            {
                "id": 1,
                "image_id": 1,
                "category_id": 1,
                "bbox": [5, 6, 20, 22],
                "keypoints": [value for point in _points() for value in point],
                "attributes": {"activity": "Walking", "occluded": True, "unknown": "ignored"},
            }
        ],
    }
    upload = client.post("/uploads").json()["upload_id"]
    client.post(
        f"/uploads/{upload}/batch",
        files=[
            ("files", ("coco.json", json.dumps(coco).encode(), "application/json")),
        ],
    )
    imported = client.post(f"/projects/{folder}/imports", json={"upload_id": upload})
    assert imported.status_code == 200, imported.text
    found = client.get(f"/projects/{folder}/images/importcocopose0.png/annotations").json()["annotations"]
    assert len(found) == 1 and found[0]["type"] == "keypoints"
    assert len(found[0]["keypoints"]) == 17 and found[0]["keypoints"][1] == [11.0, 21.0, 2.0]
    assert found[0]["bbox"] == [5.0, 6.0, 20.0, 22.0]
    assert found[0]["attributes"] == {
        "activity": "Walking",
        "occluded": True,
        "posture": "Standing",
    }

    # YOLO pose: 4 box values plus 17 x, y, v triples.
    folder2 = _new_project(
        client, "ImportYoloPose", [{"key": "pose", "type": "keypoints", "classes": ["person"]}]
    )
    assert (
        client.put(
            f"/projects/{folder2}/classes/person/schema",
            params={"task": "pose"},
            json={
                "attributes": [{"key": "occluded", "type": "bool", "default": True}],
                "skeleton": "coco17",
            },
        ).status_code
        == 200
    )
    cells = ["0", "0.5", "0.5", "0.5", "0.5"]
    for x, y, v in _points():
        cells += [str(x / WIDTH), str(y / HEIGHT), str(int(v))]
    upload = client.post("/uploads").json()["upload_id"]
    client.post(
        f"/uploads/{upload}/batch",
        files=[
            ("files", ("data.yaml", b"names: [person]\nkpt_shape: [17, 3]\n", "text/yaml")),
            ("files", ("importyolopose0.txt", " ".join(cells).encode(), "text/plain")),
        ],
    )
    imported = client.post(f"/projects/{folder2}/imports", json={"upload_id": upload})
    assert imported.status_code == 200, imported.text
    found = client.get(f"/projects/{folder2}/images/importyolopose0.png/annotations").json()["annotations"]
    assert len(found) == 1 and found[0]["type"] == "keypoints"
    assert len(found[0]["keypoints"]) == 17
    assert found[0]["keypoints"][0][0] == pytest.approx(10.0)
    assert found[0]["keypoints"][0][2] == 0
    assert found[0]["bbox"] == pytest.approx([16.0, 12.0, 32.0, 24.0])
    assert found[0]["attributes"] == {"occluded": True}


def test_pose_preannotation_maps_model_output():
    from fake_models import seen

    from visiofirm.services.preannotate.results import from_objects

    joints = ((10.0, 12.0, 0.8), (11.0, 13.0, 0.3), (0.0, 0.0, 0.01))
    [found] = from_objects(
        [seen("person", 0.9, (5.0, 6.0, 25.0, 28.0), joints=joints)], AnnotationKind.KEYPOINTS
    )
    assert found.kind is AnnotationKind.KEYPOINTS
    assert json.loads(found.geometry) == {
        "points": [[10.0, 12.0, 2], [11.0, 13.0, 1], [0.0, 0.0, 0]],
        "bbox": [5.0, 6.0, 20.0, 22.0],
    }


def test_free_keypoints_pairs_and_point_xy(client):
    folder = _new_project(
        client,
        "FreePose",
        [
            {"key": "pose", "type": "keypoints", "classes": ["free"]},
            {"key": "dots", "type": "point", "classes": ["dot"]},
        ],
    )
    path = f"/projects/{folder}/images/freepose0.png/annotations"
    saved = client.put(
        path,
        json={
            "annotations": [
                {"label": "free", "task": "pose", "points": [[1, 2, 2], [3, 4, 1], [5, 6, 0]]},
                {"label": "dot", "task": "dots", "x": 5, "y": 6},
            ]
        },
    )
    assert saved.status_code == 200, saved.text
    every = {a["type"]: a for a in client.get(path).json()["annotations"]}
    assert every["keypoints"]["keypoints"] == [[1.0, 2.0, 2.0], [3.0, 4.0, 1.0], [5.0, 6.0, 0.0]]
    assert every["keypoints"]["bbox"] == [1.0, 2.0, 2.0, 2.0]
    assert every["point"]["geometry"] == {"x": 5.0, "y": 6.0}
