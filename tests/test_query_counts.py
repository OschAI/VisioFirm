"""Reading or writing more data takes no more queries.

Each route runs on a small project and on one ten times its size, and must ask
the database as often on both: a query per image or per frame is what turns a
large project slow, and it shows here at any machine speed.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import event, insert

from visiofirm.config import get_settings
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.engine import among, connection, get_engine, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import annotation, image, video_track
from visiofirm.domain import VideoRecord
from visiofirm.services import columns
from visiofirm.services.annotating import many
from visiofirm.services.responses.metadata import apply_upload_metadata

SMALL, LARGE = 6, 60


@contextmanager
def counted() -> Iterator[list[str]]:
    """The statements the block runs."""
    ran: list[str] = []

    def heard(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        ran.append(statement)

    event.listen(get_engine(), "before_cursor_execute", heard)
    try:
        yield ran
    finally:
        event.remove(get_engine(), "before_cursor_execute", heard)


@dataclass(frozen=True, slots=True)
class Size:
    """One project of images and one with a video, both of this many images or frames."""

    count: int
    images: ProjectRepository
    video: ProjectRepository
    video_id: int
    track_ids: list[int]


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    name = f"count{uuid.uuid4().hex[:6]}"
    create_user("Query", "Counter", name, f"{name}@test.local", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(name).id)
    with TestClient(visiofirm.create_app()) as found:
        found.headers["Authorization"] = f"Bearer {key}"
        found.base_url = f"{found.base_url}/api/v1"
        yield found


@pytest.fixture(scope="module")
def sizes(client: TestClient) -> tuple[Size, Size]:
    return _build(client, SMALL), _build(client, LARGE)


def _build(client: TestClient, count: int) -> Size:
    images = _project(client, "Bounding Box")
    images.images_dir.mkdir(parents=True, exist_ok=True)
    folder = images.images_dir.resolve()  # an import stores resolved paths
    paths = [folder / f"i{index:03d}.png" for index in range(count)]
    for path in paths:
        Image.new("RGB", (16, 16)).save(path)
    images.images.add([(str(path), 16, 16) for path in paths])
    ids = images.images.ids_named([path.name for path in paths]).values()
    for image_id in ids:
        images.images.set_reviewed([image_id], 1)

    clip = _project(client, "Video Detection")
    path = (clip.root / "videos" / "clip.mp4").resolve()
    record = VideoRecord(
        video_id=0, path=str(path), name=path.name, duration=count / 10, fps=10.0, frame_count=count,
        width=16, height=16,
    )  # fmt: skip
    video_id = clip.videos.add(record)
    clip.videos.register_frames(video_id)
    frames = [clip.videos.frame_image_id(video_id, number) for number in range(count)]
    with transaction() as conn:
        tracks = [
            conn.execute(insert(video_track).values(video_id=video_id, label=label)).inserted_primary_key[0]
            for label in ("car", "bus")
        ]
        rows = [_box(i, images.tasks.all()[0].task_id, "car", None) for i in ids]
        rows += [_box(i, images.tasks.all()[0].task_id, "bus", 0.5) for i in ids]
        task = clip.tasks.all()[0].task_id
        rows += [
            {**_box(i, task, label, None), "track_id": track}
            for i in frames
            for label, track in zip(("car", "bus"), tracks, strict=True)
        ]
        conn.execute(insert(annotation), [{"track_id": None, **row} for row in rows])
    return Size(count, images, clip, video_id, tracks)


def _project(client: TestClient, setup_type: str) -> ProjectRepository:
    name = f"Count{uuid.uuid4().hex[:8]}"
    body = {"name": name, "setup_type": setup_type, "classes": ["car", "bus"]}
    made = client.post("/projects", json=body)
    assert made.status_code == 201, made.text
    schema = client.get(f"/projects/{name}/schema").json()
    source = {"type": "count", "task": schema["tasks"][0]["key"], "class": "car"}
    schema["columns"] = [{"key": "cars", "name": "Cars", "source": source, "format": "number"}]
    stored = client.put(f"/projects/{name}/schema", json={"document": schema, "confirm": True})
    assert stored.status_code == 200, stored.text
    return ProjectRepository.open(get_settings().projects_dir / name)


def _box(image_id: int, task_id: int, label: str, confidence: float | None) -> dict[str, object]:
    return {
        "image_id": image_id, "task_id": task_id, "kind": "rect", "label": label,
        "x": 1.0, "y": 1.0, "width": 5.0, "height": 5.0, "rotation": 0.0,
        "confidence": confidence, "origin": "human", "created_at": datetime.now(UTC),
    }  # fmt: skip


def _same(sizes: tuple[Size, Size], work: Callable[[Size], None], *, at_most: int) -> None:
    ran = []
    for size in sizes:
        with counted() as statements:
            work(size)
        ran.append(statements)
    small, large = ran
    assert len(small) == len(large), "\n".join(large[:40])
    assert len(large) <= at_most, f"{len(large)} queries:\n" + "\n".join(large)


IMAGE_READS: dict[str, tuple[str, dict[str, str]]] = {
    "page": ("images/page", {"limit": "500"}),
    "page by a column": ("images/page", {"limit": "500", "sort": "-col:cars"}),
    "page by confidence": ("images/page", {"limit": "500", "sort": "-max_confidence"}),
    "page filtered": (
        "images/page",
        {"limit": "500", "filter": json.dumps({"key": "class", "op": "eq", "value": "car"})},
    ),
    "list": ("images", {}),
    "counts": ("images/counts", {}),
    "position": ("images/position", {"filename": "i003.png", "sort": "-updated"}),
    "statistics": ("statistics", {}),
    "class balance": ("class-balance", {}),
    "analytics": ("analytics", {}),
    "queue": ("queue", {}),
    "diff": ("versions/diff", {}),
}


@pytest.mark.parametrize("name", IMAGE_READS)
def test_reading_a_project_of_images(client: TestClient, sizes: tuple[Size, Size], name: str) -> None:
    path, params = IMAGE_READS[name]

    def work(size: Size) -> None:
        answer = client.get(f"/projects/{size.images.folder}/{path}", params=params)
        assert answer.status_code == 200, answer.text

    _same(sizes, work, at_most=60)


def test_taking_the_next_image(client: TestClient, sizes: tuple[Size, Size]) -> None:
    def work(size: Size) -> None:
        answer = client.post(f"/projects/{size.images.folder}/queue/next", json={})
        assert answer.status_code == 200, answer.text

    _same(sizes, work, at_most=40)


@pytest.mark.parametrize("fmt", ["COCO", "CSV", "YOLO"])
def test_exporting(client: TestClient, sizes: tuple[Size, Size], fmt: str) -> None:
    def work(size: Size) -> None:
        body = {"format": fmt, "split_choices": ["train"], "split_ratios": {"train": 100}}
        answer = client.post(f"/projects/{size.images.folder}/exports", json=body)
        assert answer.status_code == 200, answer.text

    _same(sizes, work, at_most=60)


@pytest.mark.parametrize("path", ["annotations", "tracks", "frames"])
def test_reading_a_video(client: TestClient, sizes: tuple[Size, Size], path: str) -> None:
    def work(size: Size) -> None:
        answer = client.get(f"/projects/{size.video.folder}/videos/{size.video_id}/{path}")
        assert answer.status_code == 200, answer.text

    _same(sizes, work, at_most=30)


def test_saving_one_frame(client: TestClient, sizes: tuple[Size, Size]) -> None:
    def work(size: Size) -> None:
        moved = [
            {"label": label, "bbox": [2, 2, 5, 5], "track_id": track}
            for label, track in zip(("car", "bus"), size.track_ids, strict=True)
        ]
        answer = client.put(
            f"/projects/{size.video.folder}/videos/{size.video_id}/frames/3/annotations",
            json={"annotations": moved},
        )
        assert answer.status_code == 200, answer.text

    _same(sizes, work, at_most=60)


def test_saving_many_images(client: TestClient, sizes: tuple[Size, Size]) -> None:
    """All of them together; only the webhooks are asked for one event after the other."""
    ran = []
    for size in sizes:
        names = [f"i{index:03d}.png" for index in range(size.count)]
        at = f"/projects/{size.images.folder}/annotations/batch"
        tags = {
            name: client.get(f"/projects/{size.images.folder}/images/{name}/annotations").headers["etag"]
            for name in names
        }
        boxes: list[dict[str, object]] = [{"label": "car", "bbox": [2, 2, 5, 5]}]
        body = {
            "annotations": dict.fromkeys(names, boxes),
            "predictions": dict.fromkeys(names, boxes),
            "if_match": tags,
        }
        with counted() as statements:
            answer = client.post(at, json=body)
        assert answer.status_code == 200, answer.text
        ran.append([statement for statement in statements if "FROM webhook" not in statement])
    small, large = ran
    assert len(small) == len(large) <= 90, "\n".join(large[:90])


def test_recomputing_columns(sizes: tuple[Size, Size]) -> None:
    def work(size: Size) -> None:
        assert columns.recompute_all(size.images) == {"items": size.count, "columns": 1}

    _same(sizes, work, at_most=20)


def test_previewing_a_bulk_delete(sizes: tuple[Size, Size]) -> None:
    def work(size: Size) -> None:
        preview = many.delete_many(size.images, AnnotationScope(labels=["car"]), dry_run=True)
        assert len(preview["images"]) == size.count

    _same(sizes, work, at_most=5)


def test_a_list_longer_than_a_driver_takes_parameters(client: TestClient, sizes: tuple[Size, Size]) -> None:
    """Both SQLite and PostgreSQL stop at some tens of thousands of parameters a statement."""
    small, _ = sizes
    owned = small.images.images.ids_named([f"i{index:03d}.png" for index in range(SMALL)])
    wanted = [*owned.values(), *range(10**8, 10**8 + 70_000)]
    with connection() as conn:
        found = conn.execute(image.select().where(among(image.c.id, wanted))).all()
        names = [*(str(row.path) for row in found), *(f"/nowhere/{index}" for index in range(70_000))]
        again = conn.execute(image.select().where(among(image.c.path, names))).all()
    assert len(found) == len(again) == SMALL


def test_metadata_for_many_items(sizes: tuple[Size, Size]) -> None:
    """One write an image, and one recompute for them all."""
    ran = []
    for size in sizes:
        names = [f"i{index:03d}" for index in range(size.count)]  # by stem, as a sidecar may name them
        with counted() as statements:
            assert (
                apply_upload_metadata(size.images, {name: {"site": "north"} for name in names}) == size.count
            )
        ran.append(len(statements) - size.count)
    assert ran[0] == ran[1] <= 20
