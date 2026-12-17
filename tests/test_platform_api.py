"""The agent-facing API: ETags, predictions, single edits, scoped accept,
class edits, image queries, rendering, flags, the guide, long-polled jobs,
dataset versions, the tool catalogue, agent undo and dry runs.

In-process (TestClient), so it runs in the fast suite; nothing here loads a
model. Detection and segmentation are exercised in the e2e run.
"""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
from PIL import Image


def _png(seed: int, size=(200, 300)) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (*size, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Plat", "Form", "platuser", "plat@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("platuser").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


@pytest.fixture(scope="module")
def project(client) -> str:
    response = client.post(
        "/projects",
        json={"name": "AgentPlay", "setup_type": "Bounding Box", "classes": ["car", "van", "person"]},
    )
    assert response.status_code == 201, response.text
    name = response.json()["name"]
    files = [("files", (f"p{i}.png", _png(i), "image/png")) for i in range(6)]
    assert client.post(f"/projects/{name}/images", files=files).json()["added"] == 6
    return name


def box(label, x, y, w=40, h=30, confidence=None):
    item = {"label": label, "bbox": [x, y, w, h]}
    if confidence is not None:
        item["confidence"] = confidence
    return item


def test_etag_and_if_match(client, project):
    page = client.get(f"/projects/{project}/images/p0.png/annotations")
    tag = page.headers["etag"]
    assert page.json()["etag"] == tag
    saved = client.put(
        f"/projects/{project}/images/p0.png/annotations",
        json={"annotations": [box("car", 10, 10)]},
        headers={"If-Match": tag},
    )
    assert saved.status_code == 200 and saved.json()["etag"] != tag
    stale = client.put(
        f"/projects/{project}/images/p0.png/annotations",
        json={"annotations": [box("van", 10, 10)]},
        headers={"If-Match": tag},
    )
    assert stale.status_code == 412 and stale.json()["error"] == "stale"
    rows = client.get(f"/projects/{project}/images/p0.png/annotations").json()["annotations"]
    assert [r["label"] for r in rows] == ["car"] and rows[0]["origin"] == "human"


def test_predictions_never_touch_human_work(client, project):
    put = client.put(
        f"/projects/{project}/images/p0.png/predictions",
        json={
            "predictions": [box("person", 100, 50, confidence=0.4), box("van", 150, 80)],
            "origin": "model:test",
        },
    )
    assert put.status_code == 200 and put.json()["saved"] == 2
    page = client.get(f"/projects/{project}/images/p0.png/annotations").json()
    assert [a["label"] for a in page["annotations"]] == ["car"]
    assert sorted((p["label"], p["confidence"], p["origin"]) for p in page["predictions"]) == [
        ("person", 0.4, "model:test"),
        ("van", 1.0, "model:test"),
    ]


def test_patch_and_delete_one_annotation(client, project):
    page = client.get(f"/projects/{project}/images/p0.png/annotations").json()
    car = page["annotations"][0]
    patched = client.patch(
        f"/projects/{project}/annotations/{car['id']}", json={"label": "van", "bbox": [12, 12, 50, 30]}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["id"] == car["id"] and patched.json()["label"] == "van"
    assert patched.json()["bbox"] == [12, 12, 50, 30]
    assert (
        client.patch(f"/projects/{project}/annotations/{car['id']}", json={"colour": "red"}).status_code
        == 422
    )
    stale = client.patch(
        f"/projects/{project}/annotations/{car['id']}",
        json={"label": "car"},
        headers={"If-Match": page["etag"]},
    )
    assert stale.status_code == 412
    person = next(p for p in page["predictions"] if p["label"] == "person")
    assert client.delete(f"/projects/{project}/annotations/{person['id']}").json()["label"] == "person"
    assert client.delete(f"/projects/{project}/annotations/{person['id']}").status_code == 404


def test_scoped_accept_and_discard_with_dry_runs(client, project):
    for name in ("p1.png", "p2.png"):
        client.put(
            f"/projects/{project}/images/{name}/predictions",
            json={"predictions": [box("car", 5, 5, confidence=0.9), box("person", 60, 60, confidence=0.2)]},
        )
    dry = client.post(
        f"/projects/{project}/predictions/accept",
        json={"images": ["p1.png"], "min_confidence": 0.5, "dry_run": True},
    ).json()
    assert dry == {"accepted": 0, "dry_run": True, "would_accept": 1}
    done = client.post(
        f"/projects/{project}/predictions/accept", json={"images": ["p1.png"], "min_confidence": 0.5}
    )
    assert done.json()["accepted"] == 1
    p2 = client.get(f"/projects/{project}/images/p2.png/annotations").json()
    assert len(p2["predictions"]) == 2 and not p2["annotations"]
    low = client.delete(
        f"/projects/{project}/predictions", params={"max_confidence": 0.3, "dry_run": True}
    ).json()
    assert low["dry_run"] and low["would_delete"] == 2  # p1 and p2 each have a 0.2 person
    assert (
        client.delete(
            f"/projects/{project}/predictions", params={"image": "p2.png", "max_confidence": 0.3}
        ).json()["deleted"]
        == 1
    )
    one = client.get(f"/projects/{project}/images/p2.png/annotations").json()["predictions"][0]
    accepted = client.post(f"/projects/{project}/predictions/accept", json={"annotation_ids": [one["id"]]})
    assert accepted.json()["accepted"] == 1


def test_image_queries_and_sampling(client, project):
    q = lambda **p: {i["filename"] for i in client.get(f"/projects/{project}/images", params=p).json()}  # noqa: E731
    assert q(annotated="true") == {"p0.png", "p1.png", "p2.png"}
    assert q(has_class="person") == {"p1.png"}
    assert q(max_confidence=0.3) == {"p1.png"}
    assert q(min_boxes=2) == {"p0.png", "p1.png"}
    assert q(annotated="false", predicted="false") == {"p3.png", "p4.png", "p5.png"}
    assert q(origin="model:*") == {"p0.png", "p1.png", "p2.png"}
    sample = client.get(f"/projects/{project}/images", params={"random": 3, "seed": 7}).json()
    again = client.get(f"/projects/{project}/images", params={"random": 3, "seed": 7}).json()
    assert len(sample) == 3 and sample == again


def test_render_draws_numbered_boxes(client, project):
    response = client.get(f"/projects/{project}/images/p0.png/render", params={"max_side": 150})
    assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"
    picture = Image.open(io.BytesIO(response.content))
    assert max(picture.size) == 150
    assert float(response.headers["x-render-scale"]) == pytest.approx(0.5)
    plain = client.get(
        f"/projects/{project}/images/p0.png/render", params={"max_side": 150, "overlay": "none"}
    )
    assert plain.content != response.content
    cropped = client.get(f"/projects/{project}/images/p0.png/render", params={"crop": "0,0,100,80"})
    assert Image.open(io.BytesIO(cropped.content)).size == (100, 80)


def test_flags(client, project):
    raised = client.post(
        f"/projects/{project}/images/p3.png/flags", json={"reason": "Is that a van or a truck?"}
    )
    assert raised.status_code == 201 and raised.json()["image"] == "p3.png"
    flagged = client.get(f"/projects/{project}/images", params={"flagged": "true"}).json()
    assert [i["filename"] for i in flagged] == ["p3.png"]
    assert len(client.get(f"/projects/{project}/flags").json()) == 1
    resolved = client.post(
        f"/projects/{project}/flags/{raised.json()['id']}/resolve", json={"resolution": "truck"}
    )
    assert resolved.json()["resolution"] == "truck"
    assert client.get(f"/projects/{project}/flags").json() == []


def test_guide(client, project):
    assert client.get(f"/projects/{project}/guide").json()["guide"] == ""
    client.put(f"/projects/{project}/guide", json={"guide": "A van has no windows at the back."})
    assert "van" in client.get(f"/projects/{project}/guide").json()["guide"]


def test_class_rename_merge_delete(client, project):
    dry = client.post(
        f"/projects/{project}/classes/van/rename", json={"new_name": "minivan", "dry_run": True}
    ).json()
    assert dry["dry_run"] and dry["changed"] >= 1 and "van" in dry["classes"]
    renamed = client.post(f"/projects/{project}/classes/van/rename", json={"new_name": "minivan"}).json()
    assert "minivan" in renamed["classes"] and "van" not in renamed["classes"]
    merged = client.post(
        f"/projects/{project}/classes/merge", json={"sources": ["minivan"], "target": "car"}
    ).json()
    assert merged["changed"] >= 1 and "minivan" not in merged["classes"]
    client.post(f"/projects/{project}/classes", json={"classes": ["bike"]})
    refused = client.delete(f"/projects/{project}/classes/car")
    assert refused.status_code == 400
    assert client.delete(f"/projects/{project}/classes/bike").json()["classes"] == ["car", "person"]


def test_long_polled_job(client):
    import time

    from visiofirm.actor import Actor, acting_as
    from visiofirm.models.user import get_user_by_username

    with acting_as(Actor(user_id=get_user_by_username("platuser").id)):
        job = client.app.state.jobs.submit(
            "test", "test:sleep", lambda handle: time.sleep(0.6) or {"slept": 1}
        )
    started = time.monotonic()
    done = client.get(f"/jobs/{job.id}", params={"wait": 10}).json()
    assert done["state"] == "completed" and done["result"] == {"slept": 1}
    assert time.monotonic() - started < 5


def test_only_the_submitter_sees_a_job(client):
    import threading

    from visiofirm.actor import Actor, acting_as
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username

    release = threading.Event()
    with acting_as(Actor(user_id=get_user_by_username("platuser").id)):
        job = client.app.state.jobs.submit("test", "test:mine", lambda handle: release.wait(10))
    try:
        create_user("Some", "One", "platother", "platother@test.local", "pw", "acme")
        other = {"Authorization": f"Bearer {generate_api_key(get_user_by_username('platother').id)}"}
        assert client.get(f"/jobs/{job.id}", headers=other).status_code == 404
        assert client.delete(f"/jobs/{job.id}", headers=other).status_code == 404
        assert job.id not in [j["id"] for j in client.get("/jobs", headers=other).json()]
        assert job.id in [j["id"] for j in client.get("/jobs").json()]
        assert client.get(f"/jobs/{job.id}").json()["state"] in ("pending", "running")
    finally:
        release.set()


def test_versions_commit_tag_diff_export(client, project):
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


def test_tool_catalogue_and_calls(client, project):
    listed = {t["name"]: t for t in client.get("/agent/tools").json()}
    assert {"view_image", "detect", "write_predictions", "flag_for_review", "accept_predictions"} <= set(
        listed
    )
    assert (
        listed["accept_predictions"]["destructive"]
        and "confirm" in listed["accept_predictions"]["input_schema"]["properties"]
    )
    view = client.post(
        "/agent/tools/view_image", json={"arguments": {"project": project, "image": "p1.png"}}
    ).json()
    assert (
        not view["isError"]
        and view["content"][1]["type"] == "image"
        and view["content"][1]["mimeType"] == "image/jpeg"
    )
    bad = client.post(
        "/agent/tools/view_image", json={"arguments": {"project": project, "image": "nope.png"}}
    ).json()
    assert bad["isError"] and "not found" in bad["content"][0]["text"].lower()
    client.put(
        f"/projects/{project}/images/p5.png/predictions",
        json={"predictions": [box("car", 3, 3, confidence=0.8)]},
    )
    dry = client.post(
        "/agent/tools/discard_predictions", json={"arguments": {"project": project, "images": ["p5.png"]}}
    ).json()
    assert dry["structuredContent"]["dry_run"] is True
    assert client.get(f"/projects/{project}/images/p5.png/annotations").json()["predictions"]
    done = client.post(
        "/agent/tools/discard_predictions",
        json={"arguments": {"project": project, "images": ["p5.png"], "confirm": True}},
    ).json()
    assert done["structuredContent"] == {"deleted": 1}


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


def test_dry_run_destructive_endpoints(client, project):
    images = client.request(
        "DELETE", f"/projects/{project}/images", json={"images": ["p5.png"], "dry_run": True}
    ).json()
    assert images == {"deleted": 0, "dry_run": True, "would_delete": 1}
    rows = client.request("DELETE", f"/projects/{project}/annotations", params={"dry_run": True}).json()
    assert rows["dry_run"] and rows["would_delete"] >= 1
    assert len(client.get(f"/projects/{project}/images").json()) == 6


def test_the_core_has_no_licence_routes():
    from fastapi.routing import APIRoute

    from visiofirm.api.v1 import router

    assert not [r.path for r in router.routes if isinstance(r, APIRoute) and r.path.startswith("/license")]


def test_schema_matches_migrations():
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from visiofirm.db.engine import get_engine
    from visiofirm.db.tables import metadata

    with get_engine().connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []


WEBHOOK_TOOLS = {"list_webhooks", "list_webhook_deliveries"}

MODEL_TOOLS = {"detect", "run_preannotation", "segment", "build_similarity_index", "find_similar", "wait_job"}
# Every project type and the model stubs: tests/test_full_coverage.py runs each of them.
COVERAGE_TOOLS = {
    "class_balance",
    "create_project",
    "import_upload",
    "delete_images",
    "classify_images",
    "estimate_depth",
    "lift_box3d",
    "view_frame",
    "detect_frame",
    "segment_frame",
    "set_class_style",
    "export_dataset",
    "list_jobs",
    "cancel_job",
    "delete_tag",
    "resolve_flag",
}
# Need a 3D Scene project; tests/test_scenes.py runs each of them.
SCENE_TOOLS = {"view_scene", "scene_box", "fit_scene_box"}
# Need several people; tests/test_workflow.py runs each of them.
WORKFLOW_TOOLS = {"assign_images", "next_task", "claim_image", "skip_image", "review_image"}
# Need a video project; tests/test_video_interfaces.py runs each of them.
# W14b schema/fields/columns/templates tools; tests/test_schema_fields.py runs each of them.
# Listed only when the caller is an install administrator (tests/test_administration.py).
ADMIN_TOOLS = {
    "admin_overview",
    "admin_users",
    "admin_orgs",
    "admin_projects",
    "admin_storage",
    "admin_audit",
    "admin_set_signup",
    "admin_user_action",
    "list_incidents",
    "get_incident",
    "set_incident_status",
}
# W8 data manager and analytics tools; tests/test_analytics.py runs each of them.
W8_TOOLS = {"query_images", "bulk_images", "log_time", "project_analytics"}
W14B_TOOLS = {
    "get_schema",
    "set_schema",
    "add_field",
    "add_column",
    "get_response",
    "write_response",
    "set_meta",
    "query_items",
    "list_templates",
    "save_template",
    "create_project_from_template",
}
# Organisations, final annotations, webhooks, uploads and the rest; tests/test_agent_interfaces.py runs each.
INTERFACE_TOOLS = {
    "list_orgs",
    "create_org",
    "set_member",
    "remove_member",
    "invite_member",
    "cancel_invitation",
    "save_annotations",
    "save_annotation_set",
    "delete_annotation_set",
    "create_webhook",
    "update_webhook",
    "delete_webhook",
    "send_webhook",
    "update_task",
    "delete_task",
    "get_attributes",
    "delete_field",
    "update_column",
    "delete_column",
    "delete_template",
    "inspect_upload",
    "discard_upload",
    "convert_scene",
    "set_scene_up",
    "get_server_info",
}
VIDEO_TOOLS = {
    "list_videos",
    "get_video_tracks",
    "get_frame_annotations",
    "list_tracking_methods",
    "track_video",
    "set_frame_annotations",
    "list_tracks",
    "create_track",
    "update_track",
    "set_track_attribute",
}


def test_every_tool_runs(client, monkeypatch):
    """Each tool in the catalogue, called the way an agent would, succeeds.

    The model-backed ones (detection, segmentation, embeddings) are run in the
    e2e pass; here every other handler is exercised against a real project.
    """
    made = client.post(
        "/projects", json={"name": "EveryTool", "setup_type": "Bounding Box", "classes": ["a", "b"]}
    )
    name = made.json()["name"]
    client.post(
        f"/projects/{name}/images",
        files=[("files", (f"e{i}.png", _png(40 + i), "image/png")) for i in range(2)],
    )

    def call(tool, **arguments):
        out = client.post(f"/agent/tools/{tool}", json={"arguments": {"project": name, **arguments}}).json()
        assert not out["isError"], (tool, out["content"][0]["text"])
        return out["structuredContent"]

    session = client.post(
        "/agent/sessions", json={"project": name, "channel": "mcp", "title": "every"}
    ).json()
    client.headers["X-VisioFirm-Agent-Session"] = session["id"]
    try:
        assert any(p["project"] == name for p in call("list_projects")["projects"])
        assert call("get_project")["classes"] == ["a", "b"]
        assert [t["key"] for t in call("list_tasks")["tasks"]] == ["box"]
        assert "classification" in {t["key"] for t in call("list_annotation_types")["annotation_types"]}
        call("add_task", key="weather", type="classification", classes=["sun", "rain"])
        assert call("get_project", task="weather")["classes"] == ["sun", "rain"]
        assert len(call("list_images", random=1, seed=3)["images"]) == 1
        call("set_labeling_guide", guide="a: things; b: other things")
        assert (
            call("set_attributes", class_name="a", attributes=[{"key": "note", "type": "text"}])[
                "attributes"
            ][0]["key"]
            == "note"
        )
        assert "things" in call("get_project")["labeling_guide"]
        call(
            "write_predictions",
            image="e0.png",
            predictions=[box("a", 5, 5, confidence=0.9), box("b", 60, 60, confidence=0.3)],
        )
        rows = call("get_annotations", image="e0.png")["predictions"]
        tag = call("get_annotations", image="e0.png")["etag"]
        assert call("view_image", image="e0.png", overlay="predictions")
        low = next(r["id"] for r in rows if r["confidence"] == 0.3)
        call("update_annotation", annotation_id=low, label="a", if_match=tag)
        assert call("delete_annotation", annotation_id=low)["dry_run"] is True
        call("delete_annotation", annotation_id=low, confirm=True)
        assert call("accept_predictions", images=["e0.png"])["dry_run"] is True
        assert call("accept_predictions", images=["e0.png"], confirm=True)["accepted"] == 1
        call("write_predictions", image="e1.png", predictions=[box("b", 1, 1, confidence=0.2)])
        runs = call("list_runs")["runs"]
        assert runs and call("get_run", run_id=runs[0]["id"])["run"]["id"] == runs[0]["id"]
        evaluation = call("evaluate_run", run_id=runs[0]["id"])["evaluation"]
        assert call("list_evaluations")["evaluations"]
        assert call("get_evaluation", evaluation_id=evaluation["id"])["evaluation"]["id"] == evaluation["id"]
        assert "items" in call("uncertain_images", order="least_confident")
        call("discard_predictions", max_confidence=0.5, confirm=True)
        call("flag_for_review", image="e1.png", reason="unsure whether this is a or b")
        assert len(call("list_flags")["flags"]) == 1
        assert call("list_annotation_sets", image="e1.png")["sets"] == []
        assert call("compare_annotations", image="e1.png")["objects"] == []
        call("add_comment", image="e1.png", body="a or b? @platuser")
        assert call("list_comments", unresolved=True)["comments"][0]["image"] == "e1.png"
        call("add_classes", classes=["c"])
        call("rename_class", name="c", new_name="d", confirm=True)
        call("merge_classes", sources=["d"], target="a", confirm=True)
        call("write_predictions", image="e1.png", predictions=[box("a", 1, 1, confidence=0.6)] * 2)
        assert call("relabel_annotations", images=["e1.png"], to="b")["would_relabel"] == 2
        assert call("relabel_annotations", images=["e1.png"], to="b", confirm=True)["relabelled"] == 2
        real = call("get_annotations", image="e1.png")["predictions"][0]["id"]
        refused = client.post(
            "/agent/tools/delete_annotations",
            json={"arguments": {"project": name, "annotation_ids": [real, 999_999], "confirm": True}},
        ).json()
        assert refused["isError"] and "999999" in refused["content"][0]["text"]
        assert any(p["id"] == real for p in call("get_annotations", image="e1.png")["predictions"])
        assert call("delete_annotations", classes=["b"], kind="predictions", confirm=True)["deleted"] == 2
        call("delete_class", name="b", confirm=True)
        assert call("get_project")["classes"] == ["a"]
        first = call("commit", message="first")["sha"]
        call("create_tag", name="v1", ref=first)
        assert call("list_commits")["commits"][0]["sha"] == first
        assert "added" in json.dumps(call("diff_versions", **{"from": "@empty", "to": "v1"}))
        assert call("undo_my_session")["dry_run"] is True
        call("undo_my_session", confirm=True)
        call("update_project_settings", description="every tool")
        assert call("get_project_settings")["description"] == "every tool"
        assert call("reorder_classes", classes=["a"])["classes"] == ["a"]
        call("set_project_visibility", visibility="private", confirm=True)
        call("archive_project", confirm=True)
        lab = client.post("/orgs", json={"name": "Platform lab"}).json()["slug"]
        assert call("transfer_project", org=lab)["dry_run"] is True
        call("delete_project", confirm=True)
        for tool, arguments in (("set_preferences", {"crosshair": True}), ("get_preferences", {})):
            out = client.post(f"/agent/tools/{tool}", json={"arguments": arguments}).json()
            assert out["structuredContent"]["crosshair"] is True
    finally:
        client.headers.pop("X-VisioFirm-Agent-Session", None)

    # OCR tools, on an OCR project with a stub engine (nothing leaves the machine).
    from visiofirm.inference.ocr import OcrEngine

    class _EmptyOcr(OcrEngine):
        name = "rapidocr"

        def _read(self, image, *, languages, granularity):
            return []

    monkeypatch.setattr("visiofirm.services.ocr.load_engine", lambda name="auto": _EmptyOcr())
    made = client.post(
        "/projects", json={"name": "EveryOcr", "setup_type": "Text Recognition (OCR)", "classes": []}
    )
    ocr_name = made.json()["name"]
    client.post(f"/projects/{ocr_name}/images", files=[("files", ("o0.png", _png(60), "image/png"))])
    client.put(
        f"/projects/{ocr_name}/images/o0.png/annotations",
        json={
            "annotations": [{"label": "text", "bbox": [1, 2, 20, 10], "text": "60606", "reading_order": 1}]
        },
    )
    annotation_id = client.get(f"/projects/{ocr_name}/images/o0.png/annotations").json()["annotations"][0][
        "id"
    ]

    def call_ocr(tool, **arguments):
        out = client.post(
            f"/agent/tools/{tool}", json={"arguments": {"project": ocr_name, **arguments}}
        ).json()
        assert not out["isError"], (tool, out["content"][0]["text"])
        return out["structuredContent"]

    assert call_ocr("read_text", image="o0.png")["text"] == ""
    assert call_ocr("ocr_region", image="o0.png", region={"bbox": [1, 2, 20, 10]})["regions"] == []
    assert call_ocr("search_text", q="60606")["total"] == 1
    assert call_ocr("set_reading_order", image="o0.png", annotation_ids=[annotation_id])["updated"] == 1
    client.delete(f"/projects/{ocr_name}")

    listed = {t["name"] for t in client.get("/agent/tools").json()}
    exercised = {
        "list_projects",
        "get_project",
        "list_tasks",
        "list_annotation_types",
        "add_task",
        "list_images",
        "set_labeling_guide",
        "set_attributes",
        "write_predictions",
        "get_annotations",
        "view_image",
        "update_annotation",
        "delete_annotation",
        "delete_annotations",
        "relabel_annotations",
        "accept_predictions",
        "discard_predictions",
        "list_runs",
        "get_run",
        "evaluate_run",
        "list_evaluations",
        "get_evaluation",
        "uncertain_images",
        "flag_for_review",
        "list_flags",
        "list_annotation_sets",
        "compare_annotations",
        "add_comment",
        "list_comments",
        "add_classes",
        "rename_class",
        "merge_classes",
        "delete_class",
        "commit",
        "create_tag",
        "list_commits",
        "diff_versions",
        "undo_my_session",
        "get_preferences",
        "set_preferences",
        "get_project_settings",
        "update_project_settings",
        "reorder_classes",
        "set_project_visibility",
        "archive_project",
        "transfer_project",
        "delete_project",
        "read_text",
        "ocr_region",
        "search_text",
        "set_reading_order",
    }
    expected = (
        MODEL_TOOLS
        | VIDEO_TOOLS
        | COVERAGE_TOOLS
        | SCENE_TOOLS
        | WORKFLOW_TOOLS
        | W14B_TOOLS
        | W8_TOOLS
        | WEBHOOK_TOOLS
        | INTERFACE_TOOLS
    )
    extra = listed - exercised
    assert expected <= extra
    assert extra - expected <= ADMIN_TOOLS


def test_bulk_and_class_scoped_changes(client):
    """Several boxes on one image, or one class across images, in one call:
    reject the person predictions, accept only the cars, turn trucks into
    buses, delete two chosen boxes."""
    name = client.post(
        "/projects",
        json={"name": "Bulk", "setup_type": "Bounding Box", "classes": ["car", "person", "bus", "truck"]},
    ).json()["name"]
    client.post(
        f"/projects/{name}/images",
        files=[("files", (f"b{i}.png", _png(70 + i), "image/png")) for i in range(3)],
    )
    url = f"/projects/{name}"
    client.put(
        f"{url}/images/b0.png/predictions",
        json={
            "predictions": [
                box("car", 5, 5, confidence=0.9),
                box("car", 50, 5, confidence=0.5),
                box("person", 5, 50, confidence=0.8),
                box("truck", 50, 50, confidence=0.7),
            ]
        },
    )
    client.put(
        f"{url}/images/b1.png/predictions",
        json={
            "predictions": [
                box("person", 5, 5, confidence=0.6),
                box("person", 50, 5, confidence=0.4),
                box("bus", 5, 50, confidence=0.9),
            ]
        },
    )
    client.put(
        f"{url}/images/b2.png/annotations",
        json={"annotations": [box("car", 5, 5), box("person", 50, 5), box("person", 5, 50)]},
    )

    def rows(image, part):
        return client.get(f"{url}/images/{image}/annotations").json()[part]

    # Reject one class: everywhere (dry run), then on one image.
    assert (
        client.delete(f"{url}/predictions", params={"class": "person", "dry_run": True}).json()[
            "would_delete"
        ]
        == 3
    )
    assert (
        client.delete(f"{url}/predictions", params={"class": "person", "image": "b1.png"}).json()["deleted"]
        == 2
    )
    assert [r["label"] for r in rows("b1.png", "predictions")] == ["bus"]
    assert "person" in [r["label"] for r in rows("b0.png", "predictions")]
    # Accept one class only.
    assert (
        client.post(f"{url}/predictions/accept", json={"min_confidence": 0, "classes": ["car"]}).json()[
            "accepted"
        ]
        == 2
    )
    assert sorted(r["label"] for r in rows("b0.png", "predictions")) == ["person", "truck"]
    # Relabel one class, previewed per class first.
    preview = client.post(
        f"{url}/annotations/relabel", json={"classes": ["truck"], "to": "bus", "dry_run": True}
    ).json()
    assert (
        preview["would_change"] == 1
        and preview["by_class"] == {"truck": 1}
        and preview["images"] == ["b0.png"]
    )
    assert (
        client.post(f"{url}/annotations/relabel", json={"classes": ["truck"], "to": "bus"}).json()["changed"]
        == 1
    )
    assert "bus" in [r["label"] for r in rows("b0.png", "predictions")]
    unknown = client.post(f"{url}/annotations/relabel", json={"classes": ["bus"], "to": "van"})
    assert 400 <= unknown.status_code < 500 and "class" in unknown.text
    # Several chosen boxes on one image.
    people = [r["id"] for r in rows("b2.png", "annotations") if r["label"] == "person"]
    preview = client.post(
        f"{url}/annotations/delete", json={"annotation_ids": people, "dry_run": True}
    ).json()
    assert preview == {
        "changed": 0,
        "dry_run": True,
        "would_change": 2,
        "by_class": {"person": 2},
        "images": ["b2.png"],
    }
    assert client.post(f"{url}/annotations/delete", json={"annotation_ids": people}).json()["changed"] == 2
    assert [r["label"] for r in rows("b2.png", "annotations")] == ["car"]
    # Accepted annotations of a class, leaving predictions alone.
    gone = client.post(f"{url}/annotations/delete", json={"classes": ["car"], "kind": "annotations"}).json()
    assert gone["changed"] == 3 and gone["images"] == ["b0.png", "b2.png"]
    assert rows("b2.png", "annotations") == [] and len(rows("b0.png", "predictions")) == 2

    # The same through the agent tools, and the whole session undone.
    session = client.post("/agent/sessions", json={"project": name, "channel": "mcp", "title": "bulk"}).json()
    client.headers["X-VisioFirm-Agent-Session"] = session["id"]
    try:

        def call(tool, **arguments):
            return client.post(
                f"/agent/tools/{tool}", json={"arguments": {"project": name, **arguments}}
            ).json()

        assert call("delete_annotations")["isError"]  # a filter is required
        listed = {t["name"]: t for t in client.get("/agent/tools").json()}
        assert listed["delete_annotations"]["destructive"] and listed["relabel_annotations"]["destructive"]
        assert "classes" in listed["discard_predictions"]["input_schema"]["properties"]
        preview = call("discard_predictions", classes=["bus"])["structuredContent"]
        assert preview["dry_run"] and preview["would_delete"] == 2
        assert call("discard_predictions", classes=["bus"], confirm=True)["structuredContent"]["deleted"] == 2
        assert [r["label"] for r in rows("b0.png", "predictions")] == ["person"]
        assert len(call("undo_my_session", confirm=True)["structuredContent"]["restored"]) == 2
        assert sorted(r["label"] for r in rows("b0.png", "predictions")) == ["bus", "person"]
    finally:
        client.headers.pop("X-VisioFirm-Agent-Session", None)


def test_accept_and_discard_record_decisions(client, project):
    from sqlalchemy import select

    from visiofirm.db.engine import connection
    from visiofirm.db.tables import prediction_decision

    name = client.post(
        "/projects", json={"name": "Decisions", "setup_type": "Bounding Box", "classes": ["car", "van"]}
    ).json()["name"]
    client.post(f"/projects/{name}/images", files=[("files", ("d0.png", _png(40), "image/png"))])
    put = client.put(
        f"/projects/{name}/images/d0.png/predictions",
        json={"predictions": [box("car", 5, 5, confidence=0.9), box("van", 60, 60, confidence=0.4)]},
    )
    assert put.status_code == 200, put.text
    assert (
        client.post(f"/projects/{name}/predictions/accept", json={"min_confidence": 0.8}).json()["accepted"]
        == 1
    )
    assert client.delete(f"/projects/{name}/predictions").status_code == 200
    with connection() as conn:
        rows = conn.execute(
            select(
                prediction_decision.c.label, prediction_decision.c.accepted, prediction_decision.c.origin
            ).where(prediction_decision.c.project_id.in_(select_project_id(name)))
        ).all()
    assert sorted((r.label, r.accepted) for r in rows) == [("car", True), ("van", False)]


def select_project_id(name):
    from sqlalchemy import select

    from visiofirm.db.tables import project

    return select(project.c.id).where(project.c.name == name)
