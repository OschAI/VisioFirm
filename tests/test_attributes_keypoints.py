"""Attributes, keypoints/skeletons, polylines and points, through the API, exports and imports."""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
from PIL import Image

from visiofirm.domain import AnnotationKind
from visiofirm.skeletons import COCO17

WIDTH, HEIGHT = 64, 48


def _png(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (HEIGHT, WIDTH, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Attr", "User", "attrusr", "attr@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("attrusr").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


def _new_project(client, name: str, tasks: list[dict]) -> str:
    made = client.post("/projects", json={"name": name, "setup_type": "Multi-task", "tasks": tasks})
    assert made.status_code == 201, made.text
    folder = made.json()["name"]
    files = [("files", (f"{name.lower()}{i}.png", _png(i), "image/png")) for i in range(2)]
    uploaded = client.post(f"/projects/{folder}/images", files=files)
    assert uploaded.json()["added"] == 2, uploaded.text
    return folder


POSE_ATTRS = [
    {"key": "occluded", "type": "bool", "hotkey": "1"},
    {"key": "activity", "type": "select", "options": ["Standing", "Walking"], "required": True},
    {"key": "carrying", "type": "multi", "options": ["newspaper", "bag"]},
    {"key": "posture", "type": "select", "options": ["Standing", "Walking"], "default": "Standing"},
    {"key": "note", "type": "text"},
]


def _points(offset: float = 0.0) -> list[list[float]]:
    points = []
    for index in range(17):
        visibility = 0 if index % 5 == 0 else (1 if index % 4 == 0 else 2)
        points.append([10.0 + offset + index, 20.0 + offset + index, visibility])
    return points


@pytest.fixture(scope="module")
def project(client) -> str:
    folder = _new_project(
        client,
        "AttrPose",
        [
            {"key": "boxes", "type": "box", "classes": ["person", "car"]},
            {"key": "pose", "type": "keypoints", "classes": ["person"]},
            {"key": "lines", "type": "polyline", "classes": ["route"]},
            {"key": "dots", "type": "point", "classes": ["dot"]},
        ],
    )
    pose_schema = client.put(
        f"/projects/{folder}/classes/person/schema",
        params={"task": "pose"},
        json={"attributes": POSE_ATTRS, "skeleton": "coco17"},
    )
    assert pose_schema.status_code == 200, pose_schema.text
    box_schema = client.put(
        f"/projects/{folder}/classes/person/schema",
        params={"task": "boxes"},
        json={
            "attributes": [
                {"key": "occluded", "type": "bool"},
                {"key": "note", "type": "text"},
            ]
        },
    )
    assert box_schema.status_code == 200, box_schema.text
    route_schema = client.put(
        f"/projects/{folder}/classes/route/schema",
        params={"task": "lines"},
        json={"attributes": [{"key": "lanes", "type": "number"}]},
    )
    assert route_schema.status_code == 200, route_schema.text
    return folder


# --------------------------------------------------------------------- schemas
def test_class_schema_round_trip_and_partial_updates(client, project):
    path = f"/projects/{project}/classes/person/schema"
    found = client.get(path, params={"task": "pose"}).json()
    assert found["name"] == "person"
    assert [item["key"] for item in found["attributes"]] == [a["key"] for a in POSE_ATTRS]
    assert found["skeleton"]["name"] == "COCO person"
    assert len(found["skeleton"]["points"]) == 17 and len(found["skeleton"]["edges"]) == 19
    assert found["skeleton"]["flip"][0] == [1, 2]

    # A partial PUT keeps the field it did not name.
    cleared = client.put(path, params={"task": "pose"}, json={"skeleton": None}).json()
    assert cleared["skeleton"] is None and len(cleared["attributes"]) == 5
    restored = client.put(path, params={"task": "pose"}, json={"skeleton": "coco17"}).json()
    assert restored["skeleton"]["points"][0]["name"] == "nose"

    tasks = {t["key"]: t for t in client.get(f"/projects/{project}/tasks").json()}
    assert tasks["pose"]["class_schemas"]["person"]["skeleton"]["name"] == "COCO person"
    assert tasks["boxes"]["class_schemas"]["person"]["attributes"][0]["key"] == "occluded"

    # Refusals: track scope on an image project, bad definitions, unknown class/task.
    for body in (
        {"attributes": [{"key": "track_id", "type": "text", "scope": "track"}]},
        {"attributes": [{"key": "x", "type": "select"}]},
        {"attributes": [{"key": "1bad", "type": "text"}]},
        {"skeleton": "nope"},
        {"skeleton": {"name": "bad", "points": [{"name": "a"}], "edges": [[0, 2]]}},
    ):
        refused = client.put(path, params={"task": "pose"}, json=body)
        assert refused.status_code in (400, 422), (body, refused.text)
    assert client.get(f"/projects/{project}/classes/nope/schema", params={"task": "pose"}).status_code == 404
    assert client.get(path, params={"task": "nope"}).status_code == 404


# ---------------------------------------------------- saving, validation, approve
def test_keypoints_attributes_and_derived_box(client, project):
    path = f"/projects/{project}/images/attrpose0.png/annotations"
    response = client.put(
        path,
        params={"task": "pose"},
        json={
            "annotations": [
                {
                    "label": "person",
                    "keypoints": _points(),
                    "attributes": {
                        "occluded": False,
                        "activity": "Standing",
                        "carrying": ["newspaper"],
                        "note": "PHONE 311",
                    },
                }
            ]
        },
    )
    assert response.status_code == 200, response.text
    saved = client.get(path, params={"task": "pose"}).json()["annotations"]
    assert len(saved) == 1
    item = saved[0]
    assert item["type"] == "keypoints"
    assert len(item["keypoints"]) == 17 and item["keypoints"][0] == [10.0, 20.0, 0.0]
    assert item["bbox"] == [11.0, 21.0, 15.0, 15.0]  # unlabelled (v=0) joints are left out
    # The default applies when a value is not sent.
    assert item["attributes"] == {
        "occluded": False,
        "activity": "Standing",
        "carrying": ["newspaper"],
        "posture": "Standing",
        "note": "PHONE 311",
    }
    assert item["geometry"]["points"][0] == [10.0, 20.0, 0.0]


def test_invalid_values_and_geometry_are_refused(client, project):
    path = f"/projects/{project}/images/attrpose1.png/annotations"
    good = _points()
    for task, annotation in (
        (
            "pose",
            {
                "label": "person",
                "keypoints": good,
                "attributes": {"activity": "Standing", "carrying": ["car"]},
            },
        ),
        (
            "pose",
            {"label": "person", "keypoints": good, "attributes": {"activity": "Standing", "unknown": 1}},
        ),
        (
            "pose",
            {"label": "person", "keypoints": good, "attributes": {"activity": "Standing", "occluded": "yes"}},
        ),
        ("pose", {"label": "person", "keypoints": good[:-1], "attributes": {"activity": "Standing"}}),
        ("pose", {"label": "person", "keypoints": [[1, 2, 3]] * 17, "attributes": {"activity": "Standing"}}),
        ("lines", {"label": "route", "points": [{"x": 1, "y": 2}]}),
        ("dots", {"label": "dot"}),
    ):
        refused = client.put(path, params={"task": task}, json={"annotations": [annotation]})
        assert refused.status_code in (400, 422), (annotation, refused.status_code, refused.text)


def test_required_attributes_block_approve_but_not_drafts(client, project):
    path = f"/projects/{project}/images/attrpose0.png/annotations"
    # Replace the image's pose with one missing the required activity.
    missing = {"label": "person", "keypoints": _points(), "attributes": {"occluded": True}}
    refused = client.put(path, params={"task": "pose"}, json={"annotations": [missing]})
    assert refused.status_code == 400
    assert "Required attribute missing" in refused.json()["detail"]
    assert refused.json()["context"]["missing"][0]["attributes"] == ["activity"]

    draft = client.put(path, params={"task": "pose"}, json={"annotations": [missing], "draft": True})
    assert draft.status_code == 200, draft.text
    # A required checkbox must be checked.
    flag = client.put(
        f"/projects/{project}/classes/person/schema",
        params={"task": "pose"},
        json={"attributes": [{"key": "verified", "type": "bool", "required": True}]},
    )
    assert flag.status_code == 200, flag.text
    try:
        unchecked = {"label": "person", "keypoints": _points(), "attributes": {"verified": False}}
        refused_flag = client.put(path, params={"task": "pose"}, json={"annotations": [unchecked]})
        assert refused_flag.status_code == 400
        assert "verified" in refused_flag.json()["detail"]
        ok = client.put(
            path,
            params={"task": "pose"},
            json={"annotations": [{**unchecked, "attributes": {"verified": True}}]},
        )
        assert ok.status_code == 200, ok.text
    finally:
        client.put(
            f"/projects/{project}/classes/person/schema",
            params={"task": "pose"},
            json={"attributes": POSE_ATTRS},
        )
    # Restore the first image's annotation with its activity filled.
    restored = client.put(
        path,
        params={"task": "pose"},
        json={
            "annotations": [
                {
                    "label": "person",
                    "keypoints": _points(),
                    "attributes": {"activity": "Walking", "occluded": True},
                }
            ]
        },
    )
    assert restored.status_code == 200, restored.text


def test_polyline_point_and_patch(client, project):
    path = f"/projects/{project}/images/attrpose1.png/annotations"
    saved = client.put(
        path,
        json={
            "annotations": [
                {
                    "label": "route",
                    "task": "lines",
                    "points": [[5, 5], [20, 12], [30, 30]],
                    "attributes": {"lanes": 2},
                },
                {"label": "dot", "task": "dots", "points": [{"x": 40, "y": 18}]},
            ]
        },
    )
    assert saved.status_code == 200, saved.text
    every = {a["type"]: a for a in client.get(path).json()["annotations"]}
    assert every["polyline"]["geometry"] == {"points": [[5.0, 5.0], [20.0, 12.0], [30.0, 30.0]]}
    assert every["polyline"]["bbox"] == [5.0, 5.0, 25.0, 25.0]
    assert every["polyline"]["attributes"] == {"lanes": 2.0}
    assert every["point"]["geometry"] == {"x": 40.0, "y": 18.0}

    patched = client.patch(
        f"/projects/{project}/annotations/{every['polyline']['id']}",
        json={"points": [{"x": 1, "y": 2}, {"x": 9, "y": 8}], "attributes": {"lanes": 3}},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["geometry"]["points"] == [[1.0, 2.0], [9.0, 8.0]]
    assert patched.json()["attributes"] == {"lanes": 3.0}

    pose = client.put(path, params={"task": "pose"}, json={"annotations": []}).json()
    assert pose["saved"] == 0
    pose_path = f"/projects/{project}/images/attrpose1.png/annotations"
    saved_pose = client.put(
        pose_path,
        params={"task": "pose"},
        json={
            "annotations": [
                {"label": "person", "keypoints": _points(), "attributes": {"activity": "Standing"}}
            ]
        },
    ).json()
    assert saved_pose["saved"] == 1
    pose_item = client.get(pose_path, params={"task": "pose"}).json()["annotations"][0]
    moved = client.patch(
        f"/projects/{project}/annotations/{pose_item['id']}",
        json={"keypoints": _points(2.0), "attributes": {"activity": "Standing", "note": "edited"}},
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["keypoints"][0] == [12.0, 22.0, 0.0]
    assert moved.json()["bbox"] == [13.0, 23.0, 15.0, 15.0]
    assert moved.json()["attributes"]["note"] == "edited"
    drawn = client.patch(
        f"/projects/{project}/annotations/{pose_item['id']}",
        json={"bbox": [30, 30, 10, 12]},
    )
    assert drawn.status_code == 200, drawn.text
    assert drawn.json()["bbox"] == [30.0, 30.0, 10.0, 12.0]


def test_attribute_filters_narrow_images(client, project):
    # attrpose0 has occluded True + activity Walking; attrpose1 has occluded absent + Standing.
    base = f"/projects/{project}/images"
    occluded = client.get(base, params={"attr.occluded": "true"}).json()
    assert [item["filename"] for item in occluded] == ["attrpose0.png"]
    standing = client.get(base, params={"attr.activity": "Standing"}).json()
    assert "attrpose1.png" in [item["filename"] for item in standing]
    assert client.get(base, params={"attr.carrying": "newspaper"}).json() == []
    lanes = client.get(base, params={"attr.lanes": "3"}).json()
    assert [item["filename"] for item in lanes] == ["attrpose1.png"]
    counts = client.get(f"{base}/counts", params={"attr.lanes": "3"}).json()
    assert counts["matching"] == 1
    assert client.get(base, params={"attr.nope": "x"}).status_code == 400
    assert client.get(base, params={"attr.occluded": "maybe"}).status_code == 400


# ------------------------------------------------------------------ MCP tools
def test_agent_tools_set_attributes_and_keypoint_predictions(client, project):
    tools = {t["name"] for t in client.get("/agent/tools").json()}
    assert {"set_attributes", "write_predictions", "update_annotation"} <= tools
    answer = client.post(
        "/agent/tools/set_attributes",
        json={
            "arguments": {
                "project": project,
                "task": "dots",
                "class_name": "dot",
                "attributes": [{"key": "surface", "type": "select", "options": ["paved", "gravel"]}],
            }
        },
    ).json()
    assert not answer["isError"], answer
    assert answer["structuredContent"]["attributes"][0]["key"] == "surface"

    path = f"/projects/{project}/images/attrpose0.png/annotations"
    wrote = client.post(
        "/agent/tools/write_predictions",
        json={
            "arguments": {
                "project": project,
                "task": "pose",
                "image": "attrpose0.png",
                "predictions": [
                    {
                        "label": "person",
                        "keypoints": _points(),
                        "attributes": {"activity": "Standing"},
                        "confidence": 0.9,
                        "task": "pose",
                    }
                ],
            }
        },
    ).json()
    assert not wrote["isError"], wrote
    got = client.get(path, params={"task": "pose"}).json()["predictions"]
    assert len(got) == 1 and got[0]["type"] == "keypoints"
    assert len(got[0]["keypoints"]) == 17 and got[0]["attributes"]["activity"] == "Standing"

    updated = client.post(
        "/agent/tools/update_annotation",
        json={
            "arguments": {
                "project": project,
                "annotation_id": got[0]["id"],
                "attributes": {"activity": "Standing", "note": "agent"},
            }
        },
    ).json()
    assert not updated["isError"], updated
    got = client.get(path, params={"task": "pose"}).json()["predictions"]
    assert got[0]["attributes"]["note"] == "agent"


# ------------------------------------------------------- exports and imports
def test_exports_carry_attributes_keypoints_and_skeletons(client, project):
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


def test_pose_preannotation_maps_model_output(monkeypatch):
    from visiofirm.annotypes import get_type
    from visiofirm.services.preannotate import processor_kwargs, to_annotations

    class Request:
        mode = "custom-model"
        model = "yolo26n-pose.pt"

    assert processor_kwargs(Request(), get_type("keypoints")) == {
        "model_type": "yolo",
        "yolo_model_path": "yolo26n-pose.pt",
    }
    results = {
        "labels": ["person"],
        "scores": [0.9],
        "boxes": [[5.0, 6.0, 25.0, 28.0]],
        "keypoints": [np.array([[10.0, 12.0, 2], [11.0, 13.0, 1], [0.0, 0.0, 0]], dtype=np.float32)],
    }
    found = to_annotations(results, get_type("keypoints"))
    assert len(found) == 1
    assert found[0].kind is AnnotationKind.KEYPOINTS
    assert json.loads(found[0].geometry) == {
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


def test_schema_changes_relabels_and_patch_required_are_checked(client, project):
    path = f"/projects/{project}/images/attrpose1.png/annotations"
    schema_path = f"/projects/{project}/classes/person/schema"
    pose = client.get(path, params={"task": "pose"}).json()["annotations"][0]
    pose_id = pose["id"]
    filled = client.patch(
        f"/projects/{project}/annotations/{pose_id}",
        json={"attributes": {"activity": "Standing", "note": "kept"}},
    )
    assert filled.status_code == 200, filled.text
    assert filled.json()["attributes"]["note"] == "kept"

    # Removing an attribute strips it from stored objects, so a client that
    # reads the image again and saves what it read succeeds.
    try:
        cleared = client.put(schema_path, params={"task": "pose"}, json={"attributes": []})
        assert cleared.status_code == 200
        stored = client.get(path, params={"task": "pose"}).json()["annotations"][0]
        assert not stored.get("attributes")
        resave = client.put(
            path,
            params={"task": "pose"},
            json={
                "annotations": [
                    {
                        "label": "person",
                        "keypoints": stored["keypoints"],
                        "attributes": stored.get("attributes"),
                    }
                ]
            },
        )
        assert resave.status_code == 200, resave.text
        pose_id = client.get(path, params={"task": "pose"}).json()["annotations"][0]["id"]
    finally:
        restored = client.put(schema_path, params={"task": "pose"}, json={"attributes": POSE_ATTRS})
        assert restored.status_code == 200
    # Restore the required activity on the reviewed object.
    filled = client.patch(
        f"/projects/{project}/annotations/{pose_id}",
        json={"attributes": {"activity": "Standing", "note": "kept"}},
    )
    assert filled.status_code == 200, filled.text

    # On a reviewed image, a patch may not drop a required attribute.
    dropped = client.patch(
        f"/projects/{project}/annotations/{pose_id}",
        json={"attributes": {"note": "only a note"}},
    )
    assert dropped.status_code == 400
    assert "Required attribute missing" in dropped.json()["detail"]

    # A relabel reconciles stored values with the target class's schema.
    added = client.post(f"/projects/{project}/classes", params={"task": "pose"}, json={"classes": ["rider"]})
    assert added.status_code == 200, added.text
    rider = client.put(
        f"/projects/{project}/classes/rider/schema",
        params={"task": "pose"},
        json={
            "attributes": [
                {"key": "note", "type": "text"},
                {"key": "extra", "type": "select", "options": ["a", "b"], "default": "a"},
            ]
        },
    )
    assert rider.status_code == 200, rider.text
    relabelled = client.patch(f"/projects/{project}/annotations/{pose_id}", json={"label": "rider"})
    assert relabelled.status_code == 200, relabelled.text
    assert relabelled.json()["attributes"] == {"note": "kept", "extra": "a"}
    back = client.patch(
        f"/projects/{project}/annotations/{pose_id}",
        json={"label": "person", "attributes": {"activity": "Standing", "note": "kept"}},
    )
    assert back.status_code == 200, back.text

    # Accepting a prediction that misses a required attribute is refused.
    pred = client.put(
        f"/projects/{project}/images/attrpose1.png/predictions",
        params={"task": "pose"},
        json={
            "predictions": [
                {
                    "label": "person",
                    "task": "pose",
                    "keypoints": _points(),
                    "attributes": {"note": "no activity"},
                    "confidence": 0.9,
                }
            ]
        },
    )
    assert pred.status_code == 200, pred.text
    preds = client.get(path, params={"task": "pose"}).json()["predictions"]
    missing_pred = next(p for p in preds if p["attributes"].get("note") == "no activity")
    refused = client.post(
        f"/projects/{project}/predictions/accept",
        json={"annotation_ids": [missing_pred["id"]], "min_confidence": 0.0},
    )
    assert refused.status_code == 400
    assert "Required attribute missing" in refused.json()["detail"]
