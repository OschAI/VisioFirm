"""3D Scene projects over the HTTP API: conversion, one-click boxes, export and the agent tools.

Every fixture is made here, from :mod:`scene_fixtures`."""

from __future__ import annotations

import errno
import io
import json
import struct
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from scene_fixtures import SOLIDS, ply_bytes, room
from scene_frames import UP_Z, _expected, _in_file, _upright_in_file

from visiofirm.config import get_settings
from visiofirm.core.clouds import SCENE_HEADER, SCENE_VERSION
from visiofirm.db.repository import ProjectRepository
from visiofirm.services.scenes import converting, levelling, stored, support
from visiofirm.storage import thumbnail_path


# ------------------------------------------------------------------ the API
@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Scene", "Maker", "sceneuser", "scene@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("sceneuser").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


# A mesh whose one face names a vertex it does not have.
TORN_MESH = (
    b"ply\nformat ascii 1.0\nelement vertex 3\nproperty float x\nproperty float y\nproperty float z\n"
    b"element face 1\nproperty list uchar int vertex_indices\nend_header\n"
    b"0 0 0\n1 0 0\n0 1 0\n3 0 1 7\n"
)


def _upload(client, files: dict[str, bytes]) -> str:
    upload = client.post("/uploads").json()["upload_id"]
    for i, (name, data) in enumerate(files.items()):
        client.put(
            f"/uploads/{upload}/chunks",
            files={"chunk": (name, data)},
            data={"file_id": f"f{i}", "chunk_index": 0},
        )
        assert (
            client.post(
                f"/uploads/{upload}/files", data={"file_id": f"f{i}", "filename": name, "total_chunks": 1}
            ).status_code
            == 200
        )
    return upload


def _ready(client, project: str, name: str) -> dict:
    for _ in range(200):
        info = client.get(f"/projects/{project}/scenes/{name}").json()
        if info["ready"] or info["error"]:
            return info
        time.sleep(0.05)
    raise AssertionError(f"{name} was never converted")


@pytest.fixture(scope="module")
def project(client) -> str:
    if support.missing_modules():
        pytest.skip("the scenes extra is not installed")
    points, colours = room(160_000)
    upload = _upload(
        client,
        {
            "room.ply": ply_bytes(points, colours),
            "broken.ply": b"ply\nformat nonsense\n",
            "torn.ply": TORN_MESH,
        },
    )
    made = client.post(
        "/projects",
        json={"name": "Rooms", "setup_type": "3D Scene", "classes": ["crate", "drum"], "upload_id": upload},
    )
    assert made.status_code == 201, made.text
    return made.json()["name"]


def test_without_the_extra_a_scene_project_is_not_created(client, monkeypatch) -> None:
    monkeypatch.setattr(support, "REQUIRED_MODULES", ("visiofirm_no_such_module",))
    refused = client.post("/projects", json={"name": "NoScenes", "setup_type": "3D Scene", "classes": ["a"]})
    assert refused.status_code == 400 and support.INSTALL_HINT in refused.text


def test_scenes_are_converted_in_the_background_and_streamed(client, project) -> None:
    info = _ready(client, project, "room.ply")
    assert info["ready"] and info["points"] == 160_000 and info["preview_points"] == stored.PREVIEW_POINTS
    assert info["up_axis"] == "+z" and info["colour"] and not info["intensity"]
    assert np.allclose(np.reshape(info["rotation"], (3, 3)), UP_Z)
    data = client.get(info["data_url"].removeprefix("/api/v1"))
    assert data.status_code == 200 and len(data.content) == info["bytes"] and data.content[:4] == b"VFSC"
    again = client.get(
        info["data_url"].removeprefix("/api/v1"), headers={"If-None-Match": data.headers["etag"]}
    )
    assert again.status_code == 304
    thumbnail = client.get(f"/projects/{project}/images/room.ply/thumbnail")
    assert thumbnail.status_code == 200


def test_a_scene_has_no_picture_to_draw_on_or_to_look_into(client, project) -> None:
    """It was an unexpected error, with an incident."""
    image = f"/projects/{project}/images/room.ply"
    for answer in (client.get(f"{image}/render"), client.post(f"{image}/depth", json={})):
        assert answer.status_code == 400 and "a 3D scene, not a picture" in answer.json()["detail"], (
            answer.text
        )


def test_a_thumbnail_waits_for_its_scene(client, project) -> None:
    """A grid opened while a scene is converted gets an empty pixel it can ask for again, not an error."""
    _ready(client, project, "room.ply")
    repo = ProjectRepository.open(get_settings().projects_dir / project)
    drawn = thumbnail_path(repo, repo.images.named("room.ply").image_id)
    kept = drawn.read_bytes()
    drawn.unlink()
    url = f"/projects/{project}/images/room.ply/thumbnail"
    waiting = client.get(url)
    assert waiting.status_code == 202 and waiting.headers["cache-control"] == "no-store"
    assert Image.open(io.BytesIO(waiting.content)).size == (1, 1)
    drawn.write_bytes(kept)
    assert client.get(url).content == kept


def test_a_file_that_cannot_be_read_says_why(client, project) -> None:
    info = _ready(client, project, "broken.ply")
    assert not info["ready"] and info["error"].startswith("Could not read the 3D file")


def test_a_scene_that_fails_to_convert_any_other_way_says_why_and_is_not_retried(
    client, project, monkeypatch
) -> None:
    info = _ready(client, project, "torn.ply")
    assert not info["ready"] and info["error"].startswith("Could not convert this scene: IndexError")
    scheduled: list[int] = []
    monkeypatch.setattr(
        converting, "schedule", lambda jobs, repo, image_id, up_axis="auto": scheduled.append(image_id)
    )
    again = client.get(f"/projects/{project}/scenes/torn.ply").json()
    assert again["error"] == info["error"] and again["job"] is None and scheduled == []


def test_a_full_disk_is_noted_without_the_place(client, project, monkeypatch) -> None:
    _ready(client, project, "room.ply")
    repo = ProjectRepository.open(get_settings().projects_dir / project)
    image_id = repo.images.named("room.ply").image_id

    def full(*_args: object) -> None:
        raise OSError(errno.ENOSPC, "No space left on device", "/srv/secret-place")

    with monkeypatch.context() as patch, pytest.raises(OSError, match="No space"):
        patch.setattr(converting, "write_scene", full)
        converting.convert(repo, image_id)
    note = converting.failure_path(repo, image_id)
    assert "disk space" in note.read_text() and "/srv" not in note.read_text()
    converting.convert(repo, image_id)
    assert not note.exists()


def test_click_and_fit_answer_in_the_file_frame(client, project) -> None:
    _ready(client, project, "room.ply")
    centre, sides = _in_file(SOLIDS[0]), np.sort(SOLIDS[0].size[:2])
    clicked = client.post(
        f"/projects/{project}/scenes/room.ply/click-box", json={"point": (centre + [0, 0, 0.25]).tolist()}
    )
    assert clicked.status_code == 200, clicked.text
    box = clicked.json()
    assert np.allclose([box["cx"], box["cy"], box["cz"]], centre, atol=0.02)
    assert np.allclose(sorted((box["width"], box["length"])), sides, atol=0.03) and _upright_in_file(box)
    loose = {**box, "width": box["width"] + 0.2, "length": box["length"] + 0.2}
    fitted = client.post(f"/projects/{project}/scenes/room.ply/fit-box", json=loose).json()
    assert np.allclose(sorted((fitted["width"], fitted["length"])), sides, atol=0.03)
    assert np.allclose([fitted["cx"], fitted["cy"], fitted["cz"]], centre, atol=0.02)
    nowhere = client.post(f"/projects/{project}/scenes/room.ply/click-box", json={"point": [-2.5, 2.5, 0]})
    assert nowhere.status_code == 422 and nowhere.json()["error"] == "nothing_there", nowhere.text


def test_levelling_the_view_again_leaves_points_and_boxes_where_they_were(client, project) -> None:
    info = _ready(client, project, "room.ply")
    box = {"cx": -0.5, "cy": -0.25, "cz": 1.0, "length": 0.6, "width": 0.4, "height": 0.5, "yaw": 0.25}
    saved = client.put(
        f"/projects/{project}/images/room.ply/annotations",
        json={"annotations": [{"label": "crate", "box3d": box}]},
    )
    assert saved.status_code == 200, saved.text
    before = client.get(info["data_url"].removeprefix("/api/v1")).content
    flipped = client.post(f"/projects/{project}/scenes/room.ply/up", json={"up": "flip"})
    assert flipped.status_code == 200, flipped.text
    assert np.allclose(np.reshape(flipped.json()["rotation"], (3, 3)), levelling.FLIP @ UP_Z)
    after = client.get(flipped.json()["data_url"].removeprefix("/api/v1")).content
    # Only the header's rotation changed: every point is where it was.
    assert after[SCENE_HEADER.size :] == before[SCENE_HEADER.size :]
    again = client.post(f"/projects/{project}/scenes/room.ply/up", json={"up": "auto"}).json()
    assert again["up_axis"] == "+z" and np.allclose(np.reshape(again["rotation"], (3, 3)), UP_Z)
    stored = client.get(f"/projects/{project}/images/room.ply/annotations").json()["annotations"]
    assert [a["box3d"] for a in stored] == [{**box, "pitch": 0.0, "roll": 0.0}]


def test_a_scene_converted_by_an_older_version_is_converted_again(client, project) -> None:
    from visiofirm.accounts.access import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.storage import local_path

    _ready(client, project, "room.ply")
    repo = ProjectRepository.of(project_root(project))
    image = repo.images.named("room.ply")
    converted = stored.converted_path(repo, image.image_id)
    upload = Path(local_path(image.path))
    original = upload.read_bytes()
    with converted.open("r+b") as sink:  # what VisioFirm wrote before the points kept their coordinates
        sink.seek(4)
        sink.write(struct.pack("<I", 1))
    assert not stored.is_current(converted)
    info = _ready(client, project, "room.ply")
    assert info["ready"] and info["up_axis"] == "+z" and stored.is_current(converted)
    data = client.get(info["data_url"].removeprefix("/api/v1")).content
    assert struct.unpack("<I", data[4:8])[0] == SCENE_VERSION
    assert upload.read_bytes() == original


def test_export_carries_each_scene_frame_and_its_boxes_as_drawn(client, project) -> None:
    _ready(client, project, "room.ply")
    box = {"cx": -0.5, "cy": -0.25, "cz": 0.25, "length": 0.6, "width": 0.4, "height": 0.5, "yaw": 0.0}
    client.put(
        f"/projects/{project}/images/room.ply/annotations",
        json={"annotations": [{"label": "crate", "box3d": box}]},
    )
    for fmt, labels in (("KITTI_3D", "train/label_2/room.txt"), ("NUSCENES", "train/sample_annotation.json")):
        response = client.post(
            f"/projects/{project}/exports",
            json={"format": fmt, "split_choices": ["train"], "split_ratios": {"train": 100}},
        )
        assert response.status_code == 200, response.text
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            names = set(archive.namelist())
            frames = json.loads(archive.read("scenes.json"))
            readme = archive.read("README.txt").decode()
            written = archive.read(labels).decode()
        assert labels in names
        assert frames["room.ply"]["up_axis"] == "+z" and np.allclose(frames["room.ply"]["rotation"], UP_Z)
        # The box as it was drawn, in the file's frame, to the last digit.
        assert frames["room.ply"]["boxes"] == [{"label": "crate", **box, "pitch": 0.0, "roll": 0.0}]
        assert "monocularly" not in readme and "scenes.json" in readme
        if fmt == "KITTI_3D":
            # In the levelled frame, (-y, -z, x) of the file's: its base on the floor, at y = 0.
            assert written.split()[11:14] == ["0.25", "0.0", "-0.5"]
    refused = client.post(
        f"/projects/{project}/exports",
        json={"format": "YOLO", "split_choices": ["train"], "split_ratios": {"train": 100}},
    )
    assert refused.status_code == 400


def test_the_agent_sees_boxes_and_fits_them(client, project) -> None:
    _ready(client, project, "room.ply")

    def call(tool: str, **arguments):
        out = client.post(
            f"/agent/tools/{tool}", json={"arguments": {"project": project, **arguments}}
        ).json()
        assert not out["isError"], (tool, out["content"][0]["text"])
        return out

    view = call("view_scene", image="room.ply")
    assert view["content"][1]["mimeType"] == "image/jpeg" and view["structuredContent"]["points"] == 160_000
    centre, sides = _expected(SOLIDS[1])
    made = call("scene_box", image="room.ply", point=[centre[0], centre[2]], save_as_prediction="drum")
    box = made["structuredContent"]["box3d"]
    assert np.allclose(sorted((box["width"], box["length"])), sides, atol=0.03)
    assert made["structuredContent"]["saved_as_prediction"]
    fitted = call("fit_scene_box", image="room.ply", box3d={**box, "height": box["height"] + 0.3})
    assert fitted["structuredContent"]["box3d"]["height"] == pytest.approx(SOLIDS[1].size[2], abs=0.03)
    photo_only = client.post(
        "/agent/tools/view_image", json={"arguments": {"project": project, "image": "room.ply"}}
    ).json()
    assert photo_only["isError"]


def test_a_scene_card_shows_the_clip_until_a_thumbnail_is_drawn(client, project) -> None:
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.access import open_project
    from visiofirm.accounts.user import get_user_by_username

    _ready(client, project, "room.ply")
    with TestClient(visiofirm.create_app()) as browser:
        signed_in = browser.post("/auth/login", data={"identifier": "sceneuser", "password": "pw"})
        browser.cookies.set("access_token", signed_in.cookies.get("access_token"))

        def card() -> str:
            page = browser.get("/dashboard/").text
            return page[page.index(f'data-project="{project}"') :].split('class="project-info"')[0]

        drawn = card()
        assert "/images/room.ply/thumbnail" in drawn and "scene3d_logo.mp4" not in drawn
        # Right after an import nothing is drawn yet: the card plays the clip and
        # asks for no thumbnail that would fail.
        repo = open_project(project, get_user_by_username("sceneuser"), write=False)
        thumbs = list(thumbnail_path(repo, 1).parent.glob("*.webp"))
        aside = [p.rename(p.with_suffix(".aside")) for p in thumbs]
        try:
            waiting = card()
            assert "scene3d_logo.mp4" in waiting and "/thumbnail" not in waiting
        finally:
            for p in aside:
                p.rename(p.with_suffix(".webp"))
