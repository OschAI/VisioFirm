"""A signed-in client on the real app and a project of six pictures."""

from __future__ import annotations

import io
import uuid

import numpy as np
import pytest
from PIL import Image


def _png(seed: int, size=(200, 300)) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (*size, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Plat", "Form", "platuser", "plat@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("platuser").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


@pytest.fixture(scope="module")
def project(client) -> str:
    response = client.post(
        "/projects",
        json={
            "name": f"AgentPlay{uuid.uuid4().hex[:6]}",
            "setup_type": "Bounding Box",
            "classes": ["car", "van", "person"],
        },
    )
    assert response.status_code == 201, response.text
    name = response.json()["name"]
    files = [("files", (f"p{i}.png", _png(i), "image/png")) for i in range(6)]
    assert client.post(f"/projects/{name}/images", files=files).json()["added"] == 6
    return name


def box(label, x, y, w=40, h=30, confidence=None):
    item = {"label": label, "bbox": [x, y, w, h]}
    if confidence is not None:
        item["confidence"] = confidence
    return item
