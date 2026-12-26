"""A stub OCR engine, and an OCR project with text regions."""

from __future__ import annotations

import io
import uuid
from typing import Any

import numpy as np
import pytest
from fake_models import FakeReader, read_with
from PIL import Image

from visiofirm.inference.ocr.reading import TextBox


def _png(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    image = Image.fromarray(rng.integers(0, 255, (240, 200, 3), dtype=np.uint8))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class FakeOcr(FakeReader):
    """Two deterministic lines: one sure, one unsure, in image pixels of the (cropped) image."""

    def __init__(self, texts: tuple[str, str] = ("FIRST", "SECOND")) -> None:
        self.texts = texts

    def read(self, image: Image.Image, *, languages: Any, granularity: str) -> list[TextBox]:
        width, height = image.size
        top = TextBox(
            self.texts[0],
            0.95,
            (1.0, 2.0, max(1.0, width - 2.0), max(1.0, height / 3)),
            (1.0, 2.0, width - 1, 2.0, width - 1, 2 + height / 3, 1.0, 2 + height / 3),
        )
        bottom = TextBox(
            self.texts[1],
            0.60,
            (1.0, 2.0 + height / 2, max(1.0, width - 2.0), max(1.0, height / 3)),
            (
                1.0,
                2.0 + height / 2,
                width - 1,
                2.0 + height / 2,
                width - 1,
                2.0 + 5 * height / 6,
                1.0,
                2.0 + 5 * height / 6,
            ),
        )
        return [bottom, top]


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Ocr", "User", "ocruser", "ocr@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("ocruser").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


@pytest.fixture
def project(client):
    """A fresh OCR project with two 64x48 images; default language French."""
    name = f"Ocr{uuid.uuid4().hex[:8]}"
    made = client.post(
        "/projects",
        json={
            "name": name,
            "setup_type": "Text Recognition (OCR)",
            "classes": [],
            "ocr_language": "fr",
        },
    )
    assert made.status_code == 201, made.text
    files = [("files", (f"{stem}.png", _png(i), "image/png")) for i, stem in enumerate(("a", "b"))]
    added = client.post(f"/projects/{name}/images", files=files)
    assert added.status_code == 201 and added.json()["added"] == 2, added.text
    return name


@pytest.fixture
def engine(monkeypatch):
    fake = FakeOcr()
    read_with(monkeypatch, fake)
    return fake


SEED = [
    {
        "label": "text",
        "bbox": [10, 80, 120, 24],
        "text": "BLUR",
        "reading_order": 1,
        "text_meta": {
            "language": "en",
            "legibility": "illegible",
            "script": "handwritten",
            "granularity": "word",
        },
    },
    {
        "label": "text",
        "bbox": [10, 10, 120, 24],
        "text": "60606",
        "reading_order": 2,
        "text_meta": {"language": "fr", "granularity": "word"},
    },
    {
        "label": "text",
        "segmentation": [10, 150, 80, 150, 80, 200, 10, 200],
        "text": "Main St",
        "reading_order": 3,
    },
]


def _seed(client, project: str) -> list[dict[str, Any]]:
    saved = client.put(f"/projects/{project}/images/a.png/annotations", json={"annotations": SEED})
    assert saved.status_code == 200, saved.text
    return client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"]


def _export(client, project: str, fmt: str) -> bytes:
    response = client.post(f"/projects/{project}/exports", json={"format": fmt})
    assert response.status_code == 200, response.text
    return response.content
