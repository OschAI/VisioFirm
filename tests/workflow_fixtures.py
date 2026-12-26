"""An organisation of four people, a project of theirs, and the moves of an image through its stages."""

from __future__ import annotations

import io
import uuid

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

BOX = {"label": "car", "x": 4, "y": 4, "width": 20, "height": 20}


PEOPLE = ("wflead", "wfann", "wfmate", "wfview")


def _png(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (40, 48, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def api(cache_dir):
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys = {}
    for name in PEOPLE:
        create_user(name.title(), "Team", name, f"{name}@wf.local", "pw", "acme")
        keys[name] = {"Authorization": f"Bearer {generate_api_key(get_user_by_username(name).id)}"}
    with TestClient(visiofirm.create_app()) as client:
        client.base_url = client.base_url.join("/api/v1/")
        org = client.post(
            "orgs", json={"name": f"Workflow Lab {uuid.uuid4().hex[:6]}"}, headers=keys["wflead"]
        ).json()["slug"]
        for name, role in (("wfann", "editor"), ("wfmate", "editor"), ("wfview", "viewer")):
            client.put(f"orgs/{org}/members", json={"username": name, "role": role}, headers=keys["wflead"])
        yield client, keys, org


@pytest.fixture
def project(api, request):
    """A fresh project of four images for each test, with its workflow settings."""
    client, keys, org = api
    name = f"Flow{request.node.name.split('test_')[-1][:40]}"
    made = client.post(
        "projects",
        json={"name": name, "setup_type": "Bounding Box", "classes": ["car", "dog"], "org": org},
        headers=keys["wflead"],
    )
    assert made.status_code == 201, made.text
    name = made.json()["name"]
    client.post(
        f"projects/{name}/images",
        files=[("files", (f"i{i}.png", _png(i), "image/png")) for i in range(4)],
        headers=keys["wflead"],
    )

    def configure(**workflow: object) -> None:
        changed = client.patch(
            f"projects/{name}/settings", json={"workflow": workflow}, headers=keys["wflead"]
        )
        assert changed.status_code == 200, changed.text

    return name, configure


def _ok(response, code: int = 200) -> dict:
    assert response.status_code == code, response.text
    return response.json() if code != 204 else {}


def _next(client, name, headers, kind="annotate") -> str | None:
    found = _ok(client.post(f"projects/{name}/queue/next", params={"kind": kind}, headers=headers))
    return found["image"]["image"] if found["image"] else None


def _images(client, name, headers, **params) -> dict[str, dict]:
    listed = _ok(client.get(f"projects/{name}/images", params=params, headers=headers))
    return {image["filename"]: image for image in listed}


def _save(client, name, filename, headers, *, draft=False):
    body = {"annotations": [BOX], "draft": draft}
    return _ok(client.put(f"projects/{name}/images/{filename}/annotations", json=body, headers=headers))


def _assign(client, name, headers, images, to, **extra):
    return client.post(
        f"projects/{name}/assignments", json={"images": images, "to": to, **extra}, headers=headers
    )
