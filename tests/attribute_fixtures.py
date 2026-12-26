"""A signed-in client and a project whose classes have attributes and a skeleton."""

from __future__ import annotations

import io
import uuid

import numpy as np
import pytest
from PIL import Image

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
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Attr", "User", "attrusr", "attr@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("attrusr").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


def _new_project(client, name: str, tasks: list[dict]) -> str:
    body = {"name": f"{name}{uuid.uuid4().hex[:6]}", "setup_type": "Multi-task", "tasks": tasks}
    made = client.post("/projects", json=body)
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
