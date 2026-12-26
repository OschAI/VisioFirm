"""Schema versions: what changes freely, and what needs confirmation and is archived or mapped."""

from __future__ import annotations

import schema_fixtures
from schema_fixtures import _image_project, _import, _png, _put_schema, _schema

client = schema_fixtures.client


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


def _signs_project(client) -> tuple[str, str]:
    """A project whose `signs` task has a picture labelled; its name and the picture's annotations."""
    project = _image_project(client, "Tasks")
    _import(client, project, {"a.png": _png(2)})
    added = client.post(
        f"/projects/{project}/tasks", json={"key": "signs", "type": "classification", "classes": ["stop"]}
    )
    assert added.status_code == 201, added.text
    file = f"/projects/{project}/images/a.png/annotations"
    client.put(file, params={"task": "signs"}, json={"annotations": [{"label": "stop"}]})
    return project, file


def test_removing_a_task_with_work_is_a_conflict_until_it_is_archived(client):
    project, _file = _signs_project(client)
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
    from visiofirm.db.tables import annotation, image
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


def test_retyping_a_task_maps_its_work_and_leaves_the_archived_one(client):
    project, file = _signs_project(client)
    doc = _schema(client, project)
    doc["tasks"] = [t for t in doc["tasks"] if t["key"] != "signs"]
    assert _put_schema(client, project, doc, confirm=True, strategy="archive").status_code == 200
    from sqlalchemy import select

    from visiofirm.db.engine import connection
    from visiofirm.db.tables import annotation, image, project_task
    from visiofirm.db.tables import project as project_table

    with connection() as conn:
        project_id = conn.execute(
            select(project_table.c.id).where(project_table.c.folder == project)
        ).scalar_one()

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


def test_removing_a_class_with_data_is_previewed_and_mapped(client):
    project = _image_project(client, "Tasks")
    _import(client, project, {"a.png": _png(2)})
    added = client.post(
        f"/projects/{project}/tasks", json={"key": "signs", "type": "box", "classes": ["stop"]}
    )
    assert added.status_code == 201, added.text
    file = f"/projects/{project}/images/a.png/annotations"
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


# --------------------------------------------------------------- unified export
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


# ------------------------------------------------------- review regressions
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
