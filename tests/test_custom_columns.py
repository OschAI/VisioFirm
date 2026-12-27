"""Custom columns: their sources, what they materialise, filtering and sorting by them, and changes."""

from __future__ import annotations

import json

import pytest
import schema_fixtures
from schema_fixtures import _image_project, _import, _png, _put_schema, _schema, _unique, _wait_jobs

from visiofirm.schema import Column

client = schema_fixtures.client


# ------------------------------------------------------------- custom columns
def _boxes_and_regions(client, project: str, images: list[dict]) -> None:
    """Objects and OCR regions on each picture, predictions on the first, an answer on each."""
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


@pytest.fixture
def measured(client) -> tuple[str, list[dict]]:
    """Four pictures with work of every kind and ten columns over it; the project and its pictures."""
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

    _boxes_and_regions(client, project, images)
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
    _wait_jobs(client)
    return project, images


def test_an_eleventh_column_is_refused(client, measured):
    project, _images = measured
    extra = client.post(
        f"/projects/{project}/columns",
        json={"name": "Eleventh", "source": {"type": "meta", "meta": "site"}},
    )
    assert extra.status_code == 422


def test_each_column_source_materialises_its_values(client, measured):
    project, images = measured
    ids = [row["id"] for row in images]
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


def test_a_page_has_the_final_answers_of_its_pictures(client, measured):
    """The image browser shows them as tags, with no column made for them."""
    project, images = measured
    page = client.get(f"/projects/{project}/images/page", params={"columns": ""}).json()["items"]
    assert [row["fields"]["time_of_day"] for row in page] == ["day", "dusk", "night", "day"]
    asked = client.post("/agent/tools/query_images", json={"arguments": {"project": project}})
    assert asked.status_code == 200, asked.text
    items = json.loads(asked.json()["content"][0]["text"])["items"]
    assert items[1]["fields"] == {"time_of_day": "dusk", "count_note": 2}

    # What one person says in a pass of their own is not final.
    filename, image_id = images[0]["filename"], images[0]["id"]
    mine = client.post(f"/projects/{project}/images/{filename}/sets", json={"start": "blank"})
    assert mine.status_code == 201, mine.text
    said = client.put(
        f"/projects/{project}/items/{image_id}/response",
        params={"set": mine.json()["id"], "draft": True},
        json={"values": {"time_of_day": "night"}},
    )
    assert said.status_code == 200, said.text
    first = client.get(f"/projects/{project}/images").json()[0]
    assert first["fields"]["time_of_day"] == "day"


def test_columns_filter_the_pictures(client, measured):
    project, images = measured
    ids = [row["id"] for row in images]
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


def test_columns_sort_the_pictures_with_nulls_last(client, measured):
    project, images = measured
    ids = [row["id"] for row in images]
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


def test_a_changed_definition_is_recomputed_by_a_job(client, measured):
    project, images = measured
    ids = [row["id"] for row in images]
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


def test_a_column_can_stop_sorting_and_filtering_and_be_deleted(client, measured):
    project, _images = measured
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


# --------------------------------------------------------------- unified export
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


# ------------------------------------------------------- review regressions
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
