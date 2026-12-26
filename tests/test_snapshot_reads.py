"""What reads a version never answers with the labels of today.

Each project is tagged, then emptied and refilled with other classes, annotations and predictions, so whatever
reaches today's tables shows: by a label no version has, and by the statement that asked for it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from importlib.util import find_spec

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_versioned_exports import FORMATS, SHAPES, _ask, _export, _save, _tagged, client

from visiofirm.config import get_settings
from visiofirm.db.engine import get_engine
from visiofirm.db.repository import ProjectRepository
from visiofirm.exporter import VFExporter
from visiofirm.services.exports.table import UNIFIED_FORMATS
from visiofirm.services.scenes import support
from visiofirm.services.versions import (
    branches,
    committing,
    comparing,
    merging,
    reading,
    refs,
    snapshots,
)

__all__ = ["client"]  # the fixture

LIVE = re.compile(r"\b(?:FROM|JOIN)\s+(annotation|project_class|annotation_set|set_annotation)\b")
KINDS = sorted({(kind, media) for kind, media, _ in FORMATS})


@contextmanager
def asked() -> Iterator[list[str]]:
    """The tables of today's labels and classes that the block reads."""
    found: list[str] = []

    def heard(_conn: object, _cursor: object, statement: str, *_: object) -> None:
        found.extend(LIVE.findall(statement))

    event.listen(get_engine(), "before_cursor_execute", heard)
    try:
        yield found
    finally:
        event.remove(get_engine(), "before_cursor_execute", heard)


def _refill(client: TestClient, folder: str, kind: str, items: list[str]) -> None:
    """Nothing the version has is left, and every image has something else."""
    at = f"/projects/{folder}"
    for label in ("car", "bus", "unused"):
        _ask(client, "DELETE", f"{at}/classes/{label}", params={"delete_annotations": True})
    _ask(client, "POST", f"{at}/classes", json={"classes": ["intruder"]})
    if kind == "keypoints":
        points = [{"name": "top"}, {"name": "foot"}]
        skeleton = {"skeleton": {"name": "stick", "points": points, "edges": [[0, 1]]}}
        _ask(client, "PUT", f"{at}/classes/intruder/schema", json=skeleton)
    shape = {"label": "intruder", **SHAPES[kind]}
    for name in items:
        _save(client, folder, name, [shape])
        guess = {"predictions": [shape | {"confidence": 0.9}]}
        _ask(client, "PUT", f"{at}/images/{name}/predictions", json=guess)


@pytest.fixture(params=KINDS, ids="-".join)
def refilled(client: TestClient, request: pytest.FixtureRequest) -> tuple[str, str, str, list[str]]:
    kind, media = request.param
    if media == "scene" and support.missing_modules():
        pytest.skip("the scenes extra is not installed")
    folder, items = _tagged(client, kind, media)
    _refill(client, folder, kind, items)
    return kind, media, folder, items


def _open(folder: str) -> ProjectRepository:
    return ProjectRepository.open(get_settings().projects_dir / folder)


def _drawn(kind: str) -> list[str]:
    """What the version has on an image, by name; of two masks on the same pixels one is left."""
    return ["car"] if kind == "mask" else ["bus", "car"]


def _labels(repo: ProjectRepository, image_id: int) -> list[str]:
    return [a.label for a in repo.annotations.of_image(image_id)]


def test_no_format_reads_the_labels_of_today(client, refilled, tmp_path) -> None:
    kind, media, folder, _items = refilled
    source = snapshots.snapshot(_open(folder), "v1")
    for name in [name for key, where, name in FORMATS if (key, where) == (kind, media)]:
        if name == "VISIOFIRM_PARQUET" and find_spec("pyarrow") is None:
            continue
        with asked() as live:
            VFExporter(project=source, path=str(tmp_path), format=name).export()
        # project.json has today's fields and columns, read with today's classes; the file has the version's.
        labels = [table for table in live if table != "project_class" or name not in UNIFIED_FORMATS]
        assert labels == [], name
        files = _export(client, folder, name)
        assert files and [member for member, data in files.items() if b"intruder" in data] == [], name


def test_every_part_of_a_snapshot_is_the_versions(refilled) -> None:
    kind, _media, folder, _items = refilled
    repo = _open(folder)
    whole = snapshots.snapshot(repo, "v1")
    ids = [record.image_id for record in repo.images.all()]
    kept = {image_id: _drawn(kind) for image_id in ids[:2]}
    with asked() as live:
        for source in (whole, whole.for_task(whole.tasks.all()[0]), whole.for_task(whole.tasks.all()[0].key)):
            assert source.is_version()
            assert list(source.classes.schemas()) == ["car", "bus", "unused"]
            assert list(source.classes.names_by_task().values()) == [["car", "bus", "unused"]]
            assert [list(held) for held in source.classes.schemas_by_task().values()] == [
                ["car", "bus", "unused"]
            ]
            assert [record.image_id for record in source.images.annotated()] == ids[:2]
            for predictions in (None, False):
                found = source.annotations.by_image(predictions=predictions)
                assert {i: sorted(a.label for a in on) for i, on in found.items()} == kept
            assert source.annotations.by_image(predictions=True) == {}
    assert live == []


def test_comparing_branching_and_merging_read_the_version(client, refilled) -> None:
    kind, _media, folder, items = refilled
    repo = _open(folder)
    ids = [record.image_id for record in repo.images.all()]
    on_each = len(_drawn(kind))
    with asked() as live:
        assert {len(reading.annotations_at(repo, image_id, "v1")) for image_id in ids[:2]} == {on_each}
        assert comparing.diff(repo, "v1", "v1")["summary"]["images_changed"] == 0
        _kind, sha = refs.resolve(repo, "v1")
        assert repo.commits.get(sha).stats["annotations"] == 2 * on_each
        branches.create_branch(repo, "again", "v1")
        assert reading.manifest_of(repo, "again") == reading.manifest_of(repo, "v1")
    assert live == []

    now = comparing.diff(repo, "v1", "main")
    assert now["summary"]["images_changed"] == len(items)
    assert set(now["relabels"]) <= {"car->intruder", "bus->intruder"}

    redrawn = [replace(a, label="lorry") for a in reading.annotations_at(repo, ids[0], "v1")]
    branches.write_branch(repo, "again", ids[0], redrawn)
    committing.commit(repo, "Lorries", branch="again")
    assert merging.plan_merge(repo, "again").conflicts == [items[0]]
    merging.merge(repo, "again", strategy="theirs")
    assert set(_labels(repo, ids[0])) == {"lorry", "intruder"}  # the proposal stays
    assert set(_labels(repo, ids[1])) == {"intruder"}
