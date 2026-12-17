"""The W14b SDK against a real server: schema builders, fields, columns, item
responses and metadata, items with column filters, templates and field
agreement, synchronously and asynchronously."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
import uuid
from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image

pytestmark = pytest.mark.slow


def _png(path: Path, seed: int = 0) -> Path:
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(0, 255, (48, 64, 3), dtype=np.uint8)).save(path)
    return path


def _video(path: Path) -> Path:
    import cv2

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 25.0, (64, 48))
    for index in range(75):
        writer.write(np.full((48, 64, 3), index % 255, dtype=np.uint8))
    writer.release()
    return path


@pytest.fixture(scope="module")
def server():
    import uvicorn

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    username = f"w14bsdk{uuid.uuid4().hex[:5]}"
    create_user("Sdk", "Schema", username, f"{username}@sdk.test", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(username).id)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    live = uvicorn.Server(
        uvicorn.Config(visiofirm.create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=live.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/api/v1/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield {"url": url, "key": key}
    live.should_exit = True
    thread.join(timeout=10)


def _wait(client, project: str) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if not client.jobs():
            return
        time.sleep(0.05)
    raise AssertionError("job did not finish")


@pytest.fixture(scope="module")
def image_env(server, tmp_path_factory):
    from visiofirm import Client

    folder = tmp_path_factory.mktemp("w14b-sdk-img")
    _png(folder / "a.png", 1)
    _png(folder / "b.png", 2)
    (folder / "metadata.json").write_text(
        json.dumps({"a.png": {"camera": "cam-1"}, "b.png": {"camera": "cam-2"}})
    )
    vf = Client(server["url"], api_key=server["key"])
    project = vf.create_project(
        f"SdkSchema{uuid.uuid4().hex[:5]}",
        template="driving_scenes",
        files=[folder],
    )
    yield vf, project
    vf.close()


def test_sdk_schema_fields_columns_responses_metadata_and_items(image_env):
    from visiofirm import Box
    from visiofirm.errors import Conflict, ValidationFailed
    from visiofirm.schema import Choice, Column, Number, Rating, Text

    vf, project = image_env
    doc = project.schema()
    assert [task.key for task in doc.tasks] == ["vehicles"]
    assert doc.version >= 1

    project.fields.add(Choice("visibility_class", ["good", "bad"], required=False))
    project.fields.add(Number("packs", min=0, max=50))
    project.fields.add(Rating("confidence_rating", min=1, max=5))
    project.fields.add(Text("notes"))
    fields = project.fields.list()
    assert {"visibility_class", "packs", "confidence_rating", "notes"} <= {f.key for f in fields}

    col = project.columns.add(Column.field("Packs", "packs"), show_in_editor=True)
    assert col.key == "packs" and col.show_in_editor is True and col.format == "number"
    count_col = project.columns.add(
        Column.count("People", task="vehicles", cls="person"), show_in_editor=True
    )
    assert count_col.key == "people"
    camera_col = project.columns.add(Column.meta("Camera", "camera"))
    assert camera_col.key == "camera"
    assert [c.key for c in project.columns.list()] >= ["vehicles", "pedestrians", "people", "packs"]
    _wait(vf, project.name)

    image = next(iter(project.items(where={"has_class": "car"}, order="id")), None)
    assert image is None
    image = next(iter(project.items(order="id")))
    assert image.meta == {"camera": "cam-1"}
    assert image.columns["packs"].num is None

    # Annotate a person and a car, then save the item's response.
    project.save_annotations(
        image.filename,
        [
            Box("person", 1, 1, 8, 8, task="vehicles", attributes={"occluded": False}),
            Box("car", 10, 10, 12, 12, task="vehicles", attributes={"occluded": True}),
        ],
    )
    validation = project.validate_response(image.id, values={"time_of_day": "dusk", "packs": 3})
    assert validation.valid is True
    saved = image.respond(
        values={"time_of_day": "dusk", "road_type": "urban", "packs": 3, "confidence_rating": 4},
    )
    assert saved.values["time_of_day"] == "dusk" and saved.values["packs"] == 3
    assert saved.etag
    fetched = image.response()
    assert fetched.values == saved.values and fetched.etag == saved.etag
    bad = image.validate_response(values={"time_of_day": "not-a-time"})
    assert bad.valid is False
    with pytest.raises(ValidationFailed):
        image.respond(values={"time_of_day": "not-a-time"})

    image.set_meta({"site": "A"})
    project.set_items_meta({image.filename: {"shift": "day"}})
    assert image.meta == {"camera": "cam-1", "site": "A", "shift": "day"}

    _wait(vf, project.name)
    filtered = project.items(
        where={"col.packs__gte": 3},
        order="-col:packs",
        columns=["packs", "people", "time_of_day", "camera"],
    ).list()
    assert len(filtered) == 1 and filtered[0].id == image.id
    assert filtered[0].columns["packs"].num == 3
    assert filtered[0].columns["people"].num == 1
    assert filtered[0].columns["time_of_day"].text == "dusk"
    assert filtered[0].columns["camera"].text == "cam-1"

    # Versions, dry run, destructive confirmation and schema copy.
    versions = project.schema_versions()
    assert [v.version for v in versions] == sorted(v.version for v in versions) and versions[-1].current
    current = project.schema()
    removed = current.model_copy(update={"fields": [f for f in current.fields if f.key != "notes"]})
    dry = project.set_schema(removed, dry_run=True)
    assert dry.applied is False and dry.dry_run is True
    assert any(f.key == "notes" for f in project.schema().fields)

    # Removing a field with a saved response needs confirmation.
    current = project.schema()
    with_notes_value = current.model_copy(update={"fields": current.fields})
    image.respond(values={**image.response().values, "notes": "hi"})
    removed = with_notes_value.model_copy(
        update={"fields": [f for f in with_notes_value.fields if f.key != "notes"]}
    )
    with pytest.raises(Conflict):
        project.set_schema(removed)
    applied = project.set_schema(removed, confirm=True, strategy="archive")
    assert applied.applied is True and "notes" not in [f.key for f in project.schema().fields]

    # Save as template, copy from project.
    template = project.save_as_template(f"Sdk template {uuid.uuid4().hex[:4]}")
    assert template.key in [t.key for t in vf.list_templates()]
    assert vf.get_template(template.key).name == template.name
    other = vf.create_project(f"SdkCopy{uuid.uuid4().hex[:5]}", setup_type="Bounding Box", classes=["car"])
    copied = other.copy_schema_from(project.name, confirm=True, strategy="map")
    assert copied.applied and [t.key for t in other.schema().tasks] == ["vehicles"]
    vf.delete_template(template.key)
    assert template.key not in [t.key for t in vf.list_templates()]

    # Compare includes the field table.
    compared = project.compare(image.filename, ai=False)
    assert {row.field for row in compared.fields} >= {"time_of_day"}
    assert compared.tasks[0].task == "vehicles"


def test_sdk_video_template_events_segments_and_async(server, tmp_path_factory):
    from visiofirm import AsyncClient, Client
    from visiofirm.schema import Event, Segment

    folder = tmp_path_factory.mktemp("w14b-sdk-vid")
    _video(folder / "pick_0412.mp4")
    (folder / "metadata.json").write_text(json.dumps({"pick_0412.mp4": {"device": "TC52"}}))
    vf = Client(server["url"], api_key=server["key"])
    clips = vf.create_project_from_template(
        "count_video_events", f"SdkPicks{uuid.uuid4().hex[:5]}", files=[folder]
    )
    video = clips.videos()[0]
    assert video.name == "pick_0412.mp4"
    initial = clips.response(video.id)
    assert initial.meta == {"device": "TC52"}
    saved = clips.respond(
        video.id,
        values={"pick_status": "P", "cases_placed": 1, "packs_on_screen": 7},
        events=[Event("case_placed", frame=31, values={"size": "M", "hand": "left"})],
        segments=[Segment("hands_occluded", start=80, end=98)],
    )
    assert saved.values["device"] == "TC52"
    assert saved.events[0].seconds == 1.24 and saved.segments[0].end_seconds == 3.92
    assert clips.response(video.id).events[0].label == "case_placed"
    _wait(vf, clips.name)
    vf.close()

    async def check() -> None:
        async with AsyncClient(server["url"], api_key=server["key"]) as client:
            templates = await client.list_templates()
            assert any(template.key == "count_video_events" for template in templates)
            async_project = await client.project(clips.name)
            doc = await async_project.schema()
            assert {task.key for task in doc.tasks} == {"case_placed", "hands_occluded"}
            added = await async_project.fields.add({"key": "async_note", "type": "text"})
            assert added.key == "async_note"
            made = await async_project.columns.add(
                {"name": "Async count", "source": {"type": "count", "task": "case_placed"}}
            )
            assert made.key == "async_count"
            listed = await async_project.columns.list()
            assert "async_count" in [c.key for c in listed]
            await async_project.columns.update("async_count", name="Events")
            response = await async_project.response(video.id)
            assert response.values["pick_status"] == "P"
            written = await async_project.respond(
                video.id,
                values={"pick_status": "P", "cases_placed": 1, "packs_on_screen": 7, "async_note": "x"},
                events=[Event("case_placed", frame=31, values={"size": "M", "hand": "left"})],
                segments=[Segment("hands_occluded", start=80, end=98)],
            )
            assert written.values["async_note"] == "x"
            validated = await async_project.validate_response(
                video.id,
                values={"pick_status": "P", "cases_placed": 0, "packs_on_screen": 7},
                events=[Event("case_placed", frame=31, values={"size": "M", "hand": "left"})],
            )
            assert validated.valid is False
            meta = await async_project.set_meta(video.id, {"site": "X"})
            assert meta.meta["site"] == "X"
            bulk = await async_project.set_items_meta({"pick_0412.mp4": {"shift": "day"}})
            assert bulk.updated == 1
            await async_project.columns.remove("async_count")
            template = await client.create_template(
                f"Async template {uuid.uuid4().hex[:4]}", project=clips.name
            )
            assert (await client.get_template(template.key)).key == template.key
            await client.delete_template(template.key)
            new_project = await client.create_project_from_template(
                "driving_scenes", f"AsyncImg{uuid.uuid4().hex[:5]}"
            )
            assert [t.key for t in (await new_project.schema()).tasks] == ["vehicles"]

    asyncio.run(check())
