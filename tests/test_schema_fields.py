"""W14b: item fields, metadata, timeline events/segments, custom columns, schema
versions and impact previews, templates, field agreement and unified export."""

from __future__ import annotations

import io
import json
import time
import uuid
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from pydantic import ValidationError

from visiofirm.errors import ValidationFailed
from visiofirm.fields import (
    AttributeDef,
    clean_value,
    normalize_values,
    parse_field_schema,
)
from visiofirm.schema import Column
from visiofirm.schema.templates import BUILTIN_BY_KEY
from visiofirm.services.field_agreement import (
    compare_fields,
    event_agreement,
    field_score,
    segment_agreement,
    weighted_overall,
)


def _png(seed: int = 0, size: tuple[int, int] = (48, 64)) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (*size[::-1], 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


def _video_bytes(folder: Path, frames: int = 150, fps: float = 25.0) -> bytes:
    import cv2

    path = folder / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (64, 48))
    for index in range(frames):
        writer.write(np.full((48, 64, 3), index % 255, dtype=np.uint8))
    writer.release()
    return path.read_bytes()


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    username = f"w14b{uuid.uuid4().hex[:6]}"
    create_user("Schema", "Fields", username, f"{username}@test.local", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(username).id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


def _unique(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:6]}"


def _upload(client, files: dict[str, bytes]) -> str:
    upload_id = client.post("/uploads").json()["upload_id"]
    multipart = []
    for name, data in files.items():
        mime = (
            "video/mp4"
            if name.endswith(".mp4")
            else "application/json"
            if name.endswith(".json")
            else "text/csv"
            if name.endswith(".csv")
            else "image/png"
        )
        multipart.append(("files", (name, data, mime)))
    response = client.post(f"/uploads/{upload_id}/batch", files=multipart)
    assert response.status_code == 200, response.text
    assert response.json()["rejected"] == []
    return upload_id


def _import(client, project: str, files: dict[str, bytes]) -> dict:
    upload_id = _upload(client, files)
    response = client.post(f"/projects/{project}/imports", json={"upload_id": upload_id, "target_fps": 25.0})
    assert response.status_code == 200, response.text
    return response.json()


def _image_project(client, prefix: str = "Img") -> str:
    name = _unique(prefix)
    made = client.post(
        "/projects", json={"name": name, "setup_type": "Bounding Box", "classes": ["car", "person"]}
    )
    assert made.status_code == 201, made.text
    return name


def _schema(client, project: str) -> dict:
    response = client.get(f"/projects/{project}/schema")
    assert response.status_code == 200, response.text
    return response.json()


def _put_schema(client, project: str, doc: dict, **options):
    return client.put(f"/projects/{project}/schema", json={"document": doc, **options})


def _wait_jobs(client, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        jobs = client.get("/jobs").json()
        if not jobs:
            return
        time.sleep(0.05)
    raise AssertionError("background job did not finish")


def _tool(client, tool_name: str, **arguments):
    response = client.post(f"/agent/tools/{tool_name}", json={"arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------- field engine
def test_new_field_types_and_options():
    choice = AttributeDef.model_validate({"key": "t", "type": "choice", "options": ["a", "b"]})
    assert choice.type == "choice"
    boolean = AttributeDef.model_validate({"key": "b", "type": "boolean"})
    assert boolean.type == "boolean"
    count = parse_field_schema(
        [{"key": "n", "type": "count", "min": 0, "max": 5, "derive": {"task": "ev", "mode": "must_match"}}]
    )[0]
    assert clean_value(count, 3) == 3
    with pytest.raises(ValueError):
        clean_value(count, -1)
    with pytest.raises(ValueError):
        clean_value(count, 1.5)
    rating = AttributeDef.model_validate({"key": "r", "type": "rating", "min": 1, "max": 5})
    assert clean_value(rating, 5) == 5
    with pytest.raises(ValueError):
        clean_value(rating, 6)
    date = AttributeDef.model_validate({"key": "d", "type": "date"})
    assert clean_value(date, "2026-01-02") == "2026-01-02"
    with pytest.raises(ValueError):
        clean_value(date, "2026-13-01")
    moment = AttributeDef.model_validate({"key": "t", "type": "datetime"})
    assert clean_value(moment, "2026-01-02T03:04:05Z").startswith("2026-01-02")
    with pytest.raises(ValueError):
        clean_value(moment, "not a time")
    assert clean_value(moment, "2026-01-02T03:04:05+15:59") == "2026-01-02T03:04:05+15:59"
    for far in ("+16:00", "-20:00"):  # PostgreSQL takes no such offset
        with pytest.raises(ValueError, match="under 16 hours"):
            clean_value(moment, f"2026-01-02T03:04:05{far}")
    text = AttributeDef.model_validate({"key": "code", "type": "text", "pattern": r"[A-Z]{2}\d{2}"})
    assert clean_value(text, "AB12") == "AB12"
    with pytest.raises(ValueError):
        clean_value(text, "ab12")
    with pytest.raises(ValidationError):
        AttributeDef.model_validate({"key": "x", "type": "number", "min": 5, "max": 1})
    with pytest.raises(ValidationError):
        AttributeDef.model_validate({"key": "x", "type": "text", "pattern": "("})
    with pytest.raises(ValidationError):
        AttributeDef.model_validate({"key": "x", "type": "number", "derive": {"task": "ev"}})
    with pytest.raises(ValidationFailed):
        parse_field_schema(
            [{"key": "a", "type": "text"}, {"key": "b", "type": "text", "show_if": {"field": "missing"}}]
        )
    with pytest.raises(ValidationFailed):
        parse_field_schema(
            [
                {"key": "a", "type": "text", "show_if": {"field": "b", "equals": "x"}},
                {"key": "b", "type": "text", "show_if": {"field": "c", "equals": "y"}},
                {"key": "c", "type": "text"},
            ]
        )
    nested = parse_field_schema(
        [
            {"key": "a", "type": "text"},
            {"key": "b", "type": "text", "show_if": {"field": "a", "in": ["x", "y"]}},
        ]
    )
    assert nested[1].show_if is not None and nested[1].show_if.matches("x")


def test_default_from_metadata_fills_missing_values():
    defs = parse_field_schema(
        [
            {"key": "device", "type": "text", "default_from": "meta.device"},
            {"key": "site", "type": "text", "default_from": "meta.missing"},
            {"key": "count", "type": "number", "default": 2},
        ]
    )
    values = normalize_values(defs, {}, meta={"device": "TC52"})
    assert values == {"device": "TC52", "count": 2}
    # An explicit answer wins over the metadata default.
    assert normalize_values(defs, {"device": "X"}, meta={"device": "TC52"})["device"] == "X"
    assert normalize_values(defs, {}, meta={"device": 12}) == {"count": 2}  # wrong type ignored


# ---------------------------------------------------------- schema versioning
def test_schema_versions_and_additive_changes(client):
    project = _image_project(client, "Ver")
    doc = _schema(client, project)
    assert doc["version"] == 1 and [t["key"] for t in doc["tasks"]] == ["box"]
    assert doc["fields"] == []
    doc["fields"] = [{"key": "time_of_day", "type": "choice", "options": ["day", "night"], "required": True}]
    doc["columns"] = [
        {"key": "time_of_day", "name": "Time of day", "source": {"type": "field", "field": "time_of_day"}}
    ]
    result = _put_schema(client, project, doc)
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["applied"] and body["schema_version"] == 2 and body["impact"] == []
    assert body["document"]["columns"][0]["format"] == "choice"
    versions = client.get(f"/projects/{project}/schema/versions").json()
    assert [v["version"] for v in versions] == [1, 2]
    assert versions[-1]["current"] and versions[-1]["fields"] == 1
    old = client.get(f"/projects/{project}/schema", params={"version": 1}).json()
    assert old["fields"] == [] and old["version"] == 1
    # A dry run validates and previews without bumping the version.
    doc["fields"].append({"key": "notes", "type": "text"})
    dry = _put_schema(client, project, doc, dry_run=True).json()
    assert dry["applied"] is False and dry["dry_run"] is True and dry["requires_confirmation"] is False
    assert _schema(client, project)["version"] == 2
    # Invalid documents are refused.
    bad = _schema(client, project)
    bad["fields"].append({"key": "bad", "type": "text", "show_if": {"field": "nope", "equals": "x"}})
    assert _put_schema(client, project, bad).status_code == 400
    missing = client.get(f"/projects/{project}/schema", params={"version": 99})
    assert missing.status_code == 404
    # Too many custom columns in a schema document are refused at validation.
    too_many = _schema(client, project)
    too_many["columns"] = [
        {"key": f"c{i}", "name": f"C{i}", "source": {"type": "meta", "meta": "k"}} for i in range(11)
    ]
    assert _put_schema(client, project, too_many).status_code == 422


def test_destructive_field_changes_need_confirmation_and_archive_or_map(client):
    project = _image_project(client, "Destr")
    _import(client, project, {"a.png": _png(1)})
    doc = _schema(client, project)
    doc["fields"] = [
        {"key": "status", "type": "choice", "options": ["A", "B", "C"], "required": True},
        {"key": "score", "type": "number"},
    ]
    assert _put_schema(client, project, doc).status_code == 200
    image_id = client.get(f"/projects/{project}/images").json()[0]["id"]
    saved = client.put(
        f"/projects/{project}/items/{image_id}/response",
        json={"values": {"status": "B", "score": 4}},
    )
    assert saved.status_code == 200, saved.text

    # Removing an option: 409 with counts, dry_run previews, nothing changes.
    doc = _schema(client, project)
    doc["fields"][0]["options"] = ["A", "C"]
    conflict = _put_schema(client, project, doc)
    assert conflict.status_code == 409, conflict.text
    impact = conflict.json()["context"]["impact"]
    assert [(i["kind"], i["field"], i["option"], i["affected"]) for i in impact] == [
        ("option_removed", "status", "B", 1)
    ]
    preview = _put_schema(client, project, doc, dry_run=True)
    assert preview.status_code == 200 and preview.json()["requires_confirmation"] is True
    assert _schema(client, project)["version"] == 2

    # archive keeps the stored value; the schema no longer offers the option.
    archived = _put_schema(client, project, doc, confirm=True, strategy="archive")
    assert archived.status_code == 200, archived.text
    assert archived.json()["schema_version"] == 3
    response = client.get(f"/projects/{project}/items/{image_id}/response").json()
    assert response["values"]["status"] == "B"
    assert any(issue["severity"] == "blocking" for issue in response["validation"])

    # Retyping a field is destructive too; map keeps a value that fits the new type.
    doc = _schema(client, project)
    doc["fields"][0] = {"key": "status", "type": "text"}
    conflict = _put_schema(client, project, doc)
    assert conflict.status_code == 409
    assert any(i["kind"] == "field_retyped" for i in conflict.json()["context"]["impact"])
    retyped = _put_schema(client, project, doc, confirm=True, strategy="map")
    assert retyped.status_code == 200
    assert client.get(f"/projects/{project}/items/{image_id}/response").json()["values"]["status"] == "B"

    # Removing a field with data: map drops the value (archive leaves it).
    doc = _schema(client, project)
    doc["fields"] = [f for f in doc["fields"] if f["key"] != "score"]
    conflict = _put_schema(client, project, doc)
    assert conflict.status_code == 409
    assert conflict.json()["context"]["impact"][0]["kind"] == "field_removed"
    assert conflict.json()["context"]["impact"][0]["affected"] == 1
    mapped = _put_schema(client, project, doc, confirm=True, strategy="map")
    assert mapped.status_code == 200
    response = client.get(f"/projects/{project}/items/{image_id}/response").json()
    assert "score" not in response["values"] and response["values"]["status"] == "B"


def test_destructive_task_and_class_changes_archive_or_map(client):
    project = _image_project(client, "Tasks")
    _import(client, project, {"a.png": _png(2)})
    added = client.post(
        f"/projects/{project}/tasks", json={"key": "signs", "type": "classification", "classes": ["stop"]}
    )
    assert added.status_code == 201, added.text
    file = f"/projects/{project}/images/a.png/annotations"
    client.put(file, params={"task": "signs"}, json={"annotations": [{"label": "stop"}]})
    doc = _schema(client, project)
    doc["tasks"] = [t for t in doc["tasks"] if t["key"] != "signs"]
    conflict = _put_schema(client, project, doc)
    assert conflict.status_code == 409
    removed = conflict.json()["context"]["impact"]
    assert any(i["kind"] == "task_removed" and i["task"] == "signs" and i["affected"] == 1 for i in removed)
    archived = _put_schema(client, project, doc, confirm=True, strategy="archive")
    assert archived.status_code == 200
    assert client.get(f"/projects/{project}/tasks", params={"archived": True}).json()[-1]["archived"] is True
    # Archive kept the annotation on the archived task's row.
    from sqlalchemy import select

    from visiofirm.db.engine import connection
    from visiofirm.db.tables import annotation, image, project_task
    from visiofirm.db.tables import project as project_table

    with connection() as conn:
        project_id = conn.execute(
            select(project_table.c.id).where(project_table.c.folder == project)
        ).scalar_one()
        rows = conn.execute(
            annotation.select().where(
                annotation.c.label == "stop",
                annotation.c.image_id.in_(select(image.c.id).where(image.c.project_id == project_id)),
            )
        ).all()
    assert len(rows) == 1

    # Re-add the task, then retype it: 409, map deletes its annotations.
    added = client.post(
        f"/projects/{project}/tasks", json={"key": "signs", "type": "classification", "classes": ["stop"]}
    )
    assert added.status_code == 201, added.text
    client.put(file, params={"task": "signs"}, json={"annotations": [{"label": "stop"}]})
    doc = _schema(client, project)
    for task in doc["tasks"]:
        if task["key"] == "signs":
            task["type"] = "box"
    conflict = _put_schema(client, project, doc)
    assert conflict.status_code == 409
    assert any(i["kind"] == "task_retyped" for i in conflict.json()["context"]["impact"])
    mapped = _put_schema(client, project, doc, confirm=True, strategy="map")
    assert mapped.status_code == 200, mapped.text
    assert client.get(f"/projects/{project}/tasks").json()[-1]["type"] == "box"
    # Map removed the retyped task's annotations; the earlier archived task keeps its work.
    live = client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"]
    assert [a for a in live if a["label"] == "stop"] == []
    with connection() as conn:
        live_id = conn.execute(
            select(project_task.c.id).where(
                project_task.c.project_id == project_id, project_task.c.key == "signs"
            )
        ).scalar_one()
        rows = conn.execute(
            annotation.select().where(
                annotation.c.label == "stop",
                annotation.c.image_id.in_(select(image.c.id).where(image.c.project_id == project_id)),
            )
        ).all()
    assert all(row.task_id != live_id for row in rows)

    # Removing a class with data previews and maps.
    client.put(
        file, params={"task": "signs"}, json={"annotations": [{"label": "stop", "bbox": [1, 1, 4, 4]}]}
    )
    doc = _schema(client, project)
    for task in doc["tasks"]:
        if task["key"] == "signs":
            task["classes"] = []
    conflict = _put_schema(client, project, doc)
    assert conflict.status_code == 409
    assert any(i["kind"] == "class_removed" for i in conflict.json()["context"]["impact"])
    done = _put_schema(client, project, doc, confirm=True, strategy="map")
    assert done.status_code == 200
    assert client.get(f"/projects/{project}/classes", params={"task": "signs"}).json() == []


# ------------------------------------------------------- responses and metadata
def test_item_response_validation_etag_defaults_and_annotation_sets(client):
    project = _image_project(client, "Resp")
    _import(client, project, {"a.png": _png(3)})
    doc = _schema(client, project)
    doc["fields"] = [
        {"key": "time_of_day", "type": "choice", "options": ["day", "dusk", "night"], "required": True},
        {"key": "rating", "type": "rating", "min": 1, "max": 5},
        {"key": "device", "type": "text", "default_from": "meta.device"},
        {"key": "note", "type": "text", "show_if": {"field": "time_of_day", "equals": "night"}},
        {"key": "when", "type": "date"},
        {"key": "tags", "type": "multi", "options": ["a", "b"]},
    ]
    assert _put_schema(client, project, doc).status_code == 200
    image_id = client.get(f"/projects/{project}/images").json()[0]["id"]
    client.patch(f"/projects/{project}/items/{image_id}/meta", json={"meta": {"device": "TC52"}})

    bad = client.post(f"/projects/{project}/items/{image_id}/response:validate", json={"values": {}})
    assert bad.status_code == 200, bad.text
    issues = bad.json()["issues"]
    assert bad.json()["valid"] is False and any(
        i["code"] == "required" and i["field"] == "time_of_day" for i in issues
    )
    invalid = client.post(
        f"/projects/{project}/items/{image_id}/response:validate",
        json={"values": {"time_of_day": "noon", "rating": 9}},
    ).json()
    assert invalid["valid"] is False and {i["field"] for i in invalid["issues"]} >= {"time_of_day", "rating"}

    # A blocking issue refuses a save; a draft saves and downgrades it to a warning.
    refused = client.put(f"/projects/{project}/items/{image_id}/response", json={"values": {}})
    assert refused.status_code == 400 and refused.json()["context"]["issues"]
    draft = client.put(
        f"/projects/{project}/items/{image_id}/response", params={"draft": True}, json={"values": {}}
    )
    assert draft.status_code == 200, draft.text
    assert draft.json()["validation"][0]["severity"] == "warning"

    saved = client.put(
        f"/projects/{project}/items/{image_id}/response",
        json={"values": {"time_of_day": "night", "rating": 4, "when": "2026-01-02", "tags": ["a", "b", "a"]}},
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["values"]["device"] == "TC52" and body["values"]["tags"] == ["a", "b"]
    assert body["meta"] == {"device": "TC52"}
    etag = saved.headers["etag"]
    assert client.get(f"/projects/{project}/items/{image_id}/response").headers["etag"] == etag
    stale = client.put(
        f"/projects/{project}/items/{image_id}/response",
        headers={"If-Match": '"stale"'},
        json={"values": {"time_of_day": "day"}},
    )
    assert stale.status_code == 412
    updated = client.put(
        f"/projects/{project}/items/{image_id}/response",
        headers={"If-Match": etag},
        json={"values": {"time_of_day": "day"}},
    )
    assert updated.status_code == 200 and updated.json()["values"]["time_of_day"] == "day"
    assert updated.json()["values"]["device"] == "TC52"

    # A person's own annotation set has its own response; the final one is set=0.
    made_set = client.post(f"/projects/{project}/images/a.png/sets", json={"start": "blank"})
    assert made_set.status_code == 201, made_set.text
    set_id = made_set.json()["id"]
    own = client.put(
        f"/projects/{project}/items/{image_id}/response",
        params={"set": set_id},
        json={"values": {"time_of_day": "dusk"}},
    )
    assert own.status_code == 200 and own.json()["set_id"] == set_id
    assert own.json()["values"]["time_of_day"] == "dusk"
    assert (
        client.get(f"/projects/{project}/items/{image_id}/response").json()["values"]["time_of_day"] == "day"
    )
    wrong = client.put(
        f"/projects/{project}/items/{image_id}/response", params={"set": 99999}, json={"values": {}}
    )
    assert wrong.status_code in (404, 400)


def test_item_metadata_patch_bulk_and_upload_sidecars(client):
    project = _image_project(client, "Meta")
    sidecar = {"a.png": {"device": "cam-1", "site": "north"}, "b.png": {"device": "cam-2"}}
    _import(
        client,
        project,
        {"a.png": _png(4), "b.png": _png(5), "metadata.json": json.dumps(sidecar).encode()},
    )
    images = {row["filename"]: row["id"] for row in client.get(f"/projects/{project}/images").json()}
    a_id, b_id = images["a.png"], images["b.png"]
    assert client.get(f"/projects/{project}/items/{a_id}/response").json()["meta"] == sidecar["a.png"]
    assert client.get(f"/projects/{project}/items/{b_id}/response").json()["meta"] == sidecar["b.png"]

    # Patch merges, null removes, replace replaces.
    patched = client.patch(
        f"/projects/{project}/items/{a_id}/meta", json={"meta": {"shift": "morning", "site": None}}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["meta"] == {"device": "cam-1", "shift": "morning"}
    replaced = client.patch(
        f"/projects/{project}/items/{a_id}/meta", json={"meta": {"site": "south"}, "replace": True}
    )
    assert replaced.json()["meta"] == {"site": "south"}

    # Bulk by filename.
    applied = client.post(
        f"/projects/{project}/items/meta",
        json={"items": [{"filename": "b.png", "meta": {"device": "cam-9"}}], "merge": True},
    )
    assert applied.status_code == 200 and applied.json()["updated"] == 1
    assert client.get(f"/projects/{project}/items/{b_id}/response").json()["meta"] == {"device": "cam-9"}
    missing = client.post(
        f"/projects/{project}/items/meta", json={"items": [{"filename": "nope.png", "meta": {}}]}
    )
    assert missing.json()["missing"] == ["nope.png"]

    # CSV sidecar on another upload.
    other = _image_project(client, "MetaCsv")
    csv_data = "filename,device,shift\nc.png,CAM7,night\n"
    _import(client, other, {"c.png": _png(6), "metadata.csv": csv_data.encode()})
    image_id = client.get(f"/projects/{other}/images").json()[0]["id"]
    meta = client.get(f"/projects/{other}/items/{image_id}/response").json()["meta"]
    assert meta == {"device": "CAM7", "shift": "night"}


# ------------------------------------------------------------ timeline events
def test_video_timeline_events_segments_validation_and_columns(client, tmp_path):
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

    _import(
        client,
        project,
        {
            "pick_0412.mp4": _video_bytes(tmp_path),
            "metadata.json": json.dumps({"pick_0412.mp4": {"device": "TC52"}}).encode(),
        },
    )
    video_id = client.get(f"/projects/{project}/videos").json()[0]["id"]
    initial = client.get(f"/projects/{project}/items/{video_id}/response").json()
    assert initial["meta"] == {"device": "TC52"} and initial["events"] == [] and initial["segments"] == []
    # The Device column takes the metadata default before any answer is saved.
    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services.columns import values_for_videos

    repo = ProjectRepository.open(project_root(project))
    assert values_for_videos(repo, [video_id], ["device"])[video_id]["device"].text == "TC52"

    events = [
        {"label": "case_placed", "frame": 31, "values": {"size": "M", "hand": "left"}},
        {"label": "case_placed", "frame": 72, "values": {"size": "M", "hand": "right"}},
        {"label": "case_placed", "frame": 103, "values": {"size": "L", "hand": "both"}},
    ]
    segments = [{"label": "hands_occluded", "frame": 80, "end_frame": 98}]
    # A count that does not match the events is blocking for must_match.
    mismatch = client.put(
        f"/projects/{project}/items/{video_id}/response",
        json={
            "values": {"pick_status": "P", "cases_placed": 2, "packs_on_screen": 7},
            "events": events,
            "segments": segments,
        },
    )
    assert mismatch.status_code == 400
    assert any(i["code"] == "count_mismatch" for i in mismatch.json()["context"]["issues"])
    draft = client.put(
        f"/projects/{project}/items/{video_id}/response",
        params={"draft": True},
        json={
            "values": {"pick_status": "P", "cases_placed": 2, "packs_on_screen": 7},
            "events": events,
            "segments": segments,
        },
    )
    assert draft.status_code == 200
    assert any(
        i["code"] == "count_mismatch" and i["severity"] == "warning" for i in draft.json()["validation"]
    )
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

    saved = client.put(
        f"/projects/{project}/items/{video_id}/response",
        json={
            "values": {"pick_status": "P", "cases_placed": 3, "packs_on_screen": 7},
            "events": events,
            "segments": segments,
        },
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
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
    etag = body["etag"]

    # Columns materialised in the same save.
    from visiofirm.services.columns import values_for_videos

    stored = values_for_videos(repo, [video_id], ["cases_placed", "device"])[video_id]
    assert stored["cases_placed"].num == 3 and stored["cases_placed"].text == "3"
    assert stored["device"].text == "TC52"

    # Timeline items count as work: the task cannot be removed without archiving.
    from visiofirm.errors import Conflict
    from visiofirm.services import annotation_tasks

    assert repo.task_usage("case_placed")["timeline_items"] == 3
    with pytest.raises(Conflict):
        annotation_tasks.remove_task(repo, "case_placed")
    assert repo.class_usage("case_placed")["annotations"] >= 3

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


# ------------------------------------------------------------- custom columns
def test_custom_column_sources_materialise_sort_filter_and_recompute_job(client):
    name = _unique("Cols")
    made = client.post(
        "/projects",
        json={
            "name": name,
            "setup_type": "Multi-task",
            "tasks": [
                {"key": "objects", "type": "box", "classes": ["car", "person"]},
                {"key": "signs", "type": "text_region", "classes": ["sign"]},
                {"key": "weather", "type": "classification", "classes": ["sunny", "rain"]},
            ],
        },
    )
    assert made.status_code == 201, made.text
    project = made.json()["name"]
    doc = _schema(client, project)
    for task in doc["tasks"]:
        if task["key"] == "objects":
            for cls in task["classes"]:
                cls["attributes"] = [{"key": "occluded", "type": "bool"}]
    doc["fields"] = [
        {"key": "time_of_day", "type": "choice", "options": ["day", "dusk", "night"]},
        {"key": "count_note", "type": "number"},
    ]
    assert _put_schema(client, project, doc).status_code == 200

    files = {f"i{i}.png": _png(i) for i in range(4)}
    files["metadata.json"] = json.dumps(
        {f"i{i}.png": {"camera": f"cam-{i % 2}", "site": "A" if i < 2 else "B"} for i in range(4)}
    ).encode()
    _import(client, project, files)
    images = sorted(client.get(f"/projects/{project}/images").json(), key=lambda row: row["filename"])
    ids = [row["id"] for row in images]

    # Objects in the box task and OCR regions.
    for index, image in enumerate(images):
        objects = []
        for j in range(index + 1):
            objects.append(
                {
                    "label": "person" if j % 2 == 0 else "car",
                    "bbox": [1 + j * 4, 1 + j * 4, 10, 10],
                    "attributes": {"occluded": j == 0},
                }
            )
        client.put(
            f"/projects/{project}/images/{image['filename']}/annotations",
            params={"task": "objects"},
            json={"annotations": objects},
        )
        client.put(
            f"/projects/{project}/images/{image['filename']}/annotations",
            params={"task": "signs"},
            json={
                "annotations": [
                    {"label": "sign", "bbox": [2, 2, 8, 8], "text": "STOP" if index % 2 == 0 else ""},
                    {"label": "sign", "bbox": [12, 2, 8, 8], "text": "YIELD"},
                ]
            },
        )
    # Predictions on the first image.
    client.put(
        f"/projects/{project}/images/{images[0]['filename']}/predictions",
        json={
            "predictions": [
                {"label": "car", "bbox": [1, 1, 5, 5], "confidence": 0.8, "task": "objects"},
                {"label": "rain", "task": "weather", "confidence": 0.6},
            ]
        },
    )
    # Item responses.
    statuses = ["day", "dusk", "night", "day"]
    for index, image in enumerate(images):
        saved = client.put(
            f"/projects/{project}/items/{image['id']}/response",
            params={"draft": True},
            json={"values": {"time_of_day": statuses[index], "count_note": index + 1}},
        )
        assert saved.status_code == 200, saved.text

    columns = [
        Column.field("Time of day", "time_of_day"),
        Column.meta("Camera", "camera"),
        Column.count("Pedestrians", task="objects", cls="person"),
        Column.aggregate("Mean occluded", task="objects", cls="person", field="occluded", op="ratio"),
        Column.aggregate("Signs read", task="signs", op="text_ratio"),
        Column.aggregate("Text regions", task="signs", op="text_count"),
        Column.prediction("Max conf", task="objects", stat="max_confidence"),
        Column.agreement("Agreement · objects", task="objects"),
        Column.field("Count note", "count_note"),
        Column.meta("Site", "site"),
    ]
    for column in columns:
        response = client.post(
            f"/projects/{project}/columns",
            json=column.model_dump(mode="json", exclude_none=True),
        )
        assert response.status_code == 201, response.text
    extra = client.post(
        f"/projects/{project}/columns",
        json={"name": "Eleventh", "source": {"type": "meta", "meta": "site"}},
    )
    assert extra.status_code == 422
    _wait_jobs(client)

    page = client.get(
        f"/projects/{project}/images/page",
        params={"columns": "pedestrians,mean_occluded,signs_read,text_regions,max_conf,camera,count_note"},
    )
    assert page.status_code == 200, page.text
    rows = {item["id"]: item["columns"] for item in page.json()["items"]}
    assert rows[ids[3]]["pedestrians"]["num"] == 2  # 3 objects, positions 0 and 2 are person
    assert rows[ids[3]]["mean_occluded"]["text"] == "1 / 2"
    assert rows[ids[0]]["signs_read"]["text"] == "2 / 2"
    assert rows[ids[1]]["signs_read"]["text"] == "1 / 2"
    assert rows[ids[2]]["text_regions"]["num"] == 2
    assert rows[ids[0]]["max_conf"]["num"] == pytest.approx(0.8)
    assert rows[ids[2]]["max_conf"]["num"] is None
    assert rows[ids[3]]["camera"]["text"] == "cam-1"
    assert rows[ids[3]]["count_note"]["num"] == 4

    # Numeric range filter, choice filter with a list, text contains.
    filtered = client.get(
        f"/projects/{project}/images/page",
        params=[("filter", "col.pedestrians__gte=2"), ("filter", "col.time_of_day=dusk,night")],
    )
    assert filtered.status_code == 200, filtered.text
    assert [item["id"] for item in filtered.json()["items"]] == [ids[2]]
    counts = client.get(
        f"/projects/{project}/images/counts",
        params={"filter": "col.pedestrians__gte=2"},
    ).json()
    assert counts["matching"] == 2
    contains = client.get(
        f"/projects/{project}/images/page", params={"filter": "col.camera__contains=cam-1"}
    ).json()
    assert {item["id"] for item in contains["items"]} == {ids[1], ids[3]}
    ne = client.get(f"/projects/{project}/images/page", params={"filter": "col.time_of_day__ne=day"}).json()
    assert {item["id"] for item in ne["items"]} == {ids[1], ids[2]}

    # Sort ascending/descending with cursor paging and nulls last.
    asc = client.get(
        f"/projects/{project}/images/page",
        params={"sort": "col:count_note", "limit": 2, "columns": "count_note"},
    ).json()
    assert [i["columns"]["count_note"]["num"] for i in asc["items"]] == [1, 2]
    nxt = client.get(
        f"/projects/{project}/images/page",
        params={"sort": "col:count_note", "limit": 2, "after": asc["next_cursor"], "columns": "count_note"},
    ).json()
    assert [i["columns"]["count_note"]["num"] for i in nxt["items"]] == [3, 4]
    desc = client.get(
        f"/projects/{project}/images/page",
        params={"sort": "-col:pedestrians", "columns": "pedestrians"},
    ).json()
    assert [i["id"] for i in desc["items"]] == [ids[2], ids[3], ids[0], ids[1]]
    nulls = client.get(
        f"/projects/{project}/images/page",
        params={"sort": "col:max_conf", "columns": "max_conf"},
    ).json()
    assert nulls["items"][0]["id"] == ids[0]
    assert nulls["items"][-1]["columns"]["max_conf"]["num"] is None

    # Definition change recomputes in a background job.
    patched = client.patch(
        f"/projects/{project}/columns/mean_occluded",
        json={"source": {"type": "count", "task": "objects", "cls": "car"}},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["key"] == "mean_occluded"
    job_id = patched.headers.get("x-job-id")
    assert job_id
    _wait_jobs(client)
    changed = client.get(f"/projects/{project}/images/page", params={"columns": "mean_occluded"}).json()[
        "items"
    ]
    by_id = {i["id"]: i["columns"]["mean_occluded"]["num"] for i in changed}
    assert by_id[ids[3]] == 2  # two cars among four objects

    # Disable filtering/sorting flags and delete.
    flipped = client.patch(
        f"/projects/{project}/columns/pedestrians", json={"sortable": False, "filterable": False}
    )
    assert flipped.status_code == 200
    assert (
        client.get(f"/projects/{project}/images/page", params={"sort": "col:pedestrians"}).status_code == 400
    )
    assert (
        client.get(
            f"/projects/{project}/images/page", params={"filter": "col.pedestrians__gte=1"}
        ).status_code
        == 400
    )
    assert client.delete(f"/projects/{project}/columns/site").status_code == 204
    assert client.delete(f"/projects/{project}/columns/site").status_code == 404
    assert client.get(f"/projects/{project}/columns").status_code == 200


def test_agreement_columns_from_annotation_sets(client):
    project = _image_project(client, "Agree")
    _import(client, project, {"a.png": _png(7)})
    doc = _schema(client, project)
    doc["fields"] = [
        {"key": "status", "type": "choice", "options": ["ok", "bad"]},
        {"key": "score", "type": "number", "tolerance": 1},
        {"key": "note", "type": "text"},
    ]
    assert _put_schema(client, project, doc).status_code == 200
    image = client.get(f"/projects/{project}/images").json()[0]
    image_id, filename = image["id"], image["filename"]
    # Final annotation and response.
    client.put(
        f"/projects/{project}/images/{filename}/annotations",
        json={
            "annotations": [
                {"label": "car", "bbox": [1, 1, 10, 10]},
                {"label": "person", "bbox": [20, 20, 8, 8]},
            ]
        },
    )
    client.put(
        f"/projects/{project}/items/{image_id}/response",
        json={"values": {"status": "ok", "score": 5, "note": "hello"}},
    )
    # The final pass is used as the second participant when fewer than two sets were submitted.
    set1 = client.post(f"/projects/{project}/images/{filename}/sets", json={"start": "blank"}).json()["id"]
    client.put(
        f"/projects/{project}/sets/{set1}/annotations",
        json={"annotations": [{"label": "car", "bbox": [2, 2, 10, 10]}], "submit": True},
    )
    client.put(
        f"/projects/{project}/items/{image_id}/response",
        params={"set": set1, "draft": True},
        json={"values": {"status": "ok", "score": 5.5, "note": "hallo"}},
    )
    # Create columns and wait for recompute.
    client.post(
        f"/projects/{project}/columns",
        json={"name": "Task agreement", "source": {"type": "agreement", "task": "box"}},
    )
    client.post(
        f"/projects/{project}/columns",
        json={"name": "Field agreement", "source": {"type": "agreement", "field": "status"}},
    )
    _wait_jobs(client)
    page = client.get(
        f"/projects/{project}/images/page", params={"columns": "task_agreement,field_agreement"}
    ).json()
    cols = page["items"][0]["columns"]
    assert cols["task_agreement"]["num"] is not None
    assert cols["field_agreement"]["num"] == 1.0


# ------------------------------------------------------------- field agreement
def test_field_agreement_per_type_and_weights():
    defs = parse_field_schema(
        [
            {"key": "choice", "type": "select", "options": ["a", "b"]},
            {"key": "multi", "type": "multi", "options": ["x", "y", "z"]},
            {"key": "num", "type": "number", "tolerance": 1},
            {"key": "rating", "type": "rating"},
            {"key": "text", "type": "text"},
            {"key": "date", "type": "date", "tolerance": 2},
        ]
    )
    by_key = {d.key: d for d in defs}
    assert field_score(by_key["choice"], "a", "a") == 1.0
    assert field_score(by_key["choice"], "a", "b") == 0.0
    assert field_score(by_key["multi"], ["x", "y"], ["y", "z"]) == pytest.approx(1 / 3)
    assert field_score(by_key["multi"], [], []) == 1.0
    assert field_score(by_key["num"], 10, 11) == 1.0
    assert field_score(by_key["num"], 10, 11.5) == 0.0
    assert field_score(by_key["rating"], 3, 4) == 1.0
    assert field_score(by_key["rating"], 3, 5) == 0.0
    assert field_score(by_key["text"], "hello", "hello") == 1.0
    assert field_score(by_key["text"], "hello", "hallo") == pytest.approx(0.8)
    assert field_score(by_key["date"], "2026-01-01", "2026-01-03") == 1.0
    assert field_score(by_key["date"], "2026-01-01", "2026-01-04") == 0.0

    values = {
        "final": {
            "choice": "a",
            "multi": ["x"],
            "num": 10,
            "rating": 3,
            "text": "hello",
            "date": "2026-01-01",
        },
        "set:1": {
            "choice": "a",
            "multi": ["x", "y"],
            "num": 11,
            "rating": 5,
            "text": "hallo",
            "date": "2026-01-02",
        },
    }
    table = compare_fields(defs, values, {"text": 2.0})
    scores = {row.field: row.agreement for row in table}
    assert scores["choice"] == 1.0 and scores["num"] == 1.0 and scores["rating"] == 0.0
    assert scores["multi"] == 0.5 and scores["text"] == pytest.approx(0.8)
    overall = weighted_overall(scores, defs, {"text": 2.0})
    assert overall is not None


def test_event_and_segment_agreement_by_time():
    left_events = [
        {"task": "e", "label": "case", "frame": 25, "values": {"size": "M"}},
        {"task": "e", "label": "case", "frame": 100, "values": {"size": "L"}},
    ]
    right_events = [
        {"task": "e", "label": "case", "frame": 27, "values": {"size": "M"}},
        {"task": "e", "label": "case", "frame": 160, "values": {"size": "L"}},
    ]
    # 25 fps, 0.5 s tolerance = 12.5 frames: 25 vs 27 matches, 100 vs 160 does not.
    assert event_agreement(left_events, right_events, fps=25.0) == pytest.approx(2 / 4)
    assert event_agreement([], []) == 1.0
    # A different label within tolerance is matched but not agreed.
    other = [{"task": "e", "label": "other", "frame": 25, "values": {}}]
    assert event_agreement(left_events[:1], other, fps=25.0) == 0.0

    left_segments = [
        {"task": "s", "label": "hands", "frame": 0, "end_frame": 100, "values": {}},
        {"task": "s", "label": "hands", "frame": 200, "end_frame": 300, "values": {}},
    ]
    right_segments = [
        {"task": "s", "label": "hands", "frame": 50, "end_frame": 150, "values": {}},
        {"task": "s", "label": "hands", "frame": 500, "end_frame": 520, "values": {}},
    ]
    # First pair temporal IoU = 50/150 = 1/3 (< 0.5, no match); second unmatched.
    assert segment_agreement(left_segments, right_segments) == 0.0
    near = [{"task": "s", "label": "hands", "frame": 10, "end_frame": 100, "values": {}}]
    assert segment_agreement(left_segments[:1], near) > 0.5


def test_compare_returns_field_table_and_task_agreement(client):
    project = _image_project(client, "Cmp")
    _import(client, project, {"a.png": _png(8), "b.png": _png(9)})
    doc = _schema(client, project)
    doc["fields"] = [
        {"key": "status", "type": "choice", "options": ["ok", "bad"]},
        {"key": "note", "type": "text"},
    ]
    doc["field_weights"] = {"note": 2.0}
    assert _put_schema(client, project, doc).status_code == 200
    image = client.get(f"/projects/{project}/images", params={"limit": 10}).json()[0]
    filename = image["filename"]
    image_id = image["id"]
    client.put(
        f"/projects/{project}/images/{filename}/annotations",
        json={"annotations": [{"label": "car", "bbox": [1, 1, 10, 10]}]},
    )
    client.put(
        f"/projects/{project}/items/{image_id}/response", json={"values": {"status": "ok", "note": "hello"}}
    )
    set_id = client.post(f"/projects/{project}/images/{filename}/sets", json={"start": "blank"}).json()["id"]
    client.put(
        f"/projects/{project}/sets/{set_id}/annotations",
        json={"annotations": [{"label": "car", "bbox": [1, 1, 10, 10]}], "submit": True},
    )
    client.put(
        f"/projects/{project}/items/{image_id}/response",
        params={"set": set_id, "draft": True},
        json={"values": {"status": "bad", "note": "hallo"}},
    )
    compared = client.get(f"/projects/{project}/images/{filename}/compare").json()
    assert compared["agreement"] == 1.0
    fields = {row["field"]: row for row in compared["fields"]}
    assert fields["status"]["agreement"] == 0.0 and fields["status"]["weight"] == 1.0
    assert fields["note"]["weight"] == 2.0 and fields["note"]["agreement"] == pytest.approx(0.8)
    assert (
        fields["status"]["values"]["final"] == "ok" and fields["status"]["values"][f"set:{set_id}"] == "bad"
    )
    assert [t["task"] for t in compared["tasks"]] == ["box"]
    assert compared["tasks"][0]["agreement"] == 1.0 and compared["tasks"][0]["metric"] == "iou"


# ------------------------------------------------------------------- templates
def test_templates_gallery_and_create_projects(client):
    listed = client.get("/templates")
    assert listed.status_code == 200
    keys = [row["key"] for row in listed.json()]
    assert keys[:5] == [
        "driving_scenes",
        "retail_shelf_audit",
        "medical_study",
        "street_multimodal",
        "count_video_events",
    ]
    assert all(row["builtin"] for row in listed.json()[:5])
    assert client.get("/templates/nope").status_code == 404
    assert client.delete("/templates/driving_scenes").status_code == 409

    for key in keys[:5]:
        name = _unique(f"T_{key[:6]}_")
        made = client.post("/projects", json={"name": name, "template": key})
        assert made.status_code == 201, made.text
        doc = _schema(client, made.json()["name"])
        assert len(doc["tasks"]) == len(BUILTIN_BY_KEY[key].document.tasks)
        assert len(doc["fields"]) == len(BUILTIN_BY_KEY[key].document.fields)
        assert len(doc["columns"]) == len(BUILTIN_BY_KEY[key].document.columns)
        assert doc["media"] == BUILTIN_BY_KEY[key].media

    # The pack-picks worked example is the video template.
    pack = BUILTIN_BY_KEY["count_video_events"].document
    assert pack.media == "video"
    assert {f.key: f.type for f in pack.fields} == {
        "pick_status": "choice",
        "cases_placed": "count",
        "packs_on_screen": "number",
        "device": "text",
    }
    assert pack.fields[1].derive is not None and pack.fields[1].derive.mode == "must_match"
    assert pack.fields[3].default_from == "meta.device"
    assert [c.key for c in pack.columns] == ["cases_placed", "device"]
    # Validation errors for unknown templates or mismatched media.
    assert client.post("/projects", json={"name": _unique("Bad_"), "template": "nope"}).status_code == 404
    mismatch = client.post(
        "/projects",
        json={"name": _unique("Mis_"), "template": "driving_scenes", "setup_type": "Video Detection"},
    )
    assert mismatch.status_code == 400

    # Save a project as a template, list it, create from it, delete it.
    source = client.post("/projects", json={"name": _unique("Src_"), "template": "medical_study"}).json()[
        "name"
    ]
    saved = client.post(
        "/templates",
        json={"name": f"My study {uuid.uuid4().hex[:4]}", "description": "copied", "project": source},
    )
    assert saved.status_code == 201, saved.text
    custom_key = saved.json()["key"]
    assert saved.json()["builtin"] is False
    assert custom_key in [row["key"] for row in client.get("/templates").json()]
    copy_name = _unique("Copy_")
    copied = client.post("/projects", json={"name": copy_name, "template": custom_key})
    assert copied.status_code == 201, copied.text
    assert len(_schema(client, copy_name)["fields"]) == len(_schema(client, source)["fields"])
    assert client.delete(f"/templates/{custom_key}").status_code == 204
    assert client.get(f"/templates/{custom_key}").status_code == 404
    # Saving from a document.
    document = BUILTIN_BY_KEY["driving_scenes"].document.model_dump(mode="json", exclude_none=True)
    made_doc = client.post("/templates", json={"name": "Document template", "document": document})
    assert made_doc.status_code == 201, made_doc.text
    assert client.delete(f"/templates/{made_doc.json()['key']}").status_code == 204


# --------------------------------------------------------------- unified export
def test_unified_export_carries_fields_columns_metadata_timeline_tasks_and_columns(client, tmp_path):
    project = _unique("ExpImg")
    made = client.post("/projects", json={"name": project, "template": "driving_scenes"})
    project = made.json()["name"]
    _import(
        client,
        project,
        {"a.png": _png(10), "metadata.json": json.dumps({"a.png": {"camera": "dash-07"}}).encode()},
    )
    image = client.get(f"/projects/{project}/images").json()[0]
    client.put(
        f"/projects/{project}/images/{image['filename']}/annotations",
        json={"annotations": [{"label": "person", "bbox": [1, 1, 8, 8], "attributes": {"occluded": False}}]},
    )
    client.put(
        f"/projects/{project}/items/{image['id']}/response",
        json={"values": {"time_of_day": "dusk", "road_type": "urban"}},
    )
    client.post(
        f"/projects/{project}/columns",
        json={"name": "Camera", "source": {"type": "meta", "meta": "camera"}},
    )
    _wait_jobs(client)
    exported = client.post(f"/projects/{project}/exports", json={"format": "VISIOFIRM_JSONL"})
    assert exported.status_code == 200, exported.text
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        names = archive.namelist()
        assert "visiofirm.jsonl" in names and "tasks.json" in names and "project.json" in names
        manifest = json.loads(archive.read("tasks.json"))
        assert [t["key"] for t in manifest] == ["vehicles"]
        record = json.loads(archive.read("visiofirm.jsonl").decode().splitlines()[0])
    assert record["item"] == "a.png"
    assert record["fields"] == {"time_of_day": "dusk", "road_type": "urban"}
    assert record["meta"] == {"camera": "dash-07"}
    assert record["columns"]["time_of_day"] == {"num": None, "text": "dusk"}
    assert record["columns"]["pedestrians"] == {"num": 1.0, "text": "1"}
    assert record["objects"][0]["attributes"] == {"occluded": False}

    # Parquet through the optional extra, when installed.
    try:
        import pyarrow.parquet as pq
    except ImportError:
        refused = client.post(f"/projects/{project}/exports", json={"format": "VISIOFIRM_PARQUET"})
        assert refused.status_code == 400 and "visiofirm[parquet]" in refused.json()["detail"]
    else:
        parquet = client.post(f"/projects/{project}/exports", json={"format": "VISIOFIRM_PARQUET"})
        assert parquet.status_code == 200, parquet.text
        with zipfile.ZipFile(io.BytesIO(parquet.content)) as archive:
            table = pq.read_table(io.BytesIO(archive.read("visiofirm.parquet")))
        assert table.num_rows == 1
        assert table.column("fields").to_pylist()[0] == {"time_of_day": "dusk", "road_type": "urban"}

    # Video unified export: one record per video, with timeline and columns.
    vproject = _unique("ExpVid")
    made = client.post("/projects", json={"name": vproject, "template": "count_video_events"}).json()["name"]
    _import(
        client,
        vproject,
        {
            "pick_0412.mp4": _video_bytes(tmp_path),
            "metadata.json": json.dumps({"pick_0412.mp4": {"device": "TC52"}}).encode(),
        },
    )
    video_id = client.get(f"/projects/{vproject}/videos").json()[0]["id"]
    client.put(
        f"/projects/{vproject}/items/{video_id}/response",
        json={
            "values": {"pick_status": "P", "cases_placed": 1, "packs_on_screen": 7},
            "events": [{"label": "case_placed", "frame": 31, "values": {"size": "M", "hand": "left"}}],
            "segments": [{"label": "hands_occluded", "frame": 80, "end_frame": 98}],
        },
    )
    exported = client.post(f"/projects/{vproject}/exports", json={"format": "VISIOFIRM_JSONL"})
    assert exported.status_code == 200, exported.text
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        record = json.loads(archive.read("visiofirm.jsonl").decode().splitlines()[0])
        assert "project.json" in archive.namelist()
    assert record["item"] == "pick_0412.mp4" and record["fps"] == 25.0 and record["frame_count"] == 150
    assert record["fields"]["cases_placed"] == 1 and record["fields"]["device"] == "TC52"
    assert record["columns"]["cases_placed"]["num"] == 1
    assert record["meta"] == {"device": "TC52"}
    assert record["timeline"][0] == {
        "task": "case_placed",
        "type": "event",
        "label": "case_placed",
        "frame": 31,
        "seconds": 1.24,
        "values": {"hand": "left", "size": "M"},
    }
    assert record["timeline"][1]["type"] == "segment" and record["timeline"][1]["end_seconds"] == 3.92
    try:
        import pyarrow.parquet as pq
    except ImportError:
        pass
    else:
        vparquet = client.post(f"/projects/{vproject}/exports", json={"format": "VISIOFIRM_PARQUET"})
        assert vparquet.status_code == 200, vparquet.text
        with zipfile.ZipFile(io.BytesIO(vparquet.content)) as archive:
            vtable = pq.read_table(io.BytesIO(archive.read("visiofirm.parquet")))
        assert vtable.num_rows == 1
        assert vtable.column("fields").to_pylist()[0]["device"] == "TC52"


def test_schema_put_accepts_changed_fields_and_object_attribute_types(client):
    project = _image_project(client, "Attrs")
    _import(client, project, {"a.png": _png(12)})
    doc = _schema(client, project)
    for task in doc["tasks"]:
        for cls in task["classes"]:
            if cls["name"] == "car":
                cls["attributes"] = [
                    {"key": "rating", "type": "rating", "min": 1, "max": 5},
                    {"key": "seen_on", "type": "date"},
                    {"key": "level", "type": "choice", "options": ["low", "high"]},
                ]
    assert _put_schema(client, project, doc).status_code == 200
    saved = client.put(
        f"/projects/{project}/images/a.png/annotations",
        json={
            "annotations": [
                {
                    "label": "car",
                    "bbox": [1, 1, 5, 5],
                    "attributes": {"rating": 4, "seen_on": "2026-02-03", "level": "high"},
                }
            ]
        },
    )
    assert saved.status_code == 200, saved.text
    found = client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"][0]
    assert found["attributes"] == {"level": "high", "rating": 4, "seen_on": "2026-02-03"}
    refused = client.put(
        f"/projects/{project}/images/a.png/annotations",
        json={"annotations": [{"label": "car", "bbox": [1, 1, 5, 5], "attributes": {"rating": 9}}]},
    )
    assert refused.status_code == 400


def test_unified_export_includes_item_only_images_and_empty_columns_param(client):
    project = _unique("ItemOnly")
    made = client.post("/projects", json={"name": project, "setup_type": "Bounding Box", "classes": ["car"]})
    project = made.json()["name"]
    _import(client, project, {"a.png": _png(13), "b.png": _png(14)})
    doc = _schema(client, project)
    doc["fields"] = [{"key": "notes", "type": "text"}]
    doc["columns"] = [{"key": "notes", "name": "Notes", "source": {"type": "field", "field": "notes"}}]
    assert _put_schema(client, project, doc).status_code == 200
    image = client.get(f"/projects/{project}/images").json()[0]
    assert (
        client.put(
            f"/projects/{project}/items/{image['id']}/response", json={"values": {"notes": "hello"}}
        ).status_code
        == 200
    )
    exported = client.post(f"/projects/{project}/exports", json={"format": "VISIOFIRM_JSONL"})
    assert exported.status_code == 200, exported.text
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        lines = [json.loads(line) for line in archive.read("visiofirm.jsonl").decode().splitlines()]
    assert sorted(record["item"] for record in lines) == ["a.png", "b.png"]
    record = next(record for record in lines if record["item"] == image["filename"])
    assert record["fields"] == {"notes": "hello"} and record["columns"]["notes"]["text"] == "hello"
    # columns= empty selects none; unknown sort/filter columns are 400.
    page = client.get(f"/projects/{project}/images/page", params={"columns": ""}).json()
    assert page["items"][0]["columns"] == {}
    assert client.get(f"/projects/{project}/images/page", params={"sort": "col:nope"}).status_code == 400
    assert client.get(f"/projects/{project}/images/page", params={"filter": "col.nope=1"}).status_code == 400
    assert client.get(f"/projects/{project}/columns/nope").status_code == 405  # no GET on one column


def test_columns_api_validation_duplicates_and_recompute(client):
    project = _unique("ColApi")
    client.post("/projects", json={"name": project, "setup_type": "Bounding Box", "classes": ["car"]})
    bad = client.post(
        f"/projects/{project}/columns",
        json={"name": "Bad", "source": {"type": "field", "field": "missing"}},
    )
    assert bad.status_code == 400
    bad_task = client.post(
        f"/projects/{project}/columns",
        json={"name": "Bad", "source": {"type": "count", "task": "missing"}},
    )
    assert bad_task.status_code == 400
    made = client.post(
        f"/projects/{project}/columns",
        json={"name": "Cars", "source": {"type": "count", "task": "box"}},
    )
    assert made.status_code == 201
    assert made.headers.get("x-job-id")
    duplicate = client.post(
        f"/projects/{project}/columns",
        json={"key": "cars", "name": "Again", "source": {"type": "count", "task": "box"}},
    )
    assert duplicate.status_code == 409
    _wait_jobs(client)
    renamed = client.patch(f"/projects/{project}/columns/cars", json={"name": "Vehicles"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Vehicles"
    assert renamed.headers.get("x-job-id") is None
    missing = client.patch(f"/projects/{project}/columns/nope", json={"name": "x"})
    assert missing.status_code == 404
    assert client.delete(f"/projects/{project}/columns/nope").status_code == 404
    versions = client.get(f"/projects/{project}/schema/versions").json()
    # Creating and renaming a column bumped the schema version.
    assert versions[-1]["version"] >= versions[0]["version"] + 2


# ---------------------------------------------------------------- agent tools# ---------------------------------------------------------------- agent tools
def test_agent_tools_for_schema_fields_columns_responses_and_templates(client):
    templates = _tool(client, "list_templates")
    assert len(templates["structuredContent"]["templates"]) >= 5
    single = _tool(client, "list_templates", key="driving_scenes")
    assert single["structuredContent"]["template"]["key"] == "driving_scenes"

    made = _tool(client, "create_project_from_template", template="driving_scenes", name=_unique("ToolT_"))
    project = made["structuredContent"]["name"]
    schema = _tool(client, "get_schema", project=project)["structuredContent"]["schema"]
    assert [t["key"] for t in schema["tasks"]] == ["vehicles"]

    # set_schema dry_run drafts a schema without saving.
    schema["fields"].append({"key": "notes", "type": "text"})
    drafted = _tool(client, "set_schema", project=project, document=schema, dry_run=True)["structuredContent"]
    assert drafted["applied"] is False and drafted["dry_run"] is True
    assert len(_schema(client, project)["fields"]) == 3
    applied = _tool(client, "set_schema", project=project, document=schema)["structuredContent"]
    assert applied["applied"] is True and applied["schema_version"] == 2

    added = _tool(
        client,
        "add_field",
        project=project,
        field={
            "key": "rating",
            "type": "rating",
            "min": 1,
            "max": 5,
            "required": False,
        },
    )["structuredContent"]
    assert added["applied"] is True
    assert "rating" in [f["key"] for f in _schema(client, project)["fields"]]

    col = _tool(
        client,
        "add_column",
        project=project,
        column={
            "name": "Person count",
            "source": {"type": "count", "task": "vehicles", "cls": "person"},
        },
    )["structuredContent"]
    assert col["column"]["key"] == "person_count"
    _wait_jobs(client)

    _import(client, project, {"a.png": _png(11)})
    image = client.get(f"/projects/{project}/images").json()[0]
    written = _tool(
        client,
        "write_response",
        project=project,
        item_id=image["id"],
        values={"time_of_day": "day", "rating": 4},
    )["structuredContent"]
    assert written["values"]["time_of_day"] == "day"
    got = _tool(client, "get_response", project=project, item_id=image["id"])["structuredContent"]
    assert got["values"]["rating"] == 4
    validated = _tool(
        client,
        "write_response",
        project=project,
        item_id=image["id"],
        values={},
        validate_only=True,
    )["structuredContent"]
    assert validated["valid"] is False and any(i["code"] == "required" for i in validated["issues"])

    meta = _tool(client, "set_meta", project=project, item_id=image["id"], meta={"site": "A"})[
        "structuredContent"
    ]
    assert meta["meta"] == {"site": "A"}
    _wait_jobs(client)
    queried = _tool(
        client,
        "query_items",
        project=project,
        where={"col.person_count__gte": 0},
        order="-col:person_count",
        columns=["person_count", "time_of_day"],
    )["structuredContent"]
    assert queried["items"][0]["image"] == "a.png"
    assert queried["items"][0]["columns"]["time_of_day"]["text"] == "day"

    saved_tpl = _tool(client, "save_template", name="Tool template", project=project)["structuredContent"]
    assert saved_tpl["key"] in [
        t["key"] for t in _tool(client, "list_templates")["structuredContent"]["templates"]
    ]
    assert _tool(client, "delete_template", key=saved_tpl["key"], confirm=True)["structuredContent"][
        "deleted_template"
    ]
    exported = _tool(client, "export_dataset", project=project, format="VISIOFIRM_JSONL")["structuredContent"]
    assert exported["format"] == "VISIOFIRM_JSONL"


# ------------------------------------------------------- review regressions
def test_datetime_agreement_handles_naive_and_aware_values():
    moment = AttributeDef.model_validate({"key": "t", "type": "datetime"})
    assert field_score(moment, "2026-01-02T03:04:05", "2026-01-02T03:04:05Z") == 1.0
    assert field_score(moment, "2026-01-02T03:04:05+00:00", "2026-01-02T03:04:05Z") == 1.0


def test_review_regressions_required_bool_show_if_and_hidden_defaults(client):
    project = _image_project(client, "ReqBool")
    _import(client, project, {"a.png": _png(31)})
    image_id = client.get(f"/projects/{project}/images").json()[0]["id"]
    doc = _schema(client, project)
    doc["fields"] = [
        {"key": "flag", "type": "boolean", "required": True},
        {"key": "mode", "type": "choice", "options": ["yes", "no"]},
        {"key": "extra", "type": "text", "default": "d", "show_if": {"field": "mode", "equals": "yes"}},
    ]
    assert _put_schema(client, project, doc).status_code == 200
    refused = client.put(f"/projects/{project}/items/{image_id}/response", json={"values": {"flag": False}})
    assert refused.status_code == 400
    assert any(i["field"] == "flag" and i["code"] == "required" for i in refused.json()["context"]["issues"])
    hidden = client.put(
        f"/projects/{project}/items/{image_id}/response", json={"values": {"flag": True, "mode": "no"}}
    )
    assert hidden.status_code == 200, hidden.text
    assert "extra" not in hidden.json()["values"]
    shown = client.put(
        f"/projects/{project}/items/{image_id}/response", json={"values": {"flag": True, "mode": "yes"}}
    )
    assert shown.status_code == 200 and shown.json()["values"]["extra"] == "d"


def test_review_regressions_class_attributes_impact_and_map(client):
    project = _image_project(client, "AttrImpact")
    _import(client, project, {"a.png": _png(32)})
    doc = _schema(client, project)
    for task in doc["tasks"]:
        for cls in task["classes"]:
            if cls["name"] == "car":
                cls["attributes"] = [{"key": "rating", "type": "rating", "min": 1, "max": 5}]
    assert _put_schema(client, project, doc).status_code == 200
    saved = client.put(
        f"/projects/{project}/images/a.png/annotations",
        json={"annotations": [{"label": "car", "bbox": [1, 1, 5, 5], "attributes": {"rating": 4}}]},
    )
    assert saved.status_code == 200, saved.text
    doc = _schema(client, project)
    for task in doc["tasks"]:
        for cls in task["classes"]:
            if cls["name"] == "car":
                cls["attributes"] = []
    conflict = _put_schema(client, project, doc)
    assert conflict.status_code == 409, conflict.text
    impact = conflict.json()["context"]["impact"]
    assert any(
        i["kind"] == "attribute_removed" and i["field"] == "rating" and i["affected"] == 1 for i in impact
    )
    done = _put_schema(client, project, doc, confirm=True, strategy="map")
    assert done.status_code == 200, done.text
    found = client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"][0]
    assert found.get("attributes") in (None, {})


def test_review_regressions_class_crud_bumps_schema_and_current_is_live(client):
    project = _image_project(client, "ClassVer")
    before = _schema(client, project)
    added = client.post(f"/projects/{project}/classes", json={"classes": ["truck"]})
    assert added.status_code == 200, added.text
    after = _schema(client, project)
    assert after["version"] == before["version"] + 1
    assert "truck" in [c["name"] for c in after["tasks"][0]["classes"]]
    old = client.get(f"/projects/{project}/schema", params={"version": before["version"]}).json()
    assert "truck" not in [c["name"] for c in old["tasks"][0]["classes"]]
    renamed = client.post(f"/projects/{project}/classes/truck/rename", json={"new_name": "van"})
    assert renamed.status_code == 200, renamed.text
    assert "van" in [c["name"] for c in _schema(client, project)["tasks"][0]["classes"]]


def test_review_regressions_metadata_sidecars_and_changed_columns(client):
    project = _image_project(client, "MetaNested")
    _import(
        client,
        project,
        {
            "a.png": _png(33),
            "a.png.meta.json": json.dumps({"device": {"make": "X"}, "shift": "night"}).encode(),
        },
    )
    image_id = client.get(f"/projects/{project}/images").json()[0]["id"]
    meta = client.get(f"/projects/{project}/items/{image_id}/response").json()["meta"]
    assert meta == {"device": {"make": "X"}, "shift": "night"}

    # A malformed per-item sidecar is rejected before any media is moved.
    other = _image_project(client, "MetaBad")
    upload_id = client.post("/uploads").json()["upload_id"]
    bad = client.post(
        f"/uploads/{upload_id}/batch",
        files=[
            ("files", ("a.png", _png(34), "image/png")),
            ("files", ("a.png.meta.json", b"{not json", "application/json")),
        ],
    )
    assert bad.status_code == 200, bad.text
    failed = client.post(f"/projects/{other}/imports", json={"upload_id": upload_id})
    assert failed.status_code == 400
    assert client.get(f"/projects/{other}/images").json() == []

    # An existing column whose source is changed to an unknown field is refused.
    doc = _schema(client, project)
    doc["fields"] = [{"key": "notes", "type": "text"}]
    doc["columns"] = [{"key": "notes", "name": "Notes", "source": {"type": "field", "field": "notes"}}]
    assert _put_schema(client, project, doc).status_code == 200
    doc = _schema(client, project)
    doc["columns"][0]["source"] = {"type": "field", "field": "missing"}
    assert _put_schema(client, project, doc).status_code == 400
    # An unchanged existing column survives removal of its field under archive.
    doc = _schema(client, project)
    doc["fields"] = []
    kept = _put_schema(client, project, doc, confirm=True, strategy="archive")
    assert kept.status_code == 200, kept.text
    assert [c["key"] for c in _schema(client, project)["columns"]] == ["notes"]


def test_review_regressions_invalid_column_cursor_returns_400(client):
    import base64

    project = _image_project(client, "Cursor")
    _import(client, project, {"a.png": _png(35)})
    doc = _schema(client, project)
    doc["columns"] = [{"key": "cars", "name": "Cars", "source": {"type": "count", "task": "box"}}]
    assert _put_schema(client, project, doc).status_code == 200
    _wait_jobs(client)
    cursor = base64.urlsafe_b64encode(b"[]").decode()
    bad = client.get(f"/projects/{project}/images/page", params={"sort": "col:cars", "after": cursor})
    assert bad.status_code == 400


def test_date_column_filters_compare_iso_dates(client):
    project = _image_project(client, "Dates")
    _import(client, project, {"a.png": _png(36), "b.png": _png(37), "c.png": _png(38)})
    doc = _schema(client, project)
    doc["fields"] = [{"key": "captured", "type": "date"}]
    doc["columns"] = [
        {
            "key": "captured",
            "name": "Captured",
            "source": {"type": "field", "field": "captured"},
            "format": "date",
        }
    ]
    assert _put_schema(client, project, doc).status_code == 200
    _wait_jobs(client)
    images = client.get(f"/projects/{project}/images").json()
    by_name = {image["filename"]: image["id"] for image in images}
    for filename, value in (("a.png", "2026-01-05"), ("b.png", "2026-02-10")):
        saved = client.put(
            f"/projects/{project}/items/{by_name[filename]}/response",
            json={"values": {"captured": value}},
        )
        assert saved.status_code == 200, saved.text

    january = client.get(
        f"/projects/{project}/images/page",
        params=[
            ("filter", "col.captured__gte=2026-01-01"),
            ("filter", "col.captured__lte=2026-01-31"),
            ("columns", "captured"),
        ],
    )
    assert january.status_code == 200, january.text
    assert [item["filename"] for item in january.json()["items"]] == ["a.png"]
    assert january.json()["items"][0]["columns"]["captured"]["text"] == "2026-01-05"
    counts = client.get(
        f"/projects/{project}/images/counts",
        params=[("filter", "col.captured__gte=2026-01-01"), ("filter", "col.captured__lte=2026-01-31")],
    )
    assert counts.status_code == 200 and counts.json()["matching"] == 1
    ordered = client.get(
        f"/projects/{project}/images/page", params={"sort": "-col:captured", "columns": "captured"}
    )
    assert ordered.status_code == 200
    assert [item["filename"] for item in ordered.json()["items"]][:2] == ["b.png", "a.png"]


def test_date_times_compare_as_moments_whatever_their_zone(client):
    """Four ways to write nearly the same evening, as a column and as an item field."""
    project = _image_project(client, "Moments")
    written = {
        "a.png": "2026-03-01T23:30:00-05:00",  # 04:30 on the 2nd, UTC
        "b.png": "2026-03-02T01:00:00+09:00",  # 16:00 on the 1st, UTC
        "c.png": "2026-03-01T20:00:00",  # no zone: UTC
        "d.png": "2026-03-01T21:15Z",
        "e.png": None,
    }
    _import(client, project, {name: _png(50 + index) for index, name in enumerate(written)})
    doc = _schema(client, project)
    doc["fields"] = [{"key": "shot_at", "type": "datetime"}]
    doc["columns"] = [
        {
            "key": "shot_at",
            "name": "Shot at",
            "source": {"type": "field", "field": "shot_at"},
            "format": "datetime",
        }
    ]
    assert _put_schema(client, project, doc).status_code == 200
    _wait_jobs(client)
    by_name = {image["filename"]: image["id"] for image in client.get(f"/projects/{project}/images").json()}
    for filename, value in written.items():
        if value is not None:
            saved = client.put(
                f"/projects/{project}/items/{by_name[filename]}/response", json={"values": {"shot_at": value}}
            )
            assert saved.status_code == 200, saved.text

    def found(op: str, value: object) -> str:
        """The images both spellings of the rule find, as letters."""
        answers = []
        for key in ("col", "field"):
            rule = json.dumps({"key": key, "name": "shot_at", "op": op, "value": value})
            page = client.get(f"/projects/{project}/images/page", params={"filter": rule})
            assert page.status_code == 200, page.text
            answers.append("".join(sorted(item["filename"][0] for item in page.json()["items"])))
        assert answers[0] == answers[1], (op, value, answers)
        return answers[0]

    assert found("gte", "2026-03-02") == "a"
    assert found("lte", "2026-03-01") == "bcd"
    assert found("gt", "2026-03-01") == "a"
    assert found("lt", "2026-03-01") == ""
    assert found("eq", "2026-03-01") == "bcd"
    assert found("ne", "2026-03-01") == "ae"
    assert found("gte", "2026-03-01T22:00:00+01:00") == "ad"
    assert found("eq", "2026-03-01T16:00:00Z") == "b"
    assert found("in", ["2026-03-02", "2026-03-01T20:00:00Z"]) == "ac"

    beyond = json.dumps({"key": "updated", "op": "lte", "value": "9999-12-31T23:59:59-12:00"})
    assert client.get(f"/projects/{project}/images/page", params={"filter": beyond}).status_code == 400

    ordered = client.get(f"/projects/{project}/images/page", params={"sort": "col:shot_at"}).json()["items"]
    assert "".join(item["filename"][0] for item in ordered).replace("e", "") == "bcda"


@pytest.mark.parametrize(
    ("op", "value", "expected"),
    [
        ("lte", "9999-12-31", 1),
        ("gt", "9999-12-31", 0),
        ("between", ["0001-01-01", "9999-12-31"], 1),
        ("gte", "0001-01-01", 1),
        ("lt", "0001-01-01T00:00:00-05:00", 0),
    ],
)
def test_updated_filters_reach_both_ends_of_the_calendar(client, op, value, expected):
    project = _image_project(client, "Edges")
    _import(client, project, {"a.png": _png(70)})
    box = {"label": client.get(f"/projects/{project}").json()["classes"][0], "bbox": [1, 1, 5, 5]}
    saved = client.put(f"/projects/{project}/images/a.png/annotations", json={"annotations": [box]})
    assert saved.status_code == 200, saved.text
    rule = json.dumps({"key": "updated", "op": op, "value": value})
    page = client.get(f"/projects/{project}/images/page", params={"filter": rule})
    assert page.status_code == 200, page.text
    assert len(page.json()["items"]) == expected

    before_year_one = json.dumps({"key": "updated", "op": "gte", "value": "0001-01-01T00:00:00+05:00"})
    assert (
        client.get(f"/projects/{project}/images/page", params={"filter": before_year_one}).status_code == 400
    )


def test_every_stored_date_time_can_be_filtered(client):
    """A far offset is a valid one, and what a retyped field still holds is no date but no error either."""
    project = _image_project(client, "Offsets")
    written = {
        "a.png": "2026-03-02T15:45:00+20:00",  # 19:45 on the 1st, UTC
        "b.png": "2026-02-28T00:30:00.250-23:59",  # 00:29 on the 1st, UTC
        "c.png": "2026-02-30",
        "d.png": "2026-03-01T25:00:00Z",
        "e.png": "0000-03-01",
        "f.png": "2026-03-01",
        "g.png": "2026-03-01T10:00:00+24:00",
    }
    _import(client, project, {name: _png(60 + index) for index, name in enumerate(written)})
    doc = _schema(client, project)
    doc["fields"] = [{"key": "seen", "type": "text"}]
    assert _put_schema(client, project, doc).status_code == 200
    by_name = {image["filename"]: image["id"] for image in client.get(f"/projects/{project}/images").json()}
    for filename, value in written.items():
        saved = client.put(
            f"/projects/{project}/items/{by_name[filename]}/response", json={"values": {"seen": value}}
        )
        assert saved.status_code == 200, saved.text
    doc = _schema(client, project)
    doc["fields"] = [{"key": "seen", "type": "datetime"}]
    retyped = client.put(f"/projects/{project}/schema", json={"document": doc, "confirm": True})
    assert retyped.status_code == 200, retyped.text

    def found(op: str, value: str) -> str:
        rule = json.dumps({"key": "field", "name": "seen", "op": op, "value": value})
        page = client.get(f"/projects/{project}/images/page", params={"filter": rule})
        assert page.status_code == 200, page.text
        return "".join(sorted(item["filename"][0] for item in page.json()["items"]))

    assert found("eq", "2026-03-01") == "abf"
    assert found("eq", "2026-03-01T19:45:00Z") == "a"
    assert found("eq", "2026-03-01T00:29:00.250Z") == "b"
    assert found("lt", "2026-03-01T00:29:00Z") == "f"


def test_multi_field_has_filter_matches_a_whole_choice(client):
    project = _image_project(client, "Has")
    _import(client, project, {"a.png": _png(39), "b.png": _png(40)})
    doc = _schema(client, project)
    doc["fields"] = [{"key": "labels", "type": "multi", "options": ["cat", "category", "dog"]}]
    doc["columns"] = [
        {
            "key": "labels",
            "name": "Labels",
            "source": {"type": "field", "field": "labels"},
            "format": "choice",
        }
    ]
    assert _put_schema(client, project, doc).status_code == 200
    _wait_jobs(client)
    images = {image["filename"]: image["id"] for image in client.get(f"/projects/{project}/images").json()}
    for filename, labels in (("a.png", ["cat", "dog"]), ("b.png", ["category"])):
        saved = client.put(
            f"/projects/{project}/items/{images[filename]}/response", json={"values": {"labels": labels}}
        )
        assert saved.status_code == 200, saved.text
    exact = client.get(
        f"/projects/{project}/images/page",
        params={"filter": "col.labels__has=cat", "columns": "labels"},
    )
    assert exact.status_code == 200, exact.text
    assert [item["filename"] for item in exact.json()["items"]] == ["a.png"]
    both_contains = client.get(
        f"/projects/{project}/images/page", params={"filter": "col.labels__contains=cat"}
    )
    assert [item["filename"] for item in both_contains.json()["items"]] == ["a.png", "b.png"]
