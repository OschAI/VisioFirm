"""An item's response and metadata: validation, defaults, ETags, annotation sets and sidecars."""

from __future__ import annotations

import json

import schema_fixtures
from schema_fixtures import _image_project, _import, _png, _put_schema, _schema

client = schema_fixtures.client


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


# ------------------------------------------------------- review regressions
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
