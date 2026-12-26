"""A signed-in client on the real app, and the calls the field and schema tests make through it."""

from __future__ import annotations

import io
import time
import uuid
from pathlib import Path

import numpy as np
import pytest
from PIL import Image


def _png(seed: int = 0, size: tuple[int, int] = (48, 64)) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (*size[::-1], 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


def _video_bytes(folder: Path, frames: int = 150, fps: float = 25.0) -> bytes:
    import cv2

    path = folder / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (64, 48))
    for index in range(frames):
        writer.write(np.full((48, 64, 3), index % 255, dtype=np.uint8))
    writer.release()
    return path.read_bytes()


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    username = f"w14b{uuid.uuid4().hex[:6]}"
    create_user("Schema", "Fields", username, f"{username}@test.local", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(username).id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


def _unique(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:6]}"


def _upload(client, files: dict[str, bytes]) -> str:
    upload_id = client.post("/uploads").json()["upload_id"]
    multipart = []
    for name, data in files.items():
        mime = (
            "video/mp4"
            if name.endswith(".mp4")
            else "application/json"
            if name.endswith(".json")
            else "text/csv"
            if name.endswith(".csv")
            else "image/png"
        )
        multipart.append(("files", (name, data, mime)))
    response = client.post(f"/uploads/{upload_id}/batch", files=multipart)
    assert response.status_code == 200, response.text
    assert response.json()["rejected"] == []
    return upload_id


def _import(client, project: str, files: dict[str, bytes]) -> dict:
    upload_id = _upload(client, files)
    response = client.post(f"/projects/{project}/imports", json={"upload_id": upload_id, "target_fps": 25.0})
    assert response.status_code == 200, response.text
    return response.json()


def _image_project(client, prefix: str = "Img") -> str:
    name = _unique(prefix)
    made = client.post(
        "/projects", json={"name": name, "setup_type": "Bounding Box", "classes": ["car", "person"]}
    )
    assert made.status_code == 201, made.text
    return name


def _schema(client, project: str) -> dict:
    response = client.get(f"/projects/{project}/schema")
    assert response.status_code == 200, response.text
    return response.json()


def _put_schema(client, project: str, doc: dict, **options):
    return client.put(f"/projects/{project}/schema", json={"document": doc, **options})


def _wait_jobs(client, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        jobs = client.get("/jobs").json()
        if not jobs:
            return
        time.sleep(0.05)
    raise AssertionError("background job did not finish")


def _tool(client, tool_name: str, **arguments):
    response = client.post(f"/agent/tools/{tool_name}", json={"arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()
