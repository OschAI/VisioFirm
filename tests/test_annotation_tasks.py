"""Tasks: a project of several annotation types, through the API, the SDK's routes and the exports.

A preset is a project of one task, and tests/test_upgrade_from_1_6_1.py holds it
to its 1.6 exports. Here the project mixes tasks: each keeps its own classes and
annotations, the editor's save carries every task at once, and a type from a
plugin stores its geometry without a migration.
"""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
from PIL import Image
from pydantic import BaseModel

from visiofirm.annotypes import NoOptions, get_type
from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.errors import ValidationFailed


def _png(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (48, 64, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Task", "User", "taskuser", "tasks@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("taskuser").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


TASKS = [
    {"key": "objects", "type": "box", "name": "Objects", "classes": ["car", "bus"]},
    {"key": "signs", "type": "polygon", "name": "Signs", "classes": ["stop", "car"]},
    {"key": "weather", "type": "classification", "name": "Weather", "classes": ["sunny", "rain"]},
]


@pytest.fixture(scope="module")
def project(client) -> str:
    made = client.post("/projects", json={"name": "TaskStreets", "setup_type": "Multi-task", "tasks": TASKS})
    assert made.status_code == 201, made.text
    name = made.json()["name"]
    files = [("files", (f"s{i}.png", _png(i), "image/png")) for i in range(2)]
    assert client.post(f"/projects/{name}/images", files=files).json()["added"] == 2
    saved = client.put(
        f"/projects/{name}/images/s0.png/annotations",
        json={
            "annotations": [
                {"label": "car", "bbox": [1, 2, 10, 8]},
                {"label": "car", "task": "signs", "segmentation": [5, 5, 20, 5, 20, 20]},
                {"label": "rain", "task": "weather"},
            ]
        },
    )
    assert saved.status_code == 200, saved.text
    return name


def test_the_types_are_listed_with_what_a_client_needs(client):
    types = {t["key"]: t for t in client.get("/annotation-types").json()}
    assert set(types) >= {"box", "obb", "polygon", "classification", "mask", "box3d"}
    assert types["classification"]["scope"] == "item"
    assert "image" in types["box"]["shares"] and types["mask"]["shares"] == []
    assert set(types["polygon"]["export_formats"]) >= {"COCO", "YOLO", "MASK_SEQUENCE"}
    assert types["box"]["geometry_schema"]["type"] == "object"


def test_a_preset_is_a_project_of_one_task(client):
    made = client.post(
        "/projects", json={"name": "TaskBoxes", "setup_type": "Bounding Box", "classes": ["car"]}
    ).json()
    tasks = client.get(f"/projects/{made['name']}/tasks").json()
    assert [(t["key"], t["type"], t["classes"]) for t in tasks] == [("box", "box", ["car"])]
    assert made["tasks"][0]["key"] == "box"


def test_each_task_keeps_its_classes_and_annotations(client, project):
    tasks = client.get(f"/projects/{project}/tasks").json()
    assert [(t["key"], t["classes"]) for t in tasks] == [(t["key"], t["classes"]) for t in TASKS]
    # Without a task, the first task's classes; with one, that task's.
    assert client.get(f"/projects/{project}/classes").json() == ["car", "bus"]
    assert client.get(f"/projects/{project}/classes", params={"task": "signs"}).json() == ["stop", "car"]

    every = client.get(f"/projects/{project}/images/s0.png/annotations").json()["annotations"]
    by_task = {t["id"]: t["key"] for t in tasks}
    assert sorted((by_task[a["task_id"]], a["type"]) for a in every) == [
        ("objects", "rect"),
        ("signs", "polygon"),
        ("weather", "classification"),
    ]
    signs = client.get(f"/projects/{project}/images/s0.png/annotations", params={"task": "signs"}).json()
    assert [a["type"] for a in signs["annotations"]] == ["polygon"]


def test_writing_one_task_leaves_the_others_alone(client, project):
    path = f"/projects/{project}/images/s0.png/annotations"
    client.put(path, params={"task": "weather"}, json={"annotations": [{"label": "sunny"}]})
    every = client.get(path).json()["annotations"]
    assert sorted(a["label"] for a in every) == ["car", "car", "sunny"]
    # A geometry must be its task type's: a box task takes nothing without a box.
    refused = client.put(path, params={"task": "objects"}, json={"annotations": [{"label": "car"}]})
    assert refused.status_code == 400
    # And an annotation naming another task than the one the request is bound to is refused.
    refused = client.put(
        path, params={"task": "objects"}, json={"annotations": [{"label": "sunny", "task": "weather"}]}
    )
    assert refused.status_code == 400


def test_history_does_not_move_when_tasks_are_reordered(client, project):
    """Blobs name a task only when it is not the project's oldest: reordering re-files nothing."""
    versions = f"/projects/{project}/versions"
    assert client.post(f"{versions}/commits", json={"message": "three tasks"}).status_code == 201
    assert client.get(versions).json()["uncommitted_images"] == 0
    client.patch(f"/projects/{project}/tasks/weather", json={"position": 0})
    try:
        assert client.get(versions).json()["uncommitted_images"] == 0
    finally:
        client.patch(f"/projects/{project}/tasks/weather", json={"position": 2})


def test_an_annotation_of_another_task_is_not_found_through_a_bound_request(client, project):
    every = client.get(f"/projects/{project}/images/s0.png/annotations").json()["annotations"]
    tasks = {t["id"]: t["key"] for t in client.get(f"/projects/{project}/tasks").json()}
    box = next(a for a in every if tasks[a["task_id"]] == "objects")
    arguments = {"project": project, "annotation_id": box["id"], "label": "stop", "task": "signs"}
    moved = client.post("/agent/tools/update_annotation", json={"arguments": arguments}).json()
    assert moved["isError"] and "not found" in moved["content"][0]["text"].lower()


def test_types_that_keep_a_project_of_their_own_are_refused(client, project):
    refused = client.post(
        f"/projects/{project}/tasks", json={"key": "paint", "type": "mask", "classes": ["road"]}
    )
    assert refused.status_code == 400
    assert (
        client.post(f"/projects/{project}/tasks", json={"key": "nope", "type": "keypointz"}).status_code
        == 400
    )
    assert (
        client.post(f"/projects/{project}/tasks", json={"key": "Bad Key", "type": "box"}).status_code == 422
    )


def test_a_task_holding_work_is_archived_not_deleted(client, project):
    made = client.post(
        f"/projects/{project}/tasks", json={"key": "lanes", "type": "obb", "classes": ["lane"]}
    )
    assert made.status_code == 201, made.text
    path = f"/projects/{project}/images/s1.png/annotations"
    client.put(
        path, json={"annotations": [{"label": "lane", "task": "lanes", "bbox": [2, 2, 9, 9], "rotation": 30}]}
    )

    conflict = client.delete(f"/projects/{project}/tasks/lanes")
    assert conflict.status_code == 409
    assert conflict.json()["context"]["annotations"] == 1
    archived = client.delete(f"/projects/{project}/tasks/lanes", params={"archive": True}).json()
    assert archived["archived"] is True
    # Hidden from the editor's reads and from the list, kept for good.
    assert client.get(path).json()["annotations"] == []
    assert "lanes" not in [t["key"] for t in client.get(f"/projects/{project}/tasks").json()]
    restored = client.patch(f"/projects/{project}/tasks/lanes", json={"archived": False}).json()
    assert restored["archived"] is False
    assert [a["rotation"] for a in client.get(path).json()["annotations"]] == [30.0]

    client.put(path, params={"task": "lanes"}, json={"annotations": []})
    assert client.delete(f"/projects/{project}/tasks/lanes").status_code == 204


def test_each_task_exports_on_its_own_or_all_in_one_file(client, project):
    mixed = client.post(f"/projects/{project}/exports", json={"tasks": {"objects": "COCO", "weather": "CSV"}})
    assert mixed.status_code == 200, mixed.text
    with zipfile.ZipFile(io.BytesIO(mixed.content)) as archive:
        names = archive.namelist()
        assert {n.split("/")[0] for n in names} == {"objects", "weather"}
        coco = json.loads(next(archive.read(n) for n in names if n.endswith(".json")))
        assert {c["name"] for c in coco["categories"]} == {"car", "bus"}

    # One format for every task: each must have it.
    refused = client.post(f"/projects/{project}/exports", json={"format": "COCO"})
    assert refused.status_code == 400 and "Weather" in refused.json()["detail"]

    unified = client.post(f"/projects/{project}/exports", json={"format": "VISIOFIRM_JSONL"})
    with zipfile.ZipFile(io.BytesIO(unified.content)) as archive:
        lines = [json.loads(line) for line in archive.read("visiofirm.jsonl").splitlines()]
        manifest = json.loads(archive.read("tasks.json"))
    assert [t["key"] for t in manifest] == ["objects", "signs", "weather"]
    first = next(line for line in lines if line["item"] == "s0.png")
    assert [(o["task"], o["type"]) for o in first["objects"]] == [
        ("objects", "box"),
        ("signs", "polygon"),
        ("weather", "classification"),
    ]
    assert first["objects"][0]["geometry"] == {"bbox": [1.0, 2.0, 10.0, 8.0]}


def test_parquet_needs_its_extra_or_writes_one_row_per_item(client, project):
    answer = client.post(f"/projects/{project}/exports", json={"format": "VISIOFIRM_PARQUET"})
    try:
        import pyarrow.parquet as pq
    except ImportError:
        assert answer.status_code == 400 and "visiofirm[parquet]" in answer.json()["detail"]
        return
    with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
        table = pq.read_table(io.BytesIO(archive.read("visiofirm.parquet")))
    rows = {row["item"]: {found["task"] for found in row["objects"]} for row in table.to_pylist()}
    assert len(rows) == table.num_rows and rows.pop("s0.png") == {"objects", "signs", "weather"}
    assert all(
        name == "s1.png" and not tasks for name, tasks in rows.items()
    )  # saved with nothing by a test above


# ------------------------------------------------------------------ a plugin's type
class PointGeometry(BaseModel):
    x: float
    y: float


class PointType:
    """A minimal third-party type: a point, stored as geometry JSON."""

    key, version, label, icon = "point", 1, "Point", "point"
    media = shares = frozenset({"image"})
    scope = "object"
    kind = AnnotationKind.GEOMETRY
    geometry, config = PointGeometry, NoOptions
    agreement = None
    exporters: dict = {}
    importers = frozenset()
    preannotators = ()
    interpolates = False

    def from_payload(self, item, media):
        if item.geometry is None:
            raise ValidationFailed("A point needs geometry {x, y}")
        point = PointGeometry.model_validate(item.geometry)
        return Annotation(label=item.label, kind=self.kind, geometry=point.model_dump_json())

    def from_import(self, label, *, box, polygon, rotation):
        return None

    def geometry_of(self, annotation):
        return PointGeometry.model_validate(json.loads(annotation.geometry))

    def extent(self, annotation):
        point = self.geometry_of(annotation)
        return BBox(point.x - 0.5, point.y - 0.5, 1, 1)


@pytest.fixture
def point_type(monkeypatch):
    from visiofirm import annotypes

    get_type("box")  # the built-in ones first
    monkeypatch.setitem(annotypes._types, "point", PointType())
    return annotypes._types["point"]


def test_a_plugin_type_stores_its_geometry_without_a_migration(client, project, point_type):
    assert any(t["key"] == "point" and not t["builtin"] for t in client.get("/annotation-types").json())
    made = client.post(
        f"/projects/{project}/tasks", json={"key": "lights", "type": "point", "classes": ["red"]}
    )
    assert made.status_code == 201, made.text
    path = f"/projects/{project}/images/s1.png/annotations"
    saved = client.put(
        path,
        params={"task": "lights"},
        json={"annotations": [{"label": "red", "geometry": {"x": 3, "y": 4}}]},
    )
    assert saved.status_code == 200, saved.text
    found = client.get(path, params={"task": "lights"}).json()["annotations"]
    assert [(a["type"], a["geometry"]) for a in found] == [("geometry", {"x": 3.0, "y": 4.0})]

    unified = client.post(f"/projects/{project}/exports", json={"format": "VISIOFIRM_JSONL"})
    with zipfile.ZipFile(io.BytesIO(unified.content)) as archive:
        lines = [json.loads(line) for line in archive.read("visiofirm.jsonl").splitlines()]
    second = next(line for line in lines if line["item"] == "s1.png")
    assert [(o["type"], o["geometry"], o["bbox"]) for o in second["objects"]] == [
        ("point", {"x": 3.0, "y": 4.0}, [2.5, 3.5, 1.0, 1.0])
    ]
    client.put(path, params={"task": "lights"}, json={"annotations": []})
    assert client.delete(f"/projects/{project}/tasks/lights").status_code == 204
