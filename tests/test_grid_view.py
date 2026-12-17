"""The image browser's columns, and the layout each person saves per project."""

from __future__ import annotations

import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from visiofirm.config import get_settings
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, VideoRecord

pytestmark = pytest.mark.slow


def _png(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (48, 64, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def api(cache_dir):
    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys = {}
    for name in ("gridowner", "gridviewer"):
        create_user(name.title(), "Grid", name, f"{name}@grid.local", "pw", "acme")
        keys[name] = {"Authorization": f"Bearer {generate_api_key(get_user_by_username(name).id)}"}

    with TestClient(visiofirm.create_app()) as client:
        client.base_url = client.base_url.join("/api/v1/")
        owner = keys["gridowner"]
        org = client.post("orgs", json={"name": "Grid Lab"}, headers=owner).json()["slug"]
        created = client.post(
            "projects",
            json={"name": "Columns", "setup_type": "Bounding Box", "classes": ["car", "dog"], "org": org},
            headers=owner,
        )
        assert created.status_code == 201, created.text
        client.post(
            "projects/Columns/images",
            files=[("files", (f"img{i}.png", _png(i), "image/png")) for i in range(3)],
            headers=owner,
        )
        client.put(f"orgs/{org}/members", json={"username": "gridviewer", "role": "viewer"}, headers=owner)
        yield client, keys


def test_a_page_carries_every_column(api) -> None:
    client, keys = api
    owner = keys["gridowner"]
    box = {"x": 2, "y": 2, "width": 10, "height": 10}
    client.put(
        "projects/Columns/images/img0.png/predictions",
        json={
            "predictions": [
                {"label": "car", **box, "confidence": 0.9},
                {"label": "dog", **box, "confidence": 0.4},
            ],
            "origin": "model:yolo11n",
        },
        headers=owner,
    )
    client.put(
        "projects/Columns/images/img1.png/annotations",
        json={"annotations": [{"label": "dog", **box}]},
        headers=owner,
    )

    items = {
        i["filename"]: i for i in client.get("projects/Columns/images/page", headers=owner).json()["items"]
    }
    predicted, annotated, empty = items["img0.png"], items["img1.png"], items["img2.png"]
    assert (predicted["predictions"], predicted["objects"], predicted["max_confidence"]) == (2, 0, 0.9)
    assert predicted["pre_annotator"] == "model:yolo11n"
    assert predicted["classes"] == ["car", "dog"]
    assert predicted["updated_at"].endswith("+00:00")
    assert (annotated["objects"], annotated["classes"], annotated["annotator"]) == (1, ["dog"], "G.G")
    assert annotated["pre_annotator"] is None
    assert (empty["objects"], empty["predictions"], empty["classes"], empty["updated_at"]) == (0, 0, [], None)


def test_the_layout_is_saved_per_person(api) -> None:
    client, keys = api
    assert client.get("projects/Columns/grid-view", headers=keys["gridowner"]).json() == {
        "columns": [],
        "per_row": None,
        "filter": None,
        "sort": None,
    }
    view = {"columns": ["filename", "status", "pre_annotator"], "per_row": 4, "filter": None, "sort": None}
    # A viewer cannot change the project, but may arrange it for themselves.
    saved = client.put("projects/Columns/grid-view", json=view, headers=keys["gridviewer"])
    assert saved.status_code == 200, saved.text
    assert client.get("projects/Columns/grid-view", headers=keys["gridviewer"]).json() == view
    assert client.get("projects/Columns/grid-view", headers=keys["gridowner"]).json()["columns"] == []


@pytest.mark.parametrize("per_row", [1, 13])
def test_cards_per_row_is_bounded(api, per_row: int) -> None:
    client, keys = api
    response = client.put(
        "projects/Columns/grid-view", json={"columns": [], "per_row": per_row}, headers=keys["gridowner"]
    )
    assert response.status_code == 422


def _walk(client: TestClient, headers: dict[str, str], project: str, sort: str) -> list[str]:
    """Every image, by following the cursor."""
    names: list[str] = []
    params = {"sort": sort, "limit": "4"}
    for _ in range(10):
        page = client.get(f"projects/{project}/images/page", params=params, headers=headers).json()
        names += [item["filename"] for item in page["items"]]
        if page["next_cursor"] is None:
            return names
        params["after"] = page["next_cursor"]
    raise AssertionError(f"the pages never end: {names}")


def test_frames_of_several_videos_are_paged_by_name(api) -> None:
    client, keys = api
    owner = keys["gridowner"]
    body = {"name": "Clips", "setup_type": "Video Detection", "classes": ["car"]}
    assert client.post("projects", json=body, headers=owner).status_code == 201
    repo = ProjectRepository.open(get_settings().projects_dir / "Clips")
    expected = []
    for name in ("a.mp4", "b#1.mp4"):
        path = (repo.videos_dir / name).resolve()
        video = repo.add_video(
            VideoRecord(
                0, path=str(path), name=name, duration=1.0, fps=5.0, frame_count=5, width=64, height=48
            )
        )
        repo.register_frames(video, target_fps=5.0)
        expected += [f"{name}#{number}" for number in range(5)]
    assert _walk(client, owner, "Clips", "name") == expected
    assert _walk(client, owner, "Clips", "-name") == expected[::-1]

    frame = repo.frame_image_id(video, 3)
    box = Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(1, 1, 4, 4))
    repo.replace_annotations(frame, [box], user_id=None)
    (row,) = client.get("projects/Clips/class-balance", headers=owner).json()["classes"]
    assert row["example_image"] == "b#1.mp4"


def test_a_hash_in_an_images_name_is_part_of_it(api) -> None:
    client, keys = api
    owner = keys["gridowner"]
    body = {"name": "Hashes", "setup_type": "Bounding Box", "classes": ["car"]}
    assert client.post("projects", json=body, headers=owner).status_code == 201
    repo = ProjectRepository.open(get_settings().projects_dir / "Hashes")
    repo.add_images([(repo.image_path("shelf#2.png"), 64, 48)])
    box = Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(1, 1, 4, 4))
    repo.replace_annotations(repo.images()[0].image_id, [box], user_id=None)
    (row,) = client.get("projects/Hashes/class-balance", headers=owner).json()["classes"]
    assert row["example_image"] == "shelf#2.png"
