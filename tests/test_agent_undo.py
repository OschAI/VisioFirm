"""Dataset versions, agent sessions' provenance and their undo."""

from __future__ import annotations

import io
import zipfile

import platform_fixtures
import pytest
from platform_fixtures import _png, box

client = platform_fixtures.client
project = platform_fixtures.project


@pytest.fixture
def labelled(client, project) -> str:
    """The project with one box on each of three pictures."""
    for index in range(3):
        url = f"/projects/{project}/images/p{index}.png/annotations"
        assert client.put(url, json={"annotations": [box("car", 5, 5)]}).status_code == 200
    return project


def test_versions_commit_tag_diff_export(client, labelled):
    project = labelled
    status = client.get(f"/projects/{project}/versions").json()
    assert status["head"] is None and status["uncommitted_images"] >= 3
    first = client.post(f"/projects/{project}/versions/commits", json={"message": "first labels"})
    assert first.status_code == 201, first.text
    assert client.post(f"/projects/{project}/versions/commits", json={"message": "again"}).status_code == 400
    tag = client.post(f"/projects/{project}/versions/tags", json={"name": "v1"})
    assert tag.status_code == 201 and tag.json()["commit"] == first.json()["sha"]
    assert client.post(f"/projects/{project}/versions/tags", json={"name": "v1"}).status_code == 409
    assert (
        client.post(
            f"/projects/{project}/versions/tags", json={"name": "locked", "protected": True}
        ).status_code
        == 403
    )
    client.put(f"/projects/{project}/images/p4.png/annotations", json={"annotations": [box("person", 1, 1)]})
    client.put(f"/projects/{project}/images/p0.png/annotations", json={"annotations": []})
    changes = client.get(f"/projects/{project}/versions/diff", params={"from": "v1"}).json()
    assert changes["summary"]["images_changed"] == 2 and changes["summary"]["added"] == 1
    second = client.post(f"/projects/{project}/versions/commits", json={"message": "more"}).json()
    log = client.get(f"/projects/{project}/versions/commits").json()
    assert [c["sha"] for c in log] == [second["sha"], first.json()["sha"]] and log[0][
        "parent"
    ] == first.json()["sha"]
    old = client.get(f"/projects/{project}/images/p0.png/annotations", params={"ref": "v1"}).json()
    assert len(old["annotations"]) == 1
    archive = client.post(f"/projects/{project}/exports", json={"format": "COCO", "ref": "v1"})
    assert archive.status_code == 200, archive.text
    names = zipfile.ZipFile(io.BytesIO(archive.content)).namelist()
    assert any("p0" in n for n in names) and not any("p4" in n for n in names)
    assert (
        client.post(
            f"/projects/{project}/versions/commits", json={"message": "x", "branch": "feature"}
        ).status_code
        == 403
    )


def test_agent_session_provenance_and_undo(client, project):
    session = client.post(
        "/agent/sessions", json={"project": project, "channel": "mcp", "title": "test"}
    ).json()
    headers = {"X-VisioFirm-Agent-Session": session["id"]}
    before = client.get(f"/projects/{project}/images/p3.png/annotations").json()
    client.post(
        "/agent/tools/write_predictions",
        headers=headers,
        json={
            "arguments": {
                "project": project,
                "image": "p3.png",
                "predictions": [box("car", 30, 30, confidence=0.7)],
            }
        },
    )
    client.post(
        "/agent/tools/flag_for_review",
        headers=headers,
        json={"arguments": {"project": project, "image": "p3.png", "reason": "unsure"}},
    )
    after = client.get(f"/projects/{project}/images/p3.png/annotations").json()
    assert after["predictions"][0]["origin"] == f"agent:{session['id']}"
    assert {
        i["filename"] for i in client.get(f"/projects/{project}/images", params={"origin": "agent:*"}).json()
    } == {"p3.png"}
    dry = client.post(
        f"/projects/{project}/agent-sessions/{session['id']}/undo", json={"dry_run": True}
    ).json()
    assert dry["restored"] and dry["dry_run"]
    undone = client.post(f"/projects/{project}/agent-sessions/{session['id']}/undo", json={}).json()
    assert undone["restored"] and not undone["skipped_human_edited"]
    assert (
        client.get(f"/projects/{project}/images/p3.png/annotations").json()["predictions"]
        == before["predictions"]
    )


def test_undo_skips_images_a_person_changed_later(client, project):
    session = client.post("/agent/sessions", json={"project": project, "channel": "mcp"}).json()
    headers = {"X-VisioFirm-Agent-Session": session["id"]}
    client.post(
        "/agent/tools/write_predictions",
        headers=headers,
        json={
            "arguments": {
                "project": project,
                "image": "p4.png",
                "predictions": [box("car", 30, 30, confidence=0.7)],
            }
        },
    )
    client.put(f"/projects/{project}/images/p4.png/annotations", json={"annotations": [box("person", 9, 9)]})
    result = client.post(f"/projects/{project}/agent-sessions/{session['id']}/undo", json={}).json()
    assert result["skipped_human_edited"] and not result["restored"]


def test_undo_passes_over_images_deleted_since(client):
    name = client.post(
        "/projects", json={"name": "UndoGone", "setup_type": "Bounding Box", "classes": ["car"]}
    ).json()["name"]
    files = [("files", (f"u{i}.png", _png(i), "image/png")) for i in range(2)]
    client.post(f"/projects/{name}/images", files=files)
    session = client.post("/agent/sessions", json={"project": name, "channel": "mcp"}).json()
    headers = {"X-VisioFirm-Agent-Session": session["id"]}
    for image in ("u0.png", "u1.png"):
        client.post(
            "/agent/tools/write_predictions",
            headers=headers,
            json={
                "arguments": {
                    "project": name,
                    "image": image,
                    "predictions": [box("car", 9, 9, confidence=0.5)],
                }
            },
        )
    client.request("DELETE", f"/projects/{name}/images", json={"images": ["u1.png"]})
    undo = f"/projects/{name}/agent-sessions/{session['id']}/undo"
    dry = client.post(undo, json={"dry_run": True, "force": True})
    assert dry.status_code == 200 and len(dry.json()["restored"]) == 1
    done = client.post(undo, json={"force": True})
    assert done.status_code == 200 and len(done.json()["restored"]) == 1
    assert client.get(f"/projects/{name}/images/u0.png/annotations").json()["predictions"] == []
