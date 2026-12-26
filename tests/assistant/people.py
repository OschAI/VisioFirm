"""The people who call the assistant's tools in the tests, each over HTTP with a key or a token of their own."""

from __future__ import annotations

import io
from dataclasses import dataclass

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

URL = "http://testserver/api/v1"
Json = dict[str, object]


def png(shade: int = 0) -> bytes:
    out = io.BytesIO()
    Image.fromarray(np.full((60, 60, 3), shade, np.uint8)).save(out, "PNG")
    return out.getvalue()


@dataclass
class Person:
    name: str
    client: TestClient

    def answer(self, tool: str, **arguments: object) -> dict:
        return self.client.post(f"/agent/tools/{tool}", json={"arguments": arguments}).json()

    def call(self, tool: str, **arguments: object) -> dict:
        out = self.answer(tool, **arguments)
        assert not out["isError"], (tool, out["content"])
        return out["structuredContent"]

    def refused(self, tool: str, **arguments: object) -> str:
        out = self.answer(tool, **arguments)
        assert out["isError"], (tool, out["structuredContent"])
        return out["content"][0]["text"]

    def with_token(self, *, projects: list[str] | None = None, scopes: tuple[str, ...] = ()) -> Person:
        """The same person through an access token of theirs, with its limits."""
        from visiofirm.accounts import tokens
        from visiofirm.accounts.user import get_user_by_username

        user_id = get_user_by_username(self.name).id
        raw, _ = tokens.create(user_id, "limited", scopes=list(scopes) or None, projects=projects)
        return self._with(Authorization=f"Bearer {raw}")

    def in_session(self, session_id: str) -> Person:
        """The same person's agent, whose writes are credited to this session."""
        return self._with(**{"X-VisioFirm-Agent-Session": session_id})

    def _with(self, **headers: str) -> Person:
        kept = {"Authorization": self.client.headers["Authorization"], **headers}
        return Person(self.name, TestClient(self.client.app, base_url=URL, headers=kept))


def new_person(app: object, name: str, first_name: str) -> Person:
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username

    create_user(first_name, "Walker", name, f"{name}@walk.test", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(name).id)
    return Person(name, TestClient(app, base_url=URL, headers={"Authorization": f"Bearer {key}"}))


def new_project(
    owner: Person, org: str, name: str, setup_type: str = "Bounding Box", images: int = 2, **more: object
) -> str:
    arguments = {"classes": ["car", "bus"], **more}
    made = owner.call("create_project", name=name, setup_type=setup_type, org=org, **arguments)
    if images:
        files = [("files", (f"i{i}.png", png(i * 20), "image/png")) for i in range(images)]
        assert owner.client.post(f"/projects/{made['name']}/images", files=files).status_code == 201
    return made["name"]


def upload(person: Person, **files: bytes) -> str:
    """The id of an upload that holds these files, by their names with ``_`` for the dot."""
    upload_id = person.client.post("/uploads").json()["upload_id"]
    parts = [("files", (name.replace("_", "."), data)) for name, data in files.items()]
    assert person.client.post(f"/uploads/{upload_id}/batch", files=parts).status_code == 200
    return upload_id
