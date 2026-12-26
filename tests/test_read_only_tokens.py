"""A read-only token changes nothing: what tests/test_route_rights.py cannot tell of each route by its answer."""

from __future__ import annotations

import httpx
import pytest

from tests import webhooking
from tests.webhooking import new_project

pytestmark = pytest.mark.slow
install = webhooking.install


def _reading(install) -> httpx.Headers:
    from visiofirm.accounts import tokens
    from visiofirm.accounts.user import get_user_by_username

    raw, _ = tokens.create(get_user_by_username(install["owner"]).id, "look only", scopes=["read"])
    return httpx.Headers({"Authorization": f"Bearer {raw}"})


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
    """Called over REST; a conversation's tools go through the same check (tests/assistant/test_turns.py's
    test_a_turn_keeps_the_limits_of_the_token_that_started_it)."""
    from visiofirm.agent import tools

    client, headers = install["client"], _reading(install)
    folder = new_project(client)
    before = client.get(f"/projects/{folder}").json()
    writing = [tool.name for tool in tools.catalogue(None) if tool.scope == "write"]
    assert {"write_predictions", "save_annotations", "delete_project", "create_webhook"} <= set(writing)
    for name in writing:
        body = {"arguments": {"project": folder, "image": "im0.png", "confirm": True}}
        answer = client.post(f"/agent/tools/{name}", json=body, headers=headers).json()
        assert answer["isError"] and "read-only" in answer["content"][0]["text"], (name, answer)
    assert client.get(f"/projects/{folder}").json() == before
