"""Templates: the gallery, projects made from them, and the agent tools for schemas and templates."""

from __future__ import annotations

import uuid

import schema_fixtures
from schema_fixtures import _import, _png, _schema, _tool, _unique, _wait_jobs

from visiofirm.schema.templates import BUILTIN_BY_KEY

client = schema_fixtures.client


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
