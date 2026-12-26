"""Four accounts of one organisation on a project, for the keys and history tests."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.test_annotation_sets import _png


# ----------------------------------------------------------------------- the API
@pytest.fixture(scope="module")
def api(cache_dir: Path) -> Iterator[tuple[TestClient, dict[str, dict[str, str]]]]:
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    headers = {}
    for name in ("keylead", "keyann", "keymate", "keyview"):
        create_user(name.title(), "Keys", name, f"{name}@keys.local", "pw", "acme")
        headers[name] = {"Authorization": f"Bearer {generate_api_key(get_user_by_username(name).id)}"}
    with TestClient(visiofirm.create_app()) as client:
        client.base_url = client.base_url.join("/api/v1/")
        lead = headers["keylead"]
        org = client.post("orgs", json={"name": f"Key Lab {uuid.uuid4().hex[:6]}"}, headers=lead).json()[
            "slug"
        ]
        body = {"name": "Keyed", "setup_type": "Bounding Box", "classes": ["car", "dog", "bus"], "org": org}
        assert client.post("projects", json=body, headers=lead).status_code == 201
        files = [("files", (f"img{i}.png", _png(i), "image/png")) for i in range(3)]
        client.post("projects/Keyed/images", files=files, headers=lead)
        for name, role in (("keyann", "editor"), ("keymate", "editor"), ("keyview", "viewer")):
            client.put(f"orgs/{org}/members", json={"username": name, "role": role}, headers=lead)
        yield client, headers
        # Its name is free again for the next module that takes this fixture.
        assert client.delete("projects/Keyed", headers=lead).status_code == 204


def _video(client: TestClient, lead: dict[str, str], name: str) -> str:
    """A video project with a box task (``box``: car, dog), events (goal) and segments (walk)."""
    body = {"name": name, "setup_type": "Video Detection", "classes": ["car", "dog"]}
    made = client.post("projects", json=body, headers=lead)
    assert made.status_code == 201, made.text
    path = f"projects/{name}"
    for key, kind, label_ in (("events", "event", "goal"), ("phases", "segment", "walk")):
        task = {"key": key, "type": kind, "name": key.title(), "classes": [label_]}
        assert client.post(f"{path}/tasks", json=task, headers=lead).status_code == 201, key
    return path
