"""Pictures that were in a project before 2.0.1 kept the size of their stored pixels: it is corrected once."""

from __future__ import annotations

import io
import json
import threading
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

import numpy as np
import pytest
from conftest import ensure_organisation
from media_site import Bucket
from PIL import Image
from sqlalchemy import select, update

from tests.turned_pictures import BLOCK, HEIGHT, SIDEWAYS, STORED, WIDTH, laid, turned
from visiofirm.config import get_settings
from visiofirm.db import picture_sizes
from visiofirm.db.engine import connection, transaction
from visiofirm.db.records import DepthRecord
from visiofirm.db.removal_lock import held_for_sizes
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import NotFound, StorageUnavailable
from visiofirm.exporter import VFExporter
from visiofirm.plugins import registry
from visiofirm.services import semantic
from visiofirm.services.media import sizes_before
from visiofirm.services.versions import committing

STORED_SIZE = (HEIGHT, WIDTH)


@pytest.fixture(autouse=True)
def not_looked_yet() -> Iterator[None]:
    ensure_organisation()
    with connection() as conn:
        latest = conn.execute(select(image.c.id).order_by(image.c.id.desc()).limit(1)).scalar() or 0
    picture_sizes.note(latest)  # of the pictures of these tests, none was
    yield
    picture_sizes.note(None)


def _project(
    files: dict[str, bytes], kind: SetupType = SetupType.BOUNDING_BOX
) -> Iterator[ProjectRepository]:
    """As VisioFirm 2.0.0 left it: with the sizes that the headers say."""
    name = f"Before{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        get_settings().projects_dir / name, name=name, setup_type=kind, org_id=ensure_organisation()
    )
    repo.images_dir.mkdir()
    repo.classes.add_used(["block"])
    entries = []
    for file, data in files.items():
        (repo.images_dir / file).write_bytes(data)
        with Image.open(io.BytesIO(data)) as header:
            entries.append((str((repo.images_dir / file).resolve()), *header.size))
    repo.images.add(entries)
    yield repo
    with suppress(NotFound):
        repo.delete()


@pytest.fixture
def boxes() -> Iterator[ProjectRepository]:
    yield from _project({f"{number}.jpg": turned(number) for number in STORED})


@pytest.fixture
def masks() -> Iterator[ProjectRepository]:
    """Semantic masks could only be stored in the size of the stored pixels."""
    files = {f"{number}.jpg": turned(number) for number in SIDEWAYS}
    for repo in _project(files, SetupType.SEMANTIC_SEGMENTATION):
        for number in SIDEWAYS:
            pixels = np.asarray(laid(Image.fromarray(_labels() * 255), number)) > 0
            (mask,) = semantic.split(pixels.astype(np.uint8), ["block"])
            repo.annotations.replace(repo.images.named(f"{number}.jpg").image_id, [mask], user_id=None)
        yield repo


def _labels() -> np.ndarray:
    labels = np.zeros((HEIGHT, WIDTH), dtype=np.uint8)
    x, y, width, height = BLOCK
    labels[y : y + height, x : x + width] = 1
    return labels


def _sizes(repo: ProjectRepository) -> set[tuple[int, int]]:
    return {record.size for record in repo.images.all()}


def _exported(repo: ProjectRepository, fmt: str, folder: Path) -> dict[str, bytes]:
    from visiofirm.services.versions.snapshots import source_at

    path = VFExporter(source_at(repo, None), str(folder), format=fmt).export()
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


# ------------------------------------------------------------------ what is corrected
def test_sizes_are_corrected_once_and_labels_stay(boxes: ProjectRepository) -> None:
    drawn = Annotation(label="block", kind=AnnotationKind.RECT, box=BBox(*BLOCK))
    for record in boxes.images.all():
        boxes.annotations.replace(record.image_id, [drawn], user_id=None)
    before = {record.image_id: boxes.annotations.rows(record.image_id) for record in boxes.images.all()}
    assert _sizes(boxes) == {(WIDTH, HEIGHT), STORED_SIZE}
    sizes_before.settle()
    assert _sizes(boxes) == {(WIDTH, HEIGHT)}
    assert {i: boxes.annotations.rows(i) for i in before} == before
    assert picture_sizes.looked_at() is None
    with transaction() as conn:  # nothing is looked at again
        conn.execute(update(image).where(image.c.project_id == boxes.project_id).values(width=1, height=2))
    sizes_before.settle()
    assert _sizes(boxes) == {(1, 2)}


def test_only_headers_are_read(boxes: ProjectRepository, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_more: object) -> None:
        raise AssertionError("pixels were decoded")

    monkeypatch.setattr("PIL.ImageFile.ImageFile.load", refuse)
    sizes_before.settle()
    assert _sizes(boxes) == {(WIDTH, HEIGHT)}


def test_a_png_without_exif_is_not_decoded(monkeypatch: pytest.MonkeyPatch) -> None:
    data = io.BytesIO()
    Image.new("RGB", (WIDTH, HEIGHT)).save(data, "PNG")
    monkeypatch.setattr("PIL.ImageFile.ImageFile.load", lambda _self: pytest.fail("pixels were decoded"))
    for repo in _project({"a.png": data.getvalue()}):
        sizes_before.settle()
        assert _sizes(repo) == {(WIDTH, HEIGHT)}


def test_masks_are_turned_with_their_picture(masks: ProjectRepository, tmp_path: Path) -> None:
    sizes_before.settle()
    for record in masks.images.all():
        (held,) = masks.annotations.of_image(record.image_id)
        assert held.mask is not None and held.box is not None
        assert np.array_equal(semantic.decode(held.mask), _labels() > 0)
        assert held.box.xywh == BLOCK
    files = _exported(masks, "MASK", tmp_path)
    for number in SIDEWAYS:
        written = Image.open(io.BytesIO(files[f"train/labels/{number}.png"]))
        assert np.array_equal(np.asarray(written), _labels())


def test_the_masks_of_an_old_version_lie_right_in_an_export(masks: ProjectRepository, tmp_path: Path) -> None:
    from visiofirm.services.versions.snapshots import source_at

    commit = committing.commit(masks, message="before")
    sizes_before.settle()
    path = VFExporter(source_at(masks, commit.sha), str(tmp_path), format="MASK").export()
    with zipfile.ZipFile(path) as archive:
        for number in SIDEWAYS:
            written = Image.open(io.BytesIO(archive.read(f"train/labels/{number}.png")))
            assert np.array_equal(np.asarray(written), _labels())


def test_the_depth_of_the_stored_pixels_goes(boxes: ProjectRepository) -> None:
    ids = {number: boxes.images.named(f"{number}.jpg").image_id for number in STORED}
    for image_id in ids.values():
        boxes.depth.save(DepthRecord(image_id, "x.png", "m", 0.0, 1.0, *STORED_SIZE, None, None, None, None))
    sizes_before.settle()
    assert [number for number, image_id in ids.items() if boxes.depth.get(image_id)] == [1]


# ------------------------------------------------------------------ before it has come to a project
def test_an_export_does_not_wait_for_the_others(boxes: ProjectRepository, tmp_path: Path) -> None:
    record = boxes.images.named("6.jpg")
    drawn = Annotation(label="block", kind=AnnotationKind.RECT, box=BBox(*BLOCK))
    boxes.annotations.replace(record.image_id, [drawn], user_id=None)
    document = json.loads(
        next(data for name, data in _exported(boxes, "COCO", tmp_path).items() if name.endswith(".json"))
    )
    assert [document["images"][0][key] for key in ("width", "height")] == [WIDTH, HEIGHT]
    assert picture_sizes.looked_at() is not None  # the others are still to come


# ------------------------------------------------------------------ stopped, twice, and in a storage
def test_what_was_stopped_goes_on_where_it_was(
    boxes: ProjectRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(picture_sizes, "AT_ONCE", 3)
    noted, ids = [], [record.image_id for record in boxes.images.all()]
    plain = picture_sizes.note

    def killed(image_id: int | None) -> None:
        plain(image_id)
        noted.append(image_id)
        if len(noted) == 2:
            raise KeyboardInterrupt

    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        patched.setattr(picture_sizes, "note", killed)
        sizes_before.settle()
    assert picture_sizes.looked_at() == ids[5]
    assert [boxes.images.get(i).size == (WIDTH, HEIGHT) for i in ids] == [True] * 6 + [False] * 2
    sizes_before.settle()
    assert _sizes(boxes) == {(WIDTH, HEIGHT)}


def test_several_processes_at_once_turn_nothing_twice(masks: ProjectRepository) -> None:
    faults: list[BaseException] = []

    def settle() -> None:
        try:
            sizes_before.settle(masks.project_id)
        except BaseException as exc:
            faults.append(exc)

    threads = [threading.Thread(target=settle) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not faults and _sizes(masks) == {(WIDTH, HEIGHT)}
    for record in masks.images.all():
        (held,) = masks.annotations.of_image(record.image_id)
        assert held.mask is not None and np.array_equal(semantic.decode(held.mask), _labels() > 0)


def test_only_one_process_looks_through_all(boxes: ProjectRepository) -> None:
    with held_for_sizes() as free:
        assert free
        sizes_before._settle_all()
    assert STORED_SIZE in _sizes(boxes)
    sizes_before._settle_all()
    assert _sizes(boxes) == {(WIDTH, HEIGHT)}


def test_pictures_in_an_object_storage(boxes: ProjectRepository, monkeypatch: pytest.MonkeyPatch) -> None:
    bucket = Bucket()
    monkeypatch.setattr(registry, "storage", bucket)
    for record in boxes.images.all():
        bucket.upload(record.path)
        Path(record.path).unlink()
    lost = boxes.images.named("5.jpg").path
    plain = bucket.fetch_to

    def out(path: str, target: str) -> None:
        if path.endswith("7.jpg"):
            raise ConnectionError("no answer")
        if path == lost:
            raise FileNotFoundError(path)
        plain(path, target)

    monkeypatch.setattr(bucket, "fetch_to", out)
    sizes_before._settle_all()  # the server goes on
    assert picture_sizes.looked_at() is not None
    with pytest.raises(StorageUnavailable):  # an export would be wrong
        sizes_before.settle(boxes.project_id)
    monkeypatch.setattr(bucket, "fetch_to", plain)
    sizes_before._settle_all()
    assert _sizes(boxes) == {(WIDTH, HEIGHT)}
    assert not any(Path(record.path).exists() for record in boxes.images.all())  # and none is kept here
