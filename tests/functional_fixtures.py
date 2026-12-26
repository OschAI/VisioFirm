"""A booted server, a signed-in client and a project made from an upload."""

from __future__ import annotations

import hashlib
import io
import time
import uuid
from pathlib import Path

import numpy as np
import pytest
from live_server import serving
from PIL import Image


def _png(seed: int, size: tuple[int, int] = (96, 128)) -> bytes:
    buffer = io.BytesIO()
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(0, 255, (*size, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def server(cache_dir: Path):
    """A running app plus an API-key client and a cookie client."""
    import httpx

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Test", "User", "testuser", "test@local", "pw", "acme")
    key = generate_api_key(get_user_by_username("testuser").id)

    with serving(visiofirm.create_app(), log_level="error") as url:
        api = httpx.Client(base_url=f"{url}/api/v1", headers={"Authorization": f"Bearer {key}"}, timeout=180)
        pages = httpx.Client(base_url=url, timeout=180, follow_redirects=False)
        token = pages.post("/auth/login", data={"identifier": "testuser", "password": "pw"})
        pages.cookies.set("access_token", token.cookies.get("access_token"))
        yield api, pages


@pytest.fixture(scope="module")
def api(server):
    return server[0]


@pytest.fixture(scope="module")
def pages(server):
    return server[1]


def _upload(api, files: list[tuple[str, bytes]]) -> str:
    """Push files through the resumable endpoints, as the browser does."""
    upload_id = api.post("/uploads").json()["upload_id"]
    for index, (name, data) in enumerate(files):
        half = len(data) // 2 or len(data)
        parts = [data[:half], data[half:]] if data[half:] else [data]
        for chunk_index, part in enumerate(parts):
            assert (
                api.put(
                    f"/uploads/{upload_id}/chunks",
                    files={"chunk": (name, part)},
                    data={"file_id": f"f{index}", "chunk_index": chunk_index},
                ).status_code
                == 200
            )
        assert (
            api.post(
                f"/uploads/{upload_id}/files",
                data={
                    "file_id": f"f{index}",
                    "filename": name,
                    "total_chunks": len(parts),
                    "checksum": hashlib.md5(data).hexdigest(),
                },
            ).status_code
            == 200
        )
    return upload_id


@pytest.fixture(scope="module")
def project(api) -> str:
    upload_id = _upload(api, [(f"img{i}.png", _png(i)) for i in range(4)])
    response = api.post(
        "/projects",
        json={
            "name": f"Fixture{uuid.uuid4().hex[:6]}",
            "description": "d",
            "setup_type": "Bounding Box",
            "classes": ["car", "bus"],
            "upload_id": upload_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["name"]


# ------------------------------------------------------------------- jobs
def _finished(api, job: dict, seconds: int = 300) -> dict:
    for _ in range(seconds):
        state = api.get(f"/jobs/{job['id']}").json()
        if state["state"] in ("completed", "failed"):
            return state
        time.sleep(1)
    return state
