"""A video's events and segments, the counts derived from them and the columns they fill."""

from __future__ import annotations

import json

import pytest
import schema_fixtures
from schema_fixtures import _import, _put_schema, _schema, _unique, _video_bytes

client = schema_fixtures.client

# ------------------------------------------------------------ timeline events
EVENTS = [
    {"label": "case_placed", "frame": 31, "values": {"size": "M", "hand": "left"}},
    {"label": "case_placed", "frame": 72, "values": {"size": "M", "hand": "right"}},
    {"label": "case_placed", "frame": 103, "values": {"size": "L", "hand": "both"}},
]


SEGMENTS = [{"label": "hands_occluded", "frame": 80, "end_frame": 98}]


def _picks_project(client) -> str:
    """A project from the video counting template."""
    name = _unique("Picks")
    made = client.post("/projects", json={"name": name, "template": "count_video_events"})
    assert made.status_code == 201, made.text
    return name


@pytest.fixture
def picks(client, tmp_path) -> tuple[str, int]:
    """The counting project with one clip whose metadata names a device; its name and the clip's id."""
    project = _picks_project(client)
    _import(
        client,
        project,
        {
            "pick_0412.mp4": _video_bytes(tmp_path),
            "metadata.json": json.dumps({"pick_0412.mp4": {"device": "TC52"}}).encode(),
        },
    )
    return project, client.get(f"/projects/{project}/videos").json()[0]["id"]


@pytest.fixture
def counted(client, picks):
    """The clip saved with three picks and one segment, matching its count."""
    project, video_id = picks
    saved = client.put(
        f"/projects/{project}/items/{video_id}/response",
        json={
            "values": {"pick_status": "P", "cases_placed": 3, "packs_on_screen": 7},
            "events": EVENTS,
            "segments": SEGMENTS,
        },
    )
    assert saved.status_code == 200, saved.text
    return project, video_id, saved.json()


def _repo_of(project: str):
    from visiofirm.accounts.access import project_root
    from visiofirm.db.repository import ProjectRepository

    return ProjectRepository.open(project_root(project))


def test_the_video_counting_template_has_its_tasks_fields_and_columns(client):
    project = _unique("Picks")
    made = client.post("/projects", json={"name": project, "template": "count_video_events"})
    assert made.status_code == 201, made.text
    assert made.json()["setup_type"] == "Video Detection"
    doc = _schema(client, project)
    assert [t["key"] for t in doc["tasks"]] == ["case_placed", "hands_occluded"]
    assert [t["type"] for t in doc["tasks"]] == ["event", "segment"]
    assert [f["key"] for f in doc["fields"]] == [
        "pick_status",
        "cases_placed",
        "packs_on_screen",
        "device",
    ]
    assert [c["key"] for c in doc["columns"]] == ["cases_placed", "device"]
    assert all(c["show_in_editor"] for c in doc["columns"])


def test_a_videos_metadata_default_reaches_its_response_and_column(client, picks):
    from visiofirm.db.columns.stored import stored_values

    project, video_id = picks
    initial = client.get(f"/projects/{project}/items/{video_id}/response").json()
    assert initial["meta"] == {"device": "TC52"} and initial["events"] == [] and initial["segments"] == []
    # The Device column takes the metadata default before any answer is saved.
    repo = _repo_of(project)
    shown = stored_values(repo.project_scope, "video", [video_id], ["device"])
    assert shown[video_id]["device"].text == "TC52"


def test_a_count_that_does_not_match_the_events_blocks_a_save_but_not_a_draft(client, picks):
    project, video_id = picks
    # A count that does not match the events is blocking for must_match.
    mismatch = client.put(
        f"/projects/{project}/items/{video_id}/response",
        json={
            "values": {"pick_status": "P", "cases_placed": 2, "packs_on_screen": 7},
            "events": EVENTS,
            "segments": SEGMENTS,
        },
    )
    assert mismatch.status_code == 400
    assert any(i["code"] == "count_mismatch" for i in mismatch.json()["context"]["issues"])
    draft = client.put(
        f"/projects/{project}/items/{video_id}/response",
        params={"draft": True},
        json={
            "values": {"pick_status": "P", "cases_placed": 2, "packs_on_screen": 7},
            "events": EVENTS,
            "segments": SEGMENTS,
        },
    )
    assert draft.status_code == 200
    assert any(
        i["code"] == "count_mismatch" and i["severity"] == "warning" for i in draft.json()["validation"]
    )


def test_bad_segment_spans_labels_and_values_are_refused(client, picks):
    project, video_id = picks
    # A bad segment span and unknown labels are refused.
    bad_span = client.post(
        f"/projects/{project}/items/{video_id}/response:validate",
        json={
            "values": {"pick_status": "P", "cases_placed": 0, "packs_on_screen": 7},
            "segments": [{"label": "hands_occluded", "frame": 10, "end_frame": 10}],
        },
    )
    assert bad_span.status_code == 200 and bad_span.json()["valid"] is False
    bad_label = client.post(
        f"/projects/{project}/items/{video_id}/response:validate",
        json={
            "values": {"pick_status": "P", "cases_placed": 0, "packs_on_screen": 7},
            "events": [{"label": "nope", "frame": 1}],
        },
    )
    assert any(i["code"] == "unknown_label" for i in bad_label.json()["issues"])
    bad_attr = client.post(
        f"/projects/{project}/items/{video_id}/response:validate",
        json={
            "values": {"pick_status": "P", "cases_placed": 0, "packs_on_screen": 7},
            "events": [{"label": "case_placed", "frame": 1, "values": {"size": "XL"}}],
        },
    )
    assert any(i["field"] == "size" for i in bad_attr.json()["issues"])


def test_saved_events_and_segments_carry_their_seconds(counted):
    _project, _video_id, body = counted
    assert body["values"] == {
        "pick_status": "P",
        "cases_placed": 3,
        "packs_on_screen": 7,
        "device": "TC52",
    }
    assert [e["frame"] for e in body["events"]] == [31, 72, 103]
    assert [e["seconds"] for e in body["events"]] == [1.24, 2.88, 4.12]
    assert body["segments"][0]["frame"] == 80 and body["segments"][0]["end_frame"] == 98
    assert body["segments"][0]["seconds"] == 3.2 and body["segments"][0]["end_seconds"] == 3.92
    assert body["validation"] == []


def test_a_videos_answers_fill_its_columns(counted):
    from visiofirm.db.columns.stored import stored_values

    project, video_id, _body = counted
    repo = _repo_of(project)
    # Columns materialised in the same save.
    stored = stored_values(repo.project_scope, "video", [video_id], ["cases_placed", "device"])[video_id]
    assert stored["cases_placed"].num == 3 and stored["cases_placed"].text == "3"
    assert stored["device"].text == "TC52"


def test_timeline_items_count_as_work_of_their_task(counted):
    from visiofirm.errors import Conflict
    from visiofirm.services import annotation_tasks

    project, _video_id, _body = counted
    repo = _repo_of(project)
    assert repo.tasks.usage("case_placed")["timeline_items"] == 3
    with pytest.raises(Conflict):
        annotation_tasks.remove_task(repo, "case_placed")
    assert repo.classes.usage("case_placed")["annotations"] >= 3


def test_a_stale_etag_is_refused_and_a_save_replaces_the_timeline(client, counted):
    project, video_id, body = counted
    etag = body["etag"]
    # Timeline replacement on a second save and stale ETag.
    stale = client.put(
        f"/projects/{project}/items/{video_id}/response",
        headers={"If-Match": '"nope"'},
        json={"values": {"pick_status": "X", "cases_placed": 0, "packs_on_screen": 1}},
    )
    assert stale.status_code == 412
    replaced = client.put(
        f"/projects/{project}/items/{video_id}/response",
        headers={"If-Match": etag},
        json={"values": {"pick_status": "X", "cases_placed": 0, "packs_on_screen": 1}},
    )
    assert (
        replaced.status_code == 200 and replaced.json()["events"] == [] and replaced.json()["segments"] == []
    )


def test_a_video_has_one_response_and_no_sets(client, picks):
    project, video_id = picks
    # Video responses are one per video (no sets).
    assert client.get(f"/projects/{project}/items/{video_id}/response", params={"set": 3}).status_code in (
        400,
        404,
    )


def test_suggest_mode_count_only_warns(client, tmp_path):
    name = _unique("Suggest")
    made = client.post("/projects", json={"name": name, "template": "count_video_events"})
    project = made.json()["name"]
    doc = _schema(client, project)
    for field in doc["fields"]:
        if field["key"] == "cases_placed":
            field["derive"]["mode"] = "suggest"
    assert _put_schema(client, project, doc).status_code == 200
    _import(client, project, {"clip.mp4": _video_bytes(tmp_path, frames=60)})
    video_id = client.get(f"/projects/{project}/videos").json()[0]["id"]
    saved = client.put(
        f"/projects/{project}/items/{video_id}/response",
        json={
            "values": {"pick_status": "P", "cases_placed": 5, "packs_on_screen": 2},
            "events": [{"label": "case_placed", "frame": 10, "values": {"size": "S", "hand": "left"}}],
        },
    )
    assert saved.status_code == 200
    assert any(
        i["code"] == "count_mismatch" and i["severity"] == "warning" for i in saved.json()["validation"]
    )
