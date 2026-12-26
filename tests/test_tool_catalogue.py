"""The agent tool catalogue, and every tool in it run once or named with the test that runs it."""

from __future__ import annotations

import json
import uuid

import platform_fixtures
import pytest
from platform_fixtures import _png, box

client = platform_fixtures.client
project = platform_fixtures.project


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
# W14b schema/fields/columns/templates tools; tests/test_templates.py runs each of them.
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


# Organisations, final annotations, webhooks, uploads and the rest; tests/assistant runs each.
INTERFACE_TOOLS = {
    "create_sample_project",  # tests/test_sample_project.py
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


TRACK_TOOLS = {"split_track", "merge_tracks", "delete_track", "list_tracks", "create_track", "update_track"}


VIDEO_TOOLS = TRACK_TOOLS | {
    "list_videos",
    "get_video_tracks",
    "get_frame_annotations",
    "list_tracking_methods",
    "track_video",
    "set_frame_annotations",
    "set_track_attribute",
}


@pytest.fixture
def call(client):
    """A tool on a fresh project of two pictures and classes a and b, under an agent session."""
    made = client.post(
        "/projects",
        json={
            "name": f"EveryTool{uuid.uuid4().hex[:6]}",
            "setup_type": "Bounding Box",
            "classes": ["a", "b"],
        },
    )
    name = made.json()["name"]
    client.post(
        f"/projects/{name}/images",
        files=[("files", (f"e{i}.png", _png(40 + i), "image/png")) for i in range(2)],
    )

    def tool_call(tool, **arguments):
        out = client.post(f"/agent/tools/{tool}", json={"arguments": {"project": name, **arguments}}).json()
        assert not out["isError"], (tool, out["content"][0]["text"])
        return out["structuredContent"]

    session = client.post(
        "/agent/sessions", json={"project": name, "channel": "mcp", "title": "every"}
    ).json()
    client.headers["X-VisioFirm-Agent-Session"] = session["id"]
    tool_call.project = name
    yield tool_call
    client.headers.pop("X-VisioFirm-Agent-Session", None)


def test_the_project_and_task_tools_run(call):
    name = call.project
    assert any(p["project"] == name for p in call("list_projects")["projects"])
    assert call("get_project")["classes"] == ["a", "b"]
    assert [t["key"] for t in call("list_tasks")["tasks"]] == ["box"]
    assert "classification" in {t["key"] for t in call("list_annotation_types")["annotation_types"]}
    call("add_task", key="weather", type="classification", classes=["sun", "rain"])
    assert call("get_project", task="weather")["classes"] == ["sun", "rain"]
    assert len(call("list_images", random=1, seed=3)["images"]) == 1
    call("set_labeling_guide", guide="a: things; b: other things")
    assert (
        call("set_attributes", class_name="a", attributes=[{"key": "note", "type": "text"}])["attributes"][0][
            "key"
        ]
        == "note"
    )
    assert "things" in call("get_project")["labeling_guide"]


def test_the_annotation_and_prediction_tools_run(call):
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


def test_the_run_and_evaluation_tools_run(call):
    accepted = [box("a", 5, 5, confidence=0.9)]
    call("write_predictions", image="e0.png", predictions=accepted)
    assert call("accept_predictions", images=["e0.png"], confirm=True)["accepted"] == 1
    call("write_predictions", image="e1.png", predictions=[box("b", 1, 1, confidence=0.2)])
    runs = call("list_runs")["runs"]
    assert runs and call("get_run", run_id=runs[0]["id"])["run"]["id"] == runs[0]["id"]
    evaluation = call("evaluate_run", run_id=runs[0]["id"])["evaluation"]
    assert call("list_evaluations")["evaluations"]
    assert call("get_evaluation", evaluation_id=evaluation["id"])["evaluation"]["id"] == evaluation["id"]
    assert "items" in call("uncertain_images", order="least_confident")
    call("discard_predictions", max_confidence=0.5, confirm=True)


def test_the_review_and_comment_tools_run(call):
    call("flag_for_review", image="e1.png", reason="unsure whether this is a or b")
    assert len(call("list_flags")["flags"]) == 1
    assert call("list_annotation_sets", image="e1.png")["sets"] == []
    assert call("compare_annotations", image="e1.png")["objects"] == []
    call("add_comment", image="e1.png", body="a or b? @platuser")
    assert call("list_comments", unresolved=True)["comments"][0]["image"] == "e1.png"


def test_the_class_tools_run(call):
    call("add_classes", classes=["c"])
    call("rename_class", name="c", new_name="d", confirm=True)
    call("merge_classes", sources=["d"], target="a", confirm=True)


def test_the_relabel_and_delete_tools_run(client, call):
    name = call.project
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


def test_the_version_and_undo_tools_run(call):
    accepted = [box("a", 5, 5, confidence=0.9)]
    call("write_predictions", image="e0.png", predictions=accepted)
    assert call("accept_predictions", images=["e0.png"], confirm=True)["accepted"] == 1
    first = call("commit", message="first")["sha"]
    call("create_tag", name="v1", ref=first)
    assert call("list_commits")["commits"][0]["sha"] == first
    assert "added" in json.dumps(call("diff_versions", **{"from": "@empty", "to": "v1"}))
    assert call("undo_my_session")["dry_run"] is True
    call("undo_my_session", confirm=True)


def test_the_lifecycle_and_preference_tools_run(client, call):
    call("delete_class", name="b", confirm=True)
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


def test_every_tool_is_run_somewhere(client):
    """The model-backed ones are run in the e2e pass, the rest by the tests named beside their lists."""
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
        "request_class_change",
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
