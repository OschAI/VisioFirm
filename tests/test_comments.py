"""Comments on images: threads, mentions, resolving, and who may do what."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import PureWindowsPath

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

pytestmark = pytest.mark.slow


def _png(seed: int) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.random.default_rng(seed).integers(0, 255, (32, 32, 3), dtype=np.uint8)).save(
        buffer, format="PNG"
    )
    return buffer.getvalue()


@pytest.fixture(scope="module")
def api(cache_dir):
    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys = {}
    for name in ("cmtlead", "cmtedit", "cmtview", "cmtout"):
        create_user(name.title(), "Notes", name, f"{name}@notes.local", "pw", "acme")
        keys[name] = {"Authorization": f"Bearer {generate_api_key(get_user_by_username(name).id)}"}
    with TestClient(visiofirm.create_app()) as client:
        client.base_url = client.base_url.join("/api/v1/")
        lead = keys["cmtlead"]
        org = client.post("orgs", json={"name": "Notes Lab"}, headers=lead).json()["slug"]
        client.post(
            "projects",
            json={"name": "Remarks", "setup_type": "Bounding Box", "classes": ["car"], "org": org},
            headers=lead,
        )
        client.post(
            "projects/Remarks/images",
            files=[("files", (f"img{i}.png", _png(i), "image/png")) for i in range(2)],
            headers=lead,
        )
        client.put(f"orgs/{org}/members", json={"username": "cmtedit", "role": "editor"}, headers=lead)
        client.put(f"orgs/{org}/members", json={"username": "cmtview", "role": "viewer"}, headers=lead)
        yield client, keys


def test_a_viewer_comments_and_mentions_a_member(api) -> None:
    client, keys = api
    made = client.post(
        "projects/Remarks/images/img0.png/comments",
        json={"body": "Is this a car? @cmtedit please check, cc @nobody", "x": 10, "y": 12},
        headers=keys["cmtview"],
    )
    assert made.status_code == 201, made.text
    body = made.json()
    assert (body["mentions"], body["x"], body["resolved"], body["mine"]) == (["cmtedit"], 10.0, False, True)
    mine = client.get("projects/Remarks/comments?mentions=me", headers=keys["cmtedit"]).json()
    assert [c["id"] for c in mine] == [body["id"]]
    assert client.get("projects/Remarks/comments?mentions=me", headers=keys["cmtlead"]).json() == []


def test_outsiders_see_nothing(api) -> None:
    client, keys = api
    assert client.get("projects/Remarks/images/img0.png/comments", headers=keys["cmtout"]).status_code == 404


def test_replies_thread_and_resolve_with_their_thread(api) -> None:
    client, keys = api
    thread = client.get("projects/Remarks/images/img0.png/comments", headers=keys["cmtedit"]).json()[0]["id"]
    reply = client.post(
        "projects/Remarks/images/img0.png/comments",
        json={"body": "Yes, a car.", "parent_id": thread},
        headers=keys["cmtedit"],
    ).json()
    assert reply["parent_id"] == thread
    nested = client.post(
        "projects/Remarks/images/img0.png/comments",
        json={"body": "nested", "parent_id": reply["id"]},
        headers=keys["cmtedit"],
    )
    assert nested.status_code == 400
    page = client.get("projects/Remarks/images/page", headers=keys["cmtlead"]).json()["items"]
    assert next(i for i in page if i["filename"] == "img0.png")["open_comments"] == 1

    assert (
        client.patch(
            f"projects/Remarks/comments/{reply['id']}", json={"resolved": True}, headers=keys["cmtedit"]
        ).status_code
        == 400
    )
    resolved = client.patch(
        f"projects/Remarks/comments/{thread}", json={"resolved": True}, headers=keys["cmtedit"]
    )
    assert resolved.json()["resolved"] is True
    listed = client.get("projects/Remarks/images/img0.png/comments", headers=keys["cmtedit"]).json()
    assert all(c["resolved"] for c in listed)
    assert client.get("projects/Remarks/comments?unresolved=true", headers=keys["cmtlead"]).json() == []


def test_only_the_author_edits_and_an_owner_may_delete(api) -> None:
    client, keys = api
    made = client.post(
        "projects/Remarks/images/img1.png/comments", json={"body": "blurry"}, headers=keys["cmtedit"]
    ).json()
    url = f"projects/Remarks/comments/{made['id']}"
    assert client.patch(url, json={"body": "hacked"}, headers=keys["cmtview"]).status_code == 403
    assert client.patch(url, json={"resolved": True}, headers=keys["cmtview"]).status_code == 403
    edited = client.patch(url, json={"body": "very blurry"}, headers=keys["cmtedit"]).json()
    assert (edited["body"], edited["updated_at"] is not None) == ("very blurry", True)
    assert client.delete(url, headers=keys["cmtview"]).status_code == 403
    assert client.delete(url, headers=keys["cmtlead"]).status_code == 204
    assert client.get("projects/Remarks/images/img1.png/comments", headers=keys["cmtlead"]).json() == []


def test_a_comment_names_its_image_on_windows(api, monkeypatch) -> None:
    """There the stored path has backslashes; the comment shows the file's name, not the folders."""
    from visiofirm.services import comments

    row = dict.fromkeys(("category", "parent_id", "x", "y", "updated_at", "resolved_at"))
    row |= {
        "id": 1,
        "kind": "comment",
        "body": "look",
        "author_id": 1,
        "author": "ada",
        "created_at": datetime(2026, 1, 2, tzinfo=UTC),
    }
    monkeypatch.setattr(comments, "Path", PureWindowsPath)
    shown = comments._out({**row, "path": r"C:\Users\ada\cache\projects\Cars\images\im 0.png"}, [], None, 1)
    assert shown.image == "im 0.png"
