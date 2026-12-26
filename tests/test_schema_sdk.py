"""The W14b SDK against a real server: schema builders, fields, columns, item
responses and metadata, items with column filters, templates and field
agreement, synchronously and asynchronously."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path

import numpy as np
import pytest
from live_server import serving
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
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    username = f"w14bsdk{uuid.uuid4().hex[:5]}"
    create_user("Sdk", "Schema", username, f"{username}@sdk.test", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(username).id)
    with serving(visiofirm.create_app()) as url:
        yield {"url": url, "key": key}


def _wait(client, project: str) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if not client.jobs():
            return
        time.sleep(0.05)
    raise AssertionError("job did not finish")


@pytest.fixture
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


def _add_fields(project) -> None:
    from visiofirm.schema import Choice, Number, Rating, Text

    project.fields.add(Choice("visibility_class", ["good", "bad"], required=False))
    project.fields.add(Number("packs", min=0, max=50))
    project.fields.add(Rating("confidence_rating", min=1, max=5))
    project.fields.add(Text("notes"))
    fields = project.fields.list()
    assert {"visibility_class", "packs", "confidence_rating", "notes"} <= {f.key for f in fields}


def _add_columns(vf, project) -> None:
    from visiofirm.schema import Column

    project.columns.add(Column.field("Packs", "packs"), show_in_editor=True)
    project.columns.add(Column.count("People", task="vehicles", cls="person"), show_in_editor=True)
    project.columns.add(Column.meta("Camera", "camera"))
    _wait(vf, project.name)


@pytest.fixture
def answered(image_env):
    """Fields, three columns, a person and a car on the first picture, and its response saved."""
    from visiofirm import Box

    vf, project = image_env
    _add_fields(project)
    _add_columns(vf, project)
    image = next(iter(project.items(order="id")))
    # Annotate a person and a car, then save the item's response.
    project.save_annotations(
        image.filename,
        [
            Box("person", 1, 1, 8, 8, task="vehicles", attributes={"occluded": False}),
            Box("car", 10, 10, 12, 12, task="vehicles", attributes={"occluded": True}),
        ],
    )
    saved = image.respond(
        values={"time_of_day": "dusk", "road_type": "urban", "packs": 3, "confidence_rating": 4},
    )
    assert saved.etag
    return vf, project, image, saved


def test_sdk_adds_fields_and_columns(image_env):
    from visiofirm.schema import Column

    vf, project = image_env
    doc = project.schema()
    assert [task.key for task in doc.tasks] == ["vehicles"]
    assert doc.version >= 1

    _add_fields(project)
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


def test_sdk_saves_and_validates_an_items_response(answered):
    from visiofirm.errors import ValidationFailed

    _vf, project, image, saved = answered
    validation = project.validate_response(image.id, values={"time_of_day": "dusk", "packs": 3})
    assert validation.valid is True
    assert saved.values["time_of_day"] == "dusk" and saved.values["packs"] == 3
    fetched = image.response()
    assert fetched.values == saved.values and fetched.etag == saved.etag
    bad = image.validate_response(values={"time_of_day": "not-a-time"})
    assert bad.valid is False
    with pytest.raises(ValidationFailed):
        image.respond(values={"time_of_day": "not-a-time"})


def test_sdk_merges_metadata_and_filters_items_by_columns(answered):
    vf, project, image, _saved = answered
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


def test_sdk_reads_schema_versions_and_a_dry_run_changes_nothing(answered):
    _vf, project, _image, _saved = answered
    # Versions, dry run, destructive confirmation and schema copy.
    versions = project.schema_versions()
    assert [v.version for v in versions] == sorted(v.version for v in versions) and versions[-1].current
    current = project.schema()
    removed = current.model_copy(update={"fields": [f for f in current.fields if f.key != "notes"]})
    dry = project.set_schema(removed, dry_run=True)
    assert dry.applied is False and dry.dry_run is True
    assert any(f.key == "notes" for f in project.schema().fields)


def test_sdk_needs_confirmation_to_remove_a_field_with_answers(answered):
    from visiofirm.errors import Conflict

    _vf, project, image, _saved = answered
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


def test_sdk_saves_a_template_and_copies_a_schema(answered):
    vf, project, _image, _saved = answered
    # Save as template, copy from project.
    template = project.save_as_template(f"Sdk template {uuid.uuid4().hex[:4]}")
    assert template.key in [t.key for t in vf.list_templates()]
    assert vf.get_template(template.key).name == template.name
    other = vf.create_project(f"SdkCopy{uuid.uuid4().hex[:5]}", setup_type="Bounding Box", classes=["car"])
    copied = other.copy_schema_from(project.name, confirm=True, strategy="map")
    assert copied.applied and [t.key for t in other.schema().tasks] == ["vehicles"]
    vf.delete_template(template.key)
    assert template.key not in [t.key for t in vf.list_templates()]


def test_sdk_compare_includes_the_field_table(answered):
    _vf, project, image, _saved = answered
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


# ------------------------------------------------------- attributes and keypoints
def test_class_schema_keypoints_attributes_and_filters(server, tmp_path):
    from visiofirm import Client, Keypoints, Point, Polyline
    from visiofirm.schemas import TaskCreate

    _png(tmp_path / "sdkpose.png")
    vf = Client(server["url"], api_key=server["key"])
    project = vf.create_project(
        "SdkPose",
        setup_type="Multi-task",
        tasks=[TaskCreate(key="pose", type="keypoints", classes=["person"])],
        files=[tmp_path],
    )
    project.tasks.add("lines", "polyline", classes=["route"])
    project.tasks.add("dots", "point", classes=["dot"])
    attributes = [
        {"key": "occluded", "type": "bool", "hotkey": "1"},
        {"key": "activity", "type": "select", "options": ["Standing", "Walking"]},
    ]
    schema = project.class_schema("person", attributes=attributes, skeleton="coco17", task="pose")
    assert [a.key for a in schema.attributes] == ["occluded", "activity"]
    assert schema.skeleton is not None and schema.skeleton.name == "COCO person"
    assert len(project.class_schema("person", task="pose").skeleton.points) == 17
    cleared = project.class_schema("person", skeleton=None, task="pose")
    assert cleared.skeleton is None and len(cleared.attributes) == 2
    assert project.class_schema("person", skeleton="coco17", task="pose").skeleton is not None
    # The task travels as a query parameter: a class on a later task resolves there.
    lines_schema = project.class_schema("route", [{"key": "lanes", "type": "number"}], task="lines")
    assert lines_schema.name == "route" and lines_schema.attributes[0].key == "lanes"

    points = [[10.0 + i, 20.0 + i, 2] for i in range(17)]
    project.save_predictions(
        "sdkpose.png",
        [
            Keypoints("person", points, attributes={"occluded": True, "activity": "Standing"}, task="pose"),
            Polyline("route", [(1, 2), (9, 8)], task="lines"),
            Point("dot", 40, 18, task="dots"),
        ],
    )
    page = project.annotations("sdkpose.png")
    by_type = {item.type: item for item in page.predictions}
    assert by_type["keypoints"].keypoints[0] == [10.0, 20.0, 2.0]
    assert by_type["keypoints"].attributes["activity"] == "Standing"
    assert by_type["polyline"].geometry == {"points": [[1.0, 2.0], [9.0, 8.0]]}
    assert by_type["point"].geometry == {"x": 40.0, "y": 18.0}
    assert project.image_counts(where={"attr.occluded": "true"}).matching == 1
    assert project.image_counts(where={"attr.activity": "Walking"}).matching == 0


def test_async_class_schema_and_keypoints(server, tmp_path):
    from visiofirm import AsyncClient, Keypoints
    from visiofirm.schemas import TaskCreate

    _png(tmp_path / "asyncpose.png")

    async def run():
        async with AsyncClient(server["url"], api_key=server["key"]) as vf:
            project = await vf.create_project(
                "AsyncPose",
                setup_type="Multi-task",
                tasks=[
                    TaskCreate(key="pose", type="keypoints", classes=["person"]),
                    TaskCreate(key="lines", type="polyline", classes=["route"]),
                ],
                files=[tmp_path],
            )
            schema = await project.class_schema(
                "person",
                attributes=[{"key": "note", "type": "text"}],
                skeleton="coco17",
                task="pose",
            )
            assert schema.skeleton is not None and len(schema.attributes) == 1
            got = await project.class_schema("person", task="pose")
            assert got.skeleton.name == "COCO person"
            route = await project.class_schema("route", [{"key": "lanes", "type": "number"}], task="lines")
            assert route.name == "route" and route.attributes[0].key == "lanes"
            await project.save_predictions(
                "asyncpose.png",
                [Keypoints("person", [[i, i, 2] for i in range(17)], attributes={"note": "hi"}, task="pose")],
            )
            page = await project.annotations("asyncpose.png")
            assert page.predictions[0].attributes == {"note": "hi"}
            assert len(page.predictions[0].keypoints) == 17

    asyncio.run(run())
