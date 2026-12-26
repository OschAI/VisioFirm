"""An owner, an editor of the same organisation and a third account on the real app."""

from __future__ import annotations

import io
import uuid

import numpy as np
import pytest
from PIL import Image


def _png(seed: int) -> bytes:
    buffer = io.BytesIO()
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(0, 255, (60, 80, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def api():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys = {}
    for name in ("setfirst", "setowner", "seteditor", "setother"):
        create_user("Set", "Tings", name, f"{name}@test.local", "pw", "acme")
        keys[name] = generate_api_key(get_user_by_username(name).id)
    with TestClient(visiofirm.create_app()) as client:
        client.base_url = str(client.base_url) + "/api/v1"

        def as_(user: str) -> dict[str, str]:
            return {"Authorization": f"Bearer {keys[user]}"}

        client.as_ = as_
        org = client.post(
            "/orgs", json={"name": f"Settings Lab {uuid.uuid4().hex[:6]}"}, headers=as_("setowner")
        ).json()["slug"]
        client.put(
            f"/orgs/{org}/members", json={"username": "seteditor", "role": "editor"}, headers=as_("setowner")
        )
        client.org = org
        yield client


def _project(api, name: str, *, org: str | None = None, user: str = "setowner") -> str:
    body = {"name": name, "setup_type": "Bounding Box", "classes": ["car", "van", "bus"], "org": org}
    made = api.post("/projects", json=body, headers=api.as_(user))
    assert made.status_code == 201, made.text
    files = [("files", (f"{name}{i}.png", _png(i), "image/png")) for i in range(2)]
    api.post(f"/projects/{name}/images", files=files, headers=api.as_(user))
    return name


# ------------------------------------------------------------------ agent tools
def _tool(api, who: str, tool: str, **arguments):
    return api.post(f"/agent/tools/{tool}", json={"arguments": arguments}, headers=api.as_(who)).json()
