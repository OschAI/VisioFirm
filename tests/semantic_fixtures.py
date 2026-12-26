"""A label map, its picture, and a semantic project on the real app."""

from __future__ import annotations

import io
import uuid

import numpy as np
import pytest
from PIL import Image

from visiofirm.services import semantic

WIDTH, HEIGHT = 40, 30


CLASSES = ["sky", "road", "car"]


def _label_map() -> np.ndarray:
    """Index 1 (sky) on the top ten rows, 2 (road) on the bottom ten, nothing between."""
    label_map = np.zeros((HEIGHT, WIDTH), dtype=np.uint8)
    label_map[:10] = 1
    label_map[20:] = 2
    return label_map


def _png(array: np.ndarray, mode: str) -> bytes:
    picture = Image.fromarray(array, mode=mode)
    if mode == "P":
        picture.putpalette(semantic.palette())
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    return buffer.getvalue()


def _picture() -> bytes:
    rng = np.random.default_rng(0)
    return _png(rng.integers(0, 255, (HEIGHT, WIDTH, 3), dtype=np.uint8), "RGB")


# ------------------------------------------------------------------ the API
@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Sem", "Antic", "semuser", "sem@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("semuser").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


@pytest.fixture(scope="module")
def project(client) -> str:
    name = f"Streets{uuid.uuid4().hex[:6]}"
    made = client.post(
        "/projects", json={"name": name, "setup_type": "Semantic Segmentation", "classes": CLASSES}
    )
    assert made.status_code == 201, made.text
    pictures = [("files", (name, _picture(), "image/png")) for name in ("a.png", "b.png")]
    assert client.post(f"/projects/{name}/images", files=pictures).status_code == 201
    return name


def _put_mask(client, project: str, image: str, data: bytes, **params):
    return client.put(
        f"/projects/{project}/images/{image}/mask",
        files={"file": ("m.png", data, "image/png")},
        params=params,
    )
