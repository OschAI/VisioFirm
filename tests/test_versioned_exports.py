"""A tag exports the same files for good, whatever the project became since, in every format there is.

Each kind of task gets a project, whose tag is exported before and after a change. The project's name and
description are not the version's: an export carries today's, so they are left out of the comparison.
"""

from __future__ import annotations

import io
import re
import uuid
import zipfile
from collections.abc import Callable, Iterator
from importlib.util import find_spec
from pathlib import Path

import pytest
from conftest import ensure_organisation
from fastapi.testclient import TestClient
from PIL import Image
from scene_fixtures import ply_bytes, room

from visiofirm.annotypes import all_types, export_formats
from visiofirm.config import get_settings
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.services.exports.table import UNIFIED_FORMATS
from visiofirm.services.scenes import converting, support

BOX = [4, 6, 20, 14]
BOX3D = {"cx": 0.5, "cy": 1.2, "cz": 8.0, "length": 4.2, "width": 1.8, "height": 1.5}
SHAPES: dict[str, dict[str, object]] = {
    "box": {"bbox": BOX},
    "obb": {"bbox": BOX, "rotation": 30.0},
    "polygon": {"segmentation": [4, 4, 30, 6, 28, 30, 6, 26]},
    "classification": {},
    "mask": {"mask": {"size": [48, 64], "counts": [100, 200, 2772]}},
    "box3d": {"bbox": BOX, "box3d": BOX3D},
    "keypoints": {"keypoints": [[5, 5, 2], [9, 9, 1]]},
    "polyline": {"points": [[4, 4], [30, 6], [28, 30]]},
    "point": {"points": [[7, 9]]},
    "text_region": {"bbox": BOX, "text": "Exit"},
}
Archive = dict[str, bytes]
FORMATS = [
    (kind.key, media, name)
    for kind in all_types()
    for media in ("image", "scene")
    if (native := export_formats(kind, media))
    for name in [*native, *(UNIFIED_FORMATS if media == "image" else ())]
]


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    import visiofirm
    from visiofirm.accounts.user import generate_api_key, get_user_by_id

    ensure_organisation()
    account = get_user_by_id(1)
    assert account is not None
    with TestClient(visiofirm.create_app()) as found:
        found.headers["Authorization"] = f"Bearer {generate_api_key(account.id)}"
        found.base_url = f"{found.base_url}/api/v1"
        yield found


def _ask(client: TestClient, method: str, path: str, **sent: object):
    answer = client.request(method, path, **sent)
    assert answer.is_success, f"{method} {path}: {answer.text[:500]}"
    return answer


def _tagged(client: TestClient, kind: str, media: str) -> tuple[str, list[str]]:
    """A project with two annotated items of three, tagged v1, and the names of its items."""
    folder = f"Versioned{uuid.uuid4().hex[:8]}"
    preset = SetupType.SCENE_3D if media == "scene" else SetupType.MULTI_TASK
    task = {"key": "it", "type": kind, "classes": ["car", "bus", "unused"]}
    body = {"name": folder, "setup_type": preset.value, "description": f"About {folder}"}
    body |= {"classes": task["classes"]} if media == "scene" else {"tasks": [task]}
    _ask(client, "POST", "/projects", json=body)
    if kind == "keypoints":
        skeleton = {
            "skeleton": {"name": "stick", "points": [{"name": "top"}, {"name": "foot"}], "edges": [[0, 1]]}
        }
        for label in ("car", "bus"):
            _ask(client, "PUT", f"/projects/{folder}/classes/{label}/schema", json=skeleton)
    repo = ProjectRepository.open(get_settings().projects_dir / folder)
    _add_items(repo, media)
    items = [Path(image.path).name for image in repo.images.all()]
    for name in items[:2]:
        _save(client, folder, name, [{"label": "car", **SHAPES[kind]}, {"label": "bus", **SHAPES[kind]}])
    _ask(client, "POST", f"/projects/{folder}/versions/commits", json={"message": "As it was"})
    _ask(client, "POST", f"/projects/{folder}/versions/tags", json={"name": "v1"})
    return folder, items


def _add_items(repo: ProjectRepository, media: str) -> None:
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    for number in range(2 if media == "scene" else 3):
        path = repo.images_dir / f"item{number}.{'ply' if media == 'scene' else 'png'}"
        if media == "scene":
            path.write_bytes(ply_bytes(*room(3_000, seed=number)))
        else:
            Image.new("RGB", (64, 48), (90 * number, 40, 200)).save(path)
        repo.images.add([(str(path.resolve()), *((0, 0) if media == "scene" else (64, 48)))])
        if media == "scene":
            converting.convert(repo, repo.images.named(path.name).image_id, "+z")


def _save(client: TestClient, folder: str, item: str, shapes: list[dict[str, object]]) -> None:
    _ask(client, "PUT", f"/projects/{folder}/images/{item}/annotations", json={"annotations": shapes})


def _export(client: TestClient, folder: str, name: str) -> Archive:
    data = _ask(client, "POST", f"/projects/{folder}/exports", json={"format": name, "ref": "v1"}).content
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {member: _undated(archive.read(member), folder) for member in archive.namelist()}


def _undated(data: bytes, folder: str) -> bytes:
    """Without the moment of the export and today's name and description, which several formats write down."""
    for text in (f"About {folder}", folder, "Another description", "Another name"):
        data = data.replace(text.encode(), b"NAMED")
    return re.sub(rb"\d{4}[-/]\d\d[-/]\d\d([T ]\d\d:\d\d(:\d\d)?(\.\d+)?)?", b"DATE", data)


def _annotations(client: TestClient, folder: str, kind: str, items: list[str]) -> None:
    """One item redrawn, one emptied, and work on what was not annotated."""
    _save(client, folder, items[0], [{"label": "bus", **SHAPES[kind]}])
    _save(client, folder, items[1], [])
    if len(items) > 2:
        _save(client, folder, items[2], [{"label": "car", **SHAPES[kind]}])
    guess = {"label": "car", **SHAPES[kind], "confidence": 0.9}
    _ask(client, "PUT", f"/projects/{folder}/images/{items[1]}/predictions", json={"predictions": [guess]})
    split = {"action": "split", "images": items, "split": "val"}
    _ask(client, "POST", f"/projects/{folder}/images/bulk", json=split)


def _classes(client: TestClient, folder: str, kind: str, items: list[str]) -> None:
    at = f"/projects/{folder}/classes"
    _ask(client, "POST", f"{at}/bus/rename", json={"new_name": "coach"})
    _ask(client, "DELETE", f"{at}/unused")
    _ask(client, "POST", at, json={"classes": ["van"]})
    _ask(client, "PUT", at, json={"classes": ["van", "coach", "car"]})


def _deletion(client: TestClient, folder: str, kind: str, items: list[str]) -> None:
    _ask(client, "DELETE", f"/projects/{folder}/classes/car", params={"delete_annotations": True})


def _merge(client: TestClient, folder: str, kind: str, items: list[str]) -> None:
    _ask(client, "POST", f"/projects/{folder}/classes/merge", json={"sources": ["car"], "target": "bus"})


def _names(client: TestClient, folder: str, kind: str, items: list[str]) -> None:
    changes = {"name": "Another name", "description": "Another description"}
    _ask(client, "PATCH", f"/projects/{folder}/settings", json=changes)


CHANGES: dict[str, Callable[[TestClient, str, str, list[str]], None]] = {
    "annotations": _annotations,
    "classes": _classes,
    "deletion": _deletion,
    "merge": _merge,
    "names": _names,
}


@pytest.fixture(scope="module")
def exported(client: TestClient) -> Callable[[str, str, str], dict[str, tuple[Archive, Archive]]]:
    """The tag in every format, before and after a change; one project for each kind and change."""
    made: dict[tuple[str, str, str], dict[str, tuple[Archive, Archive]]] = {}

    def get(kind: str, media: str, change: str) -> dict[str, tuple[Archive, Archive]]:
        if (kind, media, change) not in made:
            names = [name for key, where, name in FORMATS if (key, where) == (kind, media)]
            if find_spec("pyarrow") is None:
                names = [name for name in names if name != "VISIOFIRM_PARQUET"]
            folder, items = _tagged(client, kind, media)
            before = {name: _export(client, folder, name) for name in names}
            CHANGES[change](client, folder, kind, items)
            made[kind, media, change] = {
                name: (before[name], _export(client, folder, name)) for name in names
            }
        return made[kind, media, change]

    return get


@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize(("kind", "media", "name"), FORMATS)
def test_a_tag_exports_what_it_did_before_the_project_changed(kind, media, name, change, exported) -> None:
    if media == "scene" and support.missing_modules():
        pytest.skip("the scenes extra is not installed")
    found = exported(kind, media, change)
    if name not in found:
        pytest.skip("the parquet extra is not installed")
    before, after = found[name]
    assert list(after) == list(before), "the files in the archive, or their order"
    assert [member for member in before if after[member] != before[member]] == []
