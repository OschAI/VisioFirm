"""A read-only token changes nothing, whatever the route."""

from __future__ import annotations

import re

import httpx
import pytest

from tests import test_webhooks
from tests.test_webhooks import _project

pytestmark = pytest.mark.slow
install = test_webhooks.install

# What a route needs before it looks at the token; the others refuse it whatever the body.
BODIES = {
    "POST /orgs": {"name": "Read Only Lab"},
    "PUT /orgs/{slug}/members": {"username": "nobody"},
    "POST /projects": {"name": "ReadOnly", "setup_type": "Bounding Box", "classes": ["car"]},
    "PUT /projects/{name}/visibility": {"visibility": "private"},
    "POST /projects/{name}/transfer": {"org": "nowhere"},
    "POST /webhooks": {"url": "http://127.0.0.1:9/hook", "events": ["annotations.saved"]},
}
# Open to a read-only token although they are not GETs.
OPEN = {
    # They take a body, and work something out of what the token may read: a file to
    # download, or what a model sees, cached as a thumbnail is.
    "POST /projects/{name}/exports",
    "POST /projects/{name}/images/archive",
    "POST /projects/{name}/items/{item_id}/response:validate",
    "POST /projects/{name}/depth",
    "POST /projects/{name}/images/{filename}/depth",
    "POST /projects/{name}/images/{filename}/box3d",
    "POST /projects/{name}/images/{filename}/ocr",
    "POST /projects/{name}/images/{filename}/segment",
    "POST /projects/{name}/images/{filename}/segment/prepare",
    "POST /projects/{name}/scenes/{filename}/click-box",
    "POST /projects/{name}/scenes/{filename}/fit-box",
    "POST /segment/heartbeat",
    "POST /segment/release",
    # A conversation, whose every tool call checks the token's scope itself.
    "POST /agent/sessions",
    "POST /agent/sessions/{session_id}/messages",
    "POST /agent/sessions/{session_id}/approvals",
    "POST /agent/sessions/{session_id}/stop",
    "POST /agent/providers/{provider_id}/test",
    "POST /agent/tools/{tool_name}",
    # An error the caller's own browser met.
    "POST /client-errors",
}


def _reading(install) -> httpx.Headers:
    from visiofirm import tokens
    from visiofirm.models.user import get_user_by_username

    raw, _ = tokens.create(get_user_by_username(install["owner"]).id, "look only", scopes=["read"])
    return httpx.Headers({"Authorization": f"Bearer {raw}"})


def test_no_route_lets_a_read_only_token_write(install):
    import visiofirm

    client, headers = install["client"], _reading(install)
    # Without an image, so that the routes open to the token find nothing to run a model on.
    body = {"name": "WithoutImages", "setup_type": "Bounding Box", "classes": ["car"]}
    folder = client.post("/projects", json=body).json()["name"]
    hooked = client.post("/webhooks", json={**BODIES["POST /webhooks"], "project": folder}).json()
    known = {"name": folder, "filename": "im0.png", "slug": install["owner"], "webhook_id": hooked["id"]}
    answered = {}
    for path, operations in visiofirm.create_app().openapi()["paths"].items():
        route, under_api = path.removeprefix("/api/v1"), path.startswith("/api/v1")
        place = re.sub(r"\{(\w+)(?::\w+)?\}", lambda m: str(known.get(m[1], 0)), route)
        for method in sorted({"post", "put", "patch", "delete"} & set(operations)) if under_api else ():
            named = f"{method.upper()} {route}"
            given = {"json": BODIES.get(named, {})}
            if named == "POST /webhooks":
                given["json"] = {**given["json"], "project": folder}
            if named == "PUT /orgs/{slug}/logo":
                given = {"files": {"file": ("logo.png", b"x", "image/png")}}
            answer = client.request(method, place, headers=headers, **given)
            if answer.status_code not in (401, 403):  # 401: only a browser's session may
                answered[named] = answer.status_code
    assert set(answered) == OPEN, answered


def test_a_read_only_token_cannot_start_fill_or_delete_an_upload(install):
    client, headers = install["client"], _reading(install)
    upload = client.post("/uploads").json()["upload_id"]
    part = {"file": ("a.png", b"x", "image/png")}
    chunk = {"file_id": "a", "chunk_index": "0"}
    whole = {"file_id": "a", "filename": "a.png", "total_chunks": "1"}
    for answer in (
        client.post("/uploads", headers=headers),
        client.put(f"/uploads/{upload}/chunks", data=chunk, files={"chunk": part["file"]}, headers=headers),
        client.post(f"/uploads/{upload}/files", data=whole, headers=headers),
        client.post(f"/uploads/{upload}/batch", files={"files": part["file"]}, headers=headers),
        client.delete(f"/uploads/{upload}", headers=headers),
    ):
        assert answer.status_code == 403 and "read-only" in answer.json()["detail"], answer.text
    found = client.get(f"/uploads/{upload}", headers=headers)
    assert found.status_code == 200 and not found.json()["pending_chunks"]


def test_a_read_only_token_revokes_itself_and_no_other(install):
    client, headers = install["client"], _reading(install)
    listed = client.get("/me/tokens", headers=headers).json()
    own = max(token["id"] for token in listed if token["name"] == "look only")
    _reading(install)
    other = max(token["id"] for token in client.get("/me/tokens").json())
    assert client.delete(f"/me/tokens/{other}", headers=headers).status_code == 403
    assert client.delete(f"/me/tokens/{own}", headers=headers).status_code == 200
    assert client.get("/me/tokens", headers=headers).status_code == 401


def test_no_tool_writes_for_a_read_only_token(install):
    """Called over REST; a conversation's tools go through the same check (test_agent_chat's
    test_a_turn_keeps_the_limits_of_the_token_that_started_it)."""
    from visiofirm.agent import tools

    client, headers = install["client"], _reading(install)
    folder = _project(client)
    before = client.get(f"/projects/{folder}").json()
    writing = [tool.name for tool in tools.catalogue(None) if tool.scope == "write"]
    assert {"write_predictions", "save_annotations", "delete_project", "create_webhook"} <= set(writing)
    for name in writing:
        body = {"arguments": {"project": folder, "image": "im0.png", "confirm": True}}
        answer = client.post(f"/agent/tools/{name}", json=body, headers=headers).json()
        assert answer["isError"] and "read-only" in answer["content"][0]["text"], (name, answer)
    assert client.get(f"/projects/{folder}").json() == before
