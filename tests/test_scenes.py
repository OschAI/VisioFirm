"""3D Scene projects: reading each format, the converted file, one-click boxes,
refitting, the HTTP API, export, the agent tools, and the install without them.

Every fixture is made here, from :mod:`tests.scene_fixtures`: a floor with a
crate and a drum on it, so the boxes they should get are known.
"""

from __future__ import annotations

import io
import json
import struct
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from scene_fixtures import SOLIDS, camera_scan, ply_bytes, room

from visiofirm.api.v1.media import THUMBNAIL_SIDE, thumbnail_path
from visiofirm.config import get_settings
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Box3D, SetupType
from visiofirm.errors import InferenceFailed, ValidationFailed
from visiofirm.services import scenes

needs_extra = pytest.mark.skipif(bool(scenes.missing_modules()), reason="the scenes extra is not installed")

# The levelled frame of a +z-up file: x' = -y, y' = -z, z' = x.
UP_Z = np.array(scenes.ROTATIONS["+z"])


def _in_file(solid) -> np.ndarray:
    """A solid's centre in the room's own +z-up frame."""
    return np.array([solid.centre[0], solid.centre[1], solid.size[2] / 2])


def _expected(solid) -> tuple[np.ndarray, np.ndarray]:
    """A solid's centre in the levelled frame, and its footprint's two sides, shorter first."""
    return UP_Z @ _in_file(solid), np.sort(solid.size[:2])


def _upright_in_file(box: dict) -> bool:
    """Whether a box stored in the room's frame stands on its floor: its own down is the file's -z."""
    return bool(np.allclose(np.array(Box3D.from_values(box).rotation())[:, 1], [0.0, 0.0, -1.0], atol=1e-6))


# ------------------------------------------------------------------ the light install
def test_without_the_extra_the_type_is_refused_with_the_install_line(monkeypatch) -> None:
    monkeypatch.setattr(scenes, "REQUIRED_MODULES", ("visiofirm_no_such_module",))
    assert scenes.missing_modules() == ["visiofirm_no_such_module"]
    with pytest.raises(ValidationFailed) as refused:
        scenes.require_support()
    assert refused.value.context["hint"] == scenes.INSTALL_HINT


def test_scene_types_store_3d_boxes_and_only_scenes_are_scenes() -> None:
    assert SetupType.SCENE_3D.preset_type == "box3d" and SetupType.SCENE_3D.is_scene
    assert SetupType.BOUNDING_BOX_3D.preset_type == "box3d" and not SetupType.BOUNDING_BOX_3D.is_scene


# ------------------------------------------------------------------ reading
def _write(tmp_path: Path, name: str, payload: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(payload)
    return path


@needs_extra
@pytest.mark.parametrize("ascii", [False, True])
def test_ply_points_with_and_without_colour(tmp_path, ascii) -> None:
    points, colours = room(2_000)
    coloured = scenes.read_scene(_write(tmp_path, "c.ply", ply_bytes(points, colours, ascii=ascii)))
    assert np.allclose(coloured.points, points, atol=1e-5)
    assert np.array_equal(coloured.colours, colours) and coloured.faces is None
    plain = scenes.read_scene(_write(tmp_path, "p.ply", ply_bytes(points, ascii=ascii)))
    assert plain.colours is None and len(plain.points) == len(points)


@needs_extra
def test_rgbd_scans_name_their_colours_diffuse(tmp_path) -> None:
    points, colours = room(500)
    payload = ply_bytes(points, colours).replace(b" red\n", b" diffuse_red\n")
    payload = payload.replace(b" green\n", b" diffuse_green\n").replace(b" blue\n", b" diffuse_blue\n")
    assert np.array_equal(scenes.read_scene(_write(tmp_path, "d.ply", payload)).colours, colours)


def _mesh():
    import trimesh

    mesh = trimesh.creation.box(extents=(2.0, 1.0, 0.5))
    mesh.visual.vertex_colors = np.tile([10, 200, 30, 255], (len(mesh.vertices), 1))
    return mesh


@needs_extra
@pytest.mark.parametrize("suffix", [".ply", ".obj", ".glb", ".stl"])
def test_meshes_keep_their_triangles(tmp_path, suffix) -> None:
    path = tmp_path / f"box{suffix}"
    _mesh().export(path)
    data = scenes.read_scene(path)
    assert data.faces is not None and len(data.faces) >= 12
    assert np.ptp(data.points, axis=0).max() == pytest.approx(2.0)
    if suffix in (".ply", ".glb"):
        assert (data.colours == [10, 200, 30]).all()


@needs_extra
def test_pcd_with_packed_rgb_and_intensity(tmp_path) -> None:
    from pypcd4 import PointCloud

    points, colours = room(1_000)
    packed = PointCloud.encode_rgb(colours)
    cloud = PointCloud.from_xyzirgb_points(np.c_[points, np.linspace(0, 1, len(points)), packed])
    cloud.save(tmp_path / "scan.pcd")
    data = scenes.read_scene(tmp_path / "scan.pcd")
    assert np.allclose(data.points, points, atol=1e-5)
    assert np.array_equal(data.colours, colours) and data.intensity is not None


@needs_extra
@pytest.mark.parametrize("suffix", [".las", ".laz"])
def test_las_and_laz_with_16_bit_colour(tmp_path, suffix) -> None:
    import laspy

    points, colours = room(1_000)
    las = laspy.create(point_format=2, file_version="1.2")
    las.header.scales = [0.001] * 3
    las.x, las.y, las.z = points.T
    las.red, las.green, las.blue = (colours.astype(np.uint16) * 257).T
    las.intensity = np.arange(len(points), dtype=np.uint16)
    las.write(tmp_path / f"scan{suffix}")
    data = scenes.read_scene(tmp_path / f"scan{suffix}")
    assert np.allclose(data.points, points, atol=1e-3)
    assert np.array_equal(data.colours, colours) and len(data.intensity) == len(points)


@needs_extra
def test_a_file_no_reader_understands_is_refused_with_the_reason(tmp_path) -> None:
    with pytest.raises(ValidationFailed) as refused:
        scenes.read_scene(_write(tmp_path, "broken.ply", b"ply\nformat nonsense\n"))
    assert refused.value.context["reason"]


@needs_extra
def test_non_finite_points_of_a_cloud_are_dropped(tmp_path) -> None:
    points, _ = room(100)
    points[:10] = np.nan
    assert len(scenes.read_scene(_write(tmp_path, "nan.ply", ply_bytes(points))).points) == 90


# ------------------------------------------------------------------ the converted file
@needs_extra
def test_the_converted_file_is_the_preview_then_the_rest(tmp_path) -> None:
    points, colours = room(200_000)
    data = scenes.SceneData(points=points.astype(np.float64), colours=colours)
    header, preview, preview_colours = scenes.write_scene(tmp_path / "s.vfs", data, UP_Z)
    assert header.preview_points == scenes.PREVIEW_POINTS and header.points == len(points)
    assert (tmp_path / "s.vfs").stat().st_size == header.size == scenes.read_header(tmp_path / "s.vfs").size
    assert header.up_axis == "+z"
    stored = scenes.read_positions(tmp_path / "s.vfs")
    # Every point is there once, exactly as the file has it: only the view is levelled.
    assert np.array_equal(np.unique(stored, axis=0), np.unique(points.astype(np.float32), axis=0))
    assert np.array_equal(stored[: header.preview_points], preview)
    assert preview_colours is not None and len(preview_colours) == header.preview_points
    assert header.bounds_max[2] == pytest.approx(max(s.size[2] for s in SOLIDS), abs=1e-3)
    assert np.allclose(header.levelled(stored)[:, 1].min(), -header.bounds_max[2], atol=1e-3)


@needs_extra
def test_survey_coordinates_are_moved_near_the_origin(tmp_path) -> None:
    points, _ = room(1_000)
    far = points.astype(np.float64) + [651_000.0, 5_412_000.0, 120.0]
    header, _, _ = scenes.write_scene(tmp_path / "far.vfs", scenes.SceneData(points=far), UP_Z)
    assert header.origin != (0.0, 0.0, 0.0)
    stored = scenes.read_positions(tmp_path / "far.vfs")
    assert np.abs(stored).max() < 10
    # Offsets from the origin, so the file's coordinates come back to the millimetre.
    assert np.allclose(np.sort(stored[:, 0] + header.origin[0]), np.sort(far[:, 0]), atol=1e-3)
    assert header.bounds_min[0] == pytest.approx(far[:, 0].min(), abs=0.1)


@needs_extra
def test_a_box_goes_to_the_levelled_frame_and_back_unchanged(tmp_path) -> None:
    points, _ = room(1_000)
    far = points.astype(np.float64) + [651_000.0, 5_412_000.0, 120.0]
    header, _, _ = scenes.write_scene(tmp_path / "far.vfs", scenes.SceneData(points=far), UP_Z)
    box = Box3D(
        cx=651_001.25, cy=5_412_000.5, cz=120.4, length=0.6, width=0.4, height=0.5, yaw=0.3, pitch=0.1
    )
    back = header.file_box(header.level_box(box))
    assert np.allclose(list(back.as_values().values()), list(box.as_values().values()), atol=1e-6)
    # Level in the levelled frame, it stands on the file's floor: its own down is the file's -z.
    upright = header.file_box(Box3D(cx=0.0, cy=0.0, cz=0.0, length=1.0, width=1.0, height=1.0, yaw=0.4))
    assert _upright_in_file(upright.as_values())


@needs_extra
def test_up_is_read_off_the_floor_of_a_tilted_camera_scan() -> None:
    points, _ = room(200_000)
    scan = camera_scan(points, pitch_degrees=25)
    rotation = scenes.rotation_for(scan.astype(np.float64), ".ply", "auto")
    # The floor ends up level, whatever the file's axes were: its points share one y.
    floor = (scan.astype(np.float64) @ rotation.T)[: len(points) - len(points) // 8 * len(SOLIDS)]
    assert np.ptp(floor[:, 1]) < 0.05
    # And the objects stand up from it: -y is up.
    assert (scan.astype(np.float64) @ rotation.T)[:, 1].min() < floor[:, 1].mean() - 0.8


@needs_extra
def test_a_scan_that_agrees_with_its_format_keeps_that_axis_exactly() -> None:
    points, _ = room(100_000)
    assert np.array_equal(scenes.rotation_for(points.astype(np.float64), ".ply", "auto"), UP_Z)
    assert np.array_equal(
        scenes.rotation_for(points.astype(np.float64), ".obj", "+y"), np.array(scenes.ROTATIONS["+y"])
    )


@needs_extra
def test_without_a_floor_the_format_convention_holds() -> None:
    import trimesh

    corners = trimesh.creation.box(extents=(1.0, 1.0, 1.0)).sample(20_000, seed=0)
    assert scenes.estimated_up(corners) is None
    assert np.array_equal(scenes.rotation_for(corners, ".obj", "auto"), np.array(scenes.ROTATIONS["+y"]))


@needs_extra
def test_the_thumbnail_is_the_scene_from_above(tmp_path) -> None:
    from PIL import Image

    points, colours = room(20_000)
    turned = points @ UP_Z.T
    scenes.write_thumbnail(tmp_path / "t.webp", turned, colours)
    with Image.open(tmp_path / "t.webp") as picture:
        assert max(picture.size) == THUMBNAIL_SIDE
        assert np.asarray(picture).std() > 10


# ------------------------------------------------------------------ one click
@pytest.fixture(scope="module")
def room_frame() -> np.ndarray:
    points, _ = room()
    return (points.astype(np.float64) @ UP_Z.T).astype(np.float32)


@needs_extra
@pytest.mark.parametrize("solid", SOLIDS)
def test_one_click_boxes_the_object_and_not_the_floor(room_frame, solid) -> None:
    from visiofirm.services.scene_fit import click_box

    centre, sides = _expected(solid)
    top = centre - [0, solid.size[2] / 2, 0]
    box = click_box(room_frame, top)
    assert np.allclose([box.cx, box.cy, box.cz], centre, atol=0.02)
    assert np.allclose(sorted((box.width, box.length)), sides, atol=0.02)
    assert box.height == pytest.approx(solid.size[2], abs=0.02)
    assert abs(box.pitch) < 1e-6 and abs(box.roll) < 1e-6


@needs_extra
def test_one_click_levels_the_box_on_a_tilted_scan(room_frame) -> None:
    """A scan whose floor is 20 degrees off the file's up still gets an upright box."""
    from scipy.spatial.transform import Rotation

    from visiofirm.services.scene_fit import click_box

    tilt = Rotation.from_euler("x", 20, degrees=True).as_matrix()
    centre, sides = _expected(SOLIDS[0])
    box = click_box((room_frame @ tilt.T).astype(np.float32), tilt @ (centre - [0, 0.25, 0]))
    assert np.allclose(sorted((box.width, box.length)), sides, atol=0.03)
    assert box.height == pytest.approx(SOLIDS[0].size[2], abs=0.03)
    assert np.allclose([box.cx, box.cy, box.cz], tilt @ centre, atol=0.03)


@needs_extra
def test_a_click_on_bare_floor_finds_no_object(room_frame) -> None:
    from visiofirm.services.scene_fit import click_box

    with pytest.raises(InferenceFailed):
        click_box(room_frame, np.array([2.5, 0.0, -2.5]))


@needs_extra
def test_a_click_that_joins_the_whole_scene_is_refused() -> None:
    """On a scan left on its side no floor is under the click, and the room is all one piece."""
    from visiofirm.services.scene_fit import click_box

    points, _ = room(200_000)
    sideways = points.astype(np.float32)  # the file's +z taken as the box frame's +z: up is sideways
    with pytest.raises(InferenceFailed):
        click_box(sideways, np.array([1.0, 0.5, 0.5]))


@needs_extra
def test_fit_to_points_takes_the_object_and_leaves_the_floor(room_frame) -> None:
    from visiofirm.services.scene_fit import fit_to_points

    centre, sides = _expected(SOLIDS[0])
    loose = Box3D(cx=centre[0] + 0.05, cy=centre[1], cz=centre[2], width=0.6, length=0.8, height=0.7, yaw=0.0)
    fitted = fit_to_points(room_frame, loose)
    assert np.allclose(sorted((fitted.width, fitted.length)), sides, atol=0.02)
    assert fitted.height == pytest.approx(SOLIDS[0].size[2], abs=0.03)
    assert np.allclose([fitted.cx, fitted.cz], centre[[0, 2]], atol=0.02)


# ------------------------------------------------------------------ the API
@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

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
    if scenes.missing_modules():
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
    monkeypatch.setattr(scenes, "REQUIRED_MODULES", ("visiofirm_no_such_module",))
    refused = client.post("/projects", json={"name": "NoScenes", "setup_type": "3D Scene", "classes": ["a"]})
    assert refused.status_code == 400 and scenes.INSTALL_HINT in refused.text


def test_scenes_are_converted_in_the_background_and_streamed(client, project) -> None:
    info = _ready(client, project, "room.ply")
    assert info["ready"] and info["points"] == 160_000 and info["preview_points"] == scenes.PREVIEW_POINTS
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


def test_a_thumbnail_waits_for_its_scene(client, project) -> None:
    """A grid opened while a scene is converted gets an empty pixel it can ask for again, not an error."""
    _ready(client, project, "room.ply")
    repo = ProjectRepository.open(get_settings().projects_dir / project)
    drawn = thumbnail_path(repo, repo.require_image(repo.image_path("room.ply")).image_id)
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
        scenes, "schedule", lambda jobs, repo, image_id, up_axis="auto": scheduled.append(image_id)
    )
    again = client.get(f"/projects/{project}/scenes/torn.ply").json()
    assert again["error"] == info["error"] and again["job"] is None and scheduled == []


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
    assert nowhere.status_code >= 400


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
    assert np.allclose(np.reshape(flipped.json()["rotation"], (3, 3)), scenes.FLIP @ UP_Z)
    after = client.get(flipped.json()["data_url"].removeprefix("/api/v1")).content
    # Only the header's rotation changed: every point is where it was.
    assert after[scenes.HEADER.size :] == before[scenes.HEADER.size :]
    again = client.post(f"/projects/{project}/scenes/room.ply/up", json={"up": "auto"}).json()
    assert again["up_axis"] == "+z" and np.allclose(np.reshape(again["rotation"], (3, 3)), UP_Z)
    stored = client.get(f"/projects/{project}/images/room.ply/annotations").json()["annotations"]
    assert [a["box3d"] for a in stored] == [{**box, "pitch": 0.0, "roll": 0.0}]


def test_a_scene_converted_by_an_older_version_is_converted_again(client, project) -> None:
    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.storage import local_path

    _ready(client, project, "room.ply")
    repo = ProjectRepository.of(project_root(project))
    image = repo.require_image(repo.image_path("room.ply"))
    converted = scenes.converted_path(repo, image.image_id)
    upload = Path(local_path(image.path))
    original = upload.read_bytes()
    with converted.open("r+b") as sink:  # what VisioFirm wrote before the points kept their coordinates
        sink.seek(4)
        sink.write(struct.pack("<I", 1))
    assert not scenes.is_current(converted)
    info = _ready(client, project, "room.ply")
    assert info["ready"] and info["up_axis"] == "+z" and scenes.is_current(converted)
    data = client.get(info["data_url"].removeprefix("/api/v1")).content
    assert struct.unpack("<I", data[4:8])[0] == scenes.VERSION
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
    from visiofirm.api.deps import open_project
    from visiofirm.api.v1.media import thumbnail_path
    from visiofirm.models.user import get_user_by_username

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
