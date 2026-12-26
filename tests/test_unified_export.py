"""The unified export: fields, columns, metadata, tasks and timeline of every item."""

from __future__ import annotations

import io
import json
import zipfile

import schema_fixtures
from schema_fixtures import _import, _png, _put_schema, _schema, _unique, _video_bytes, _wait_jobs

client = schema_fixtures.client


# --------------------------------------------------------------- unified export
def test_unified_export_carries_fields_columns_metadata_and_tasks(client):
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


def test_unified_export_of_a_video_carries_its_timeline_and_columns(client, tmp_path):
    # One record per video.
    vproject = _unique("ExpVid")
    vproject = client.post("/projects", json={"name": vproject, "template": "count_video_events"}).json()[
        "name"
    ]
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
