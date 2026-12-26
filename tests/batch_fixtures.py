"""A project, the events it says and its state, for the tests of the batch write."""

from __future__ import annotations

import io
import uuid
from collections.abc import Iterator

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from visiofirm import events
from visiofirm.config import get_settings
from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import annotation_save, image
from visiofirm.services.versions import contents

CAR = {"label": "car", "bbox": [1, 1, 5, 5]}


BUS = {"label": "bus", "bbox": [2, 2, 6, 6], "confidence": 0.5}


def _png(seed: int) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.full((40, 50, 3), seed * 40, np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    name = f"batch{uuid.uuid4().hex[:6]}"
    create_user("Batch", "Writer", name, f"{name}@test.local", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(name).id)
    with TestClient(visiofirm.create_app(), raise_server_exceptions=False) as found:
        found.headers["Authorization"] = f"Bearer {key}"
        found.base_url = f"{found.base_url}/api/v1"
        yield found


@pytest.fixture
def project(client: TestClient) -> str:
    """Three images; i0 has a saved car, and a bus must say its line number."""
    body = {"name": f"Batch{uuid.uuid4().hex[:6]}", "setup_type": "Bounding Box", "classes": ["car", "bus"]}
    name = client.post("/projects", json=body).json()["name"]
    files = [("files", (f"i{i}.png", _png(i), "image/png")) for i in range(3)]
    assert client.post(f"/projects/{name}/images", files=files).status_code == 201
    line = {"key": "line", "type": "text", "required": True}
    schema = client.put(f"/projects/{name}/classes/bus/schema", json={"attributes": [line]})
    assert schema.status_code == 200, schema.text
    saved = client.put(
        f"/projects/{name}/images/i0.png/annotations",
        json={"annotations": [CAR, CAR | {"bbox": [9, 9, 4, 4]}]},
    )
    assert saved.status_code == 200, saved.text
    return name


def _repo(project: str) -> ProjectRepository:
    return ProjectRepository.open(get_settings().projects_dir / project)


@pytest.fixture
def heard() -> Iterator[list[str]]:
    actions: list[str] = []

    def listen(event: events.Event) -> None:
        actions.append(event.action)

    events.subscribe("*", listen)
    yield actions
    events.unsubscribe(listen)


def _state(client: TestClient, project: str) -> list[object]:
    """Everything a batch may change: rows with their ids, review state, stages and runs."""
    pages = [client.get(f"/projects/{project}/images/i{i}.png/annotations").json() for i in range(3)]
    images = client.get(f"/projects/{project}/images/page").json()["items"]
    return [pages, images, client.get(f"/projects/{project}/runs").json()]


def _saves(repo: ProjectRepository) -> dict[str, list[tuple[str, int]]]:
    """Each image's save log, oldest first: what was done, and how many objects it left."""
    log = select(image.c.path, annotation_save.c.action, annotation_save.c.objects)
    log = log.join(image, image.c.id == annotation_save.c.image_id).order_by(annotation_save.c.id)
    found: dict[str, list[tuple[str, int]]] = {}
    with connection() as conn:
        for path, action, objects in conn.execute(log.where(image.c.project_id == repo.project_id)):
            found.setdefault(contents.image_key(path), []).append((action, objects))
    return found
