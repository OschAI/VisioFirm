"""A signed-in client, and a project with predictions, annotations and runs."""

from __future__ import annotations

import io
import time
import uuid
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image


def _png(seed: int = 0, size: tuple[int, int] = (64, 48)) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client():
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    username = f"w9{uuid.uuid4().hex[:6]}"
    create_user("Model", "Loop", username, f"{username}@test.local", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(username).id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


def _unique(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:6]}"


def _project(
    client,
    prefix: str = "W9",
    *,
    setup: str = "Bounding Box",
    classes: tuple[str, ...] = ("car", "person"),
    images: int = 3,
    tasks: list[dict] | None = None,
) -> str:
    body: dict[str, Any] = {"name": _unique(prefix), "setup_type": setup, "classes": list(classes)}
    if tasks is not None:
        body["tasks"] = tasks
        body["classes"] = []
    made = client.post("/projects", json=body)
    assert made.status_code == 201, made.text
    folder = made.json()["name"]
    if images:
        files = [("files", (f"i{i}.png", _png(i), "image/png")) for i in range(images)]
        added = client.post(f"/projects/{folder}/images", files=files)
        assert added.status_code == 201, added.text
    return folder


def _predict(client, project: str, filename: str, predictions: list[dict], **extra: Any) -> None:
    response = client.put(
        f"/projects/{project}/images/{filename}/predictions",
        json={"predictions": predictions, **extra},
    )
    assert response.status_code == 200, response.text


def _annotate(client, project: str, filename: str, annotations: list[dict], **params: Any) -> None:
    response = client.put(
        f"/projects/{project}/images/{filename}/annotations",
        params=params or None,
        json={"annotations": annotations, "mark_reviewed": False},
    )
    assert response.status_code == 200, response.text


def _runs(client, project: str, **params: Any) -> list[dict]:
    response = client.get(f"/projects/{project}/runs", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _tool(client, name: str, /, **arguments: Any) -> dict:
    response = client.post(f"/agent/tools/{name}", json={"arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()


def _wait_jobs(client, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not client.get("/jobs").json():
            return
        time.sleep(0.05)
    raise AssertionError("background job did not finish")


# ------------------------------------------------------------------ evaluation
def _evaluate(client, project: str, run_id: str, **body: Any) -> dict:
    made = client.post(f"/projects/{project}/runs/{run_id}/evaluate", json=body)
    assert made.status_code == 201, made.text
    return made.json()["result"]["tasks"][0]
