"""Bulk actions over the API, on selected pictures and on all that match a filter."""

from __future__ import annotations

import io
import uuid
import zipfile

import analytics_fixtures
import pytest
from analytics_fixtures import _bulk, _by_filter, _png

api = analytics_fixtures.api

pytestmark = pytest.mark.slow


# --------------------------------------------------------- bulk actions
@pytest.fixture
def bulk_project(api) -> str:
    """Four pictures: two annotated, two with predictions, and a tag and a note field."""
    c = api["client"]
    owner_h = api["owner_headers"]
    name = f"AnBulk{uuid.uuid4().hex[:6]}"
    made = c.post(
        "/projects",
        json={"name": name, "setup_type": "Bounding Box", "classes": ["car", "dog"], "org": api["org"]},
        headers=owner_h,
    )
    assert made.status_code == 201, made.text
    upload = c.post(
        f"/projects/{name}/images",
        files=[("files", (f"b{index}.png", _png(index + 20), "image/png")) for index in range(4)],
        headers=owner_h,
    )
    assert upload.json()["added"] == 4
    doc = c.get(f"/projects/{name}/schema", headers=owner_h).json()
    doc["fields"] = [
        {"key": "tags", "type": "multi", "options": ["a", "b", "c"], "group": "Tags"},
        {"key": "note", "type": "text"},
    ]
    assert (
        c.put(
            f"/projects/{name}/schema", json={"document": doc, "confirm": True}, headers=owner_h
        ).status_code
        == 200
    )
    box = {"bbox": [1, 1, 10, 10]}
    assert (
        c.put(
            f"/projects/{name}/images/b0.png/annotations",
            json={"annotations": [{"label": "car", **box}]},
            headers=owner_h,
        ).status_code
        == 200
    )
    assert (
        c.put(
            f"/projects/{name}/images/b1.png/annotations",
            json={"annotations": [{"label": "dog", **box}]},
            headers=owner_h,
        ).status_code
        == 200
    )
    assert (
        c.put(
            f"/projects/{name}/images/b2.png/predictions",
            json={
                "predictions": [
                    {"label": "car", **box, "confidence": 0.8},
                    {"label": "dog", **box, "confidence": 0.3},
                ],
                "origin": "model:demo",
            },
            headers=owner_h,
        ).status_code
        == 200
    )
    assert (
        c.put(
            f"/projects/{name}/images/b3.png/predictions",
            json={"predictions": [{"label": "dog", **box, "confidence": 0.4}], "origin": "model:demo"},
            headers=owner_h,
        ).status_code
        == 200
    )
    return name


def test_a_bulk_status_without_a_stage_is_refused(api, bulk_project):
    c = api["client"]
    owner_h = api["owner_headers"]
    name = bulk_project
    # Validation: a status action without a stage is refused before any job starts.
    bad = c.post(f"/projects/{name}/images/bulk", json={"action": "status"}, headers=owner_h)
    assert bad.status_code == 422


def test_a_bulk_status_moves_all_matching(api, bulk_project):
    c = api["client"]
    name = bulk_project
    # Status on all matching (filter by filename contains b).
    job = _bulk(
        c,
        name,
        {
            "action": "status",
            "stage": "in_review",
            "filter": {"key": "filename", "op": "contains", "value": "b"},
        },
    )
    assert job["state"] == "completed", job
    assert job["result"]["updated"] == 4 and job["counts"]["done"] == 4 and job["counts"]["total"] == 4
    assert _by_filter(c, name, {"key": "stage", "op": "eq", "value": "in_review"}) == [
        "b0.png",
        "b1.png",
        "b2.png",
        "b3.png",
    ]


def test_bulk_assign_gives_the_selected_pictures_to_a_person(api, bulk_project):
    c = api["client"]
    owner_h = api["owner_headers"]
    name = bulk_project
    # Assign selected images to mate.
    job = _bulk(
        c, name, {"action": "assign", "images": ["b0.png", "b1.png"], "to": [api["mate"]], "kind": "annotate"}
    )
    assert job["state"] == "completed", job
    assert job["result"] == {"images": 2, "tasks": 2}
    page = c.get(f"/projects/{name}/images/page", params={"limit": 20}, headers=owner_h).json()["items"]
    by_name = {item["filename"]: item for item in page}
    assert by_name["b0.png"]["assignees"] and by_name["b0.png"]["assignees"][0]["name"].startswith("Anmate")
    assert by_name["b1.png"]["assignees"] and by_name["b1.png"]["assignees"][0]["name"].startswith("Anmate")
    assert by_name["b2.png"]["assignees"] == []


def test_bulk_tags_are_set_added_and_removed(api, bulk_project):
    c = api["client"]
    name = bulk_project
    # Tag set/add/remove over all four images.
    job = _bulk(
        c,
        name,
        {
            "action": "tag",
            "field": "tags",
            "value": "a",
            "mode": "set",
            "filter": {"key": "filename", "op": "contains", "value": "b"},
        },
    )
    assert job["state"] == "completed" and job["result"] == {"updated": 4, "field": "tags"}, job
    assert _by_filter(c, name, {"key": "tag", "op": "has", "value": "a"}) == [
        "b0.png",
        "b1.png",
        "b2.png",
        "b3.png",
    ]
    job = _bulk(
        c, name, {"action": "tag", "field": "tags", "value": "b", "mode": "add", "images": ["b0.png"]}
    )
    assert job["state"] == "completed", job
    assert _by_filter(c, name, {"key": "tag", "op": "has", "value": "b"}) == ["b0.png"]
    job = _bulk(
        c, name, {"action": "tag", "field": "tags", "value": "a", "mode": "remove", "images": ["b0.png"]}
    )
    assert job["state"] == "completed", job
    assert _by_filter(c, name, {"key": "tag", "op": "has", "value": "a"}) == ["b1.png", "b2.png", "b3.png"]
    assert _by_filter(c, name, {"key": "tag", "op": "has", "value": "b"}) == ["b0.png"]


def test_a_split_name_too_long_is_refused_before_a_job(api, bulk_project):
    c = api["client"]
    owner_h = api["owner_headers"]
    name = bulk_project
    # A split name longer than the column allows is refused before starting a job.
    too_long = c.post(
        f"/projects/{name}/images/bulk",
        json={"action": "split", "split": "x" * 17, "images": ["b0.png"]},
        headers=owner_h,
    )
    assert too_long.status_code == 422


def test_a_bulk_split_is_kept_by_an_export_and_can_be_cleared(api, bulk_project):
    c = api["client"]
    owner_h = api["owner_headers"]
    name = bulk_project
    # Split assign and clear.
    job = _bulk(c, name, {"action": "split", "split": "val", "images": ["b0.png", "b1.png"]})
    assert job["state"] == "completed" and job["result"] == {"updated": 2, "split": "val"}, job
    assert _by_filter(c, name, {"key": "split", "op": "eq", "value": "val"}) == ["b0.png", "b1.png"]
    # Export keeps the assigned split.
    job = _bulk(c, name, {"action": "export", "format": "COCO", "images": ["b0.png", "b1.png"]})
    assert job["state"] == "completed", job
    assert job["result"]["images"] == 2 and job["result"]["url"].startswith(
        f"/api/v1/projects/{name}/exports/"
    )
    archive = c.get(job["result"]["url"].removeprefix("/api/v1/"), headers=owner_h)
    assert archive.status_code == 200 and archive.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(archive.content)) as zipped:
        names = zipped.namelist()
    assert any("/val/" in name for name in names), names
    assert not any("/train/" in name and name.endswith(".png") for name in names), names
    job = _bulk(c, name, {"action": "split", "split": "", "images": ["b0.png", "b1.png"]})
    assert job["state"] == "completed" and job["result"]["split"] is None
    assert _by_filter(c, name, {"key": "split", "op": "exists", "value": True}) == []


def test_bulk_flag_marks_the_selected_pictures(api, bulk_project):
    c = api["client"]
    name = bulk_project
    # Flag and flag filter.
    job = _bulk(c, name, {"action": "flag", "reason": "Blurry", "images": ["b1.png"]})
    assert job["state"] == "completed" and job["result"] == {"flagged": 1}, job
    assert _by_filter(c, name, {"key": "flagged", "value": True}) == ["b1.png"]


def test_bulk_accept_and_discard_of_predictions(api, bulk_project):
    c = api["client"]
    owner_h = api["owner_headers"]
    name = bulk_project
    # Accept predictions on b2 (>= 0.5) and discard on b3, via filter and selection.
    job = _bulk(
        c,
        name,
        {
            "action": "accept_predictions",
            "min_confidence": 0.5,
            "filter": {"key": "filename", "op": "eq", "value": "b2.png"},
        },
    )
    assert job["state"] == "completed" and job["result"]["accepted"] == 1, job
    job = _bulk(c, name, {"action": "discard_predictions", "images": ["b3.png"]})
    assert job["state"] == "completed" and job["result"]["deleted"] == 1, job
    page = {
        i["filename"]: i
        for i in c.get(f"/projects/{name}/images/page", params={"limit": 20}, headers=owner_h).json()["items"]
    }
    assert page["b2.png"]["objects"] == 1 and page["b2.png"]["predictions"] == 1
    assert page["b3.png"]["predictions"] == 0


def test_bulk_delete_takes_all_matching(api, bulk_project):
    c = api["client"]
    name = bulk_project
    # Delete over all matching: b3 only.
    job = _bulk(c, name, {"action": "delete", "filter": {"key": "filename", "op": "eq", "value": "b3.png"}})
    assert job["state"] == "completed" and job["result"]["deleted"] == 1, job
    assert _by_filter(c, name, {"key": "filename", "op": "contains", "value": "b"}) == [
        "b0.png",
        "b1.png",
        "b2.png",
    ]


def test_a_bulk_action_on_a_missing_picture_fails_the_job(api, bulk_project):
    c = api["client"]
    name = bulk_project
    # A missing selected filename fails the job cleanly.
    job = _bulk(c, name, {"action": "split", "split": "val", "images": ["missing.png"]})
    assert job["state"] == "failed" and job["error_code"] == "not_found"
