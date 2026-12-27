"""3D scenes without the API: the install without the extra, reading each format, the converted file
and one-click boxes."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from scene_fixtures import SOLIDS, camera_scan, ply_bytes, room
from scene_frames import UP_Z, _expected, _upright_in_file, needs_extra

from visiofirm.domain import Box3D, SetupType
from visiofirm.errors import NothingThere, ValidationFailed
from visiofirm.services.scenes import fitting, levelling, reading, stored, support, views
from visiofirm.storage import THUMBNAIL_SIDE


# ------------------------------------------------------------------ the light install
def test_without_the_extra_the_type_is_refused_with_the_install_line(monkeypatch) -> None:
    monkeypatch.setattr(support, "REQUIRED_MODULES", ("visiofirm_no_such_module",))
    assert support.missing_modules() == ["visiofirm_no_such_module"]
    with pytest.raises(ValidationFailed) as refused:
        support.require_support()
    assert refused.value.context["hint"] == support.INSTALL_HINT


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
    coloured = reading.read_scene(_write(tmp_path, "c.ply", ply_bytes(points, colours, ascii=ascii)))
    assert np.allclose(coloured.points, points, atol=1e-5)
    assert np.array_equal(coloured.colours, colours) and coloured.faces is None
    plain = reading.read_scene(_write(tmp_path, "p.ply", ply_bytes(points, ascii=ascii)))
    assert plain.colours is None and len(plain.points) == len(points)


@needs_extra
def test_rgbd_scans_name_their_colours_diffuse(tmp_path) -> None:
    points, colours = room(500)
    payload = ply_bytes(points, colours).replace(b" red\n", b" diffuse_red\n")
    payload = payload.replace(b" green\n", b" diffuse_green\n").replace(b" blue\n", b" diffuse_blue\n")
    assert np.array_equal(reading.read_scene(_write(tmp_path, "d.ply", payload)).colours, colours)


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
    data = reading.read_scene(path)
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
    data = reading.read_scene(tmp_path / "scan.pcd")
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
    data = reading.read_scene(tmp_path / f"scan{suffix}")
    assert np.allclose(data.points, points, atol=1e-3)
    assert np.array_equal(data.colours, colours) and len(data.intensity) == len(points)


@needs_extra
def test_a_file_no_reader_understands_is_refused_with_the_reason(tmp_path) -> None:
    with pytest.raises(ValidationFailed) as refused:
        reading.read_scene(_write(tmp_path, "broken.ply", b"ply\nformat nonsense\n"))
    assert refused.value.context["reason"]


@needs_extra
def test_non_finite_points_of_a_cloud_are_dropped(tmp_path) -> None:
    points, _ = room(100)
    points[:10] = np.nan
    assert len(reading.read_scene(_write(tmp_path, "nan.ply", ply_bytes(points))).points) == 90


# ------------------------------------------------------------------ the converted file
@needs_extra
def test_the_converted_file_is_the_preview_then_the_rest(tmp_path) -> None:
    points, colours = room(200_000)
    data = reading.SceneData(points=points.astype(np.float64), colours=colours)
    header, preview, preview_colours = stored.write_scene(tmp_path / "s.vfs", data, UP_Z)
    assert header.preview_points == stored.PREVIEW_POINTS and header.points == len(points)
    assert (tmp_path / "s.vfs").stat().st_size == header.size == stored.read_header(tmp_path / "s.vfs").size
    assert header.up_axis == "+z"
    positions = stored.read_positions(tmp_path / "s.vfs")
    # Every point is there once, exactly as the file has it: only the view is levelled.
    assert np.array_equal(np.unique(positions, axis=0), np.unique(points.astype(np.float32), axis=0))
    assert np.array_equal(positions[: header.preview_points], preview)
    assert preview_colours is not None and len(preview_colours) == header.preview_points
    assert header.bounds_max[2] == pytest.approx(max(s.size[2] for s in SOLIDS), abs=1e-3)
    assert np.allclose(header.levelled(positions)[:, 1].min(), -header.bounds_max[2], atol=1e-3)


@needs_extra
def test_survey_coordinates_are_moved_near_the_origin(tmp_path) -> None:
    points, _ = room(1_000)
    far = points.astype(np.float64) + [651_000.0, 5_412_000.0, 120.0]
    header, _, _ = stored.write_scene(tmp_path / "far.vfs", reading.SceneData(points=far), UP_Z)
    assert header.origin != (0.0, 0.0, 0.0)
    positions = stored.read_positions(tmp_path / "far.vfs")
    assert np.abs(positions).max() < 10
    # Offsets from the origin, so the file's coordinates come back to the millimetre.
    assert np.allclose(np.sort(positions[:, 0] + header.origin[0]), np.sort(far[:, 0]), atol=1e-3)
    assert header.bounds_min[0] == pytest.approx(far[:, 0].min(), abs=0.1)


@needs_extra
def test_a_box_goes_to_the_levelled_frame_and_back_unchanged(tmp_path) -> None:
    points, _ = room(1_000)
    far = points.astype(np.float64) + [651_000.0, 5_412_000.0, 120.0]
    header, _, _ = stored.write_scene(tmp_path / "far.vfs", reading.SceneData(points=far), UP_Z)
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
    rotation = levelling.rotation_for(scan.astype(np.float64), ".ply", "auto")
    # The floor ends up level, whatever the file's axes were: its points share one y.
    floor = (scan.astype(np.float64) @ rotation.T)[: len(points) - len(points) // 8 * len(SOLIDS)]
    assert np.ptp(floor[:, 1]) < 0.05
    # And the objects stand up from it: -y is up.
    assert (scan.astype(np.float64) @ rotation.T)[:, 1].min() < floor[:, 1].mean() - 0.8


@needs_extra
def test_a_scan_that_agrees_with_its_format_keeps_that_axis_exactly() -> None:
    points, _ = room(100_000)
    assert np.array_equal(levelling.rotation_for(points.astype(np.float64), ".ply", "auto"), UP_Z)
    assert np.array_equal(
        levelling.rotation_for(points.astype(np.float64), ".obj", "+y"), np.array(levelling.ROTATIONS["+y"])
    )


@needs_extra
def test_without_a_floor_the_format_convention_holds() -> None:
    import trimesh

    corners = trimesh.creation.box(extents=(1.0, 1.0, 1.0)).sample(20_000, seed=0)
    assert levelling.estimated_up(corners) is None
    assert np.array_equal(
        levelling.rotation_for(corners, ".obj", "auto"), np.array(levelling.ROTATIONS["+y"])
    )


@needs_extra
def test_the_thumbnail_is_the_scene_from_above(tmp_path) -> None:
    from PIL import Image

    points, colours = room(20_000)
    turned = points @ UP_Z.T
    views.write_thumbnail(tmp_path / "t.webp", turned, colours)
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

    centre, sides = _expected(solid)
    top = centre - [0, solid.size[2] / 2, 0]
    box = fitting.click_box(room_frame, top)
    assert np.allclose([box.cx, box.cy, box.cz], centre, atol=0.02)
    assert np.allclose(sorted((box.width, box.length)), sides, atol=0.02)
    assert box.height == pytest.approx(solid.size[2], abs=0.02)
    assert abs(box.pitch) < 1e-6 and abs(box.roll) < 1e-6


@needs_extra
@pytest.mark.parametrize("points", [6_000, 30_000])
@pytest.mark.parametrize("solid", SOLIDS)
def test_one_click_boxes_an_object_whose_points_are_far_apart(solid, points) -> None:
    """A scan from a car has centimetres between its points: one click gave a box of one centimetre."""
    sparse = room(points)[0] @ UP_Z.T
    centre, sides = _expected(solid)
    box = fitting.click_box(sparse.astype(np.float32), centre - [0, solid.size[2] / 2, 0])
    assert np.allclose([box.cx, box.cy, box.cz], centre, atol=0.05)
    assert np.allclose(sorted((box.width, box.length)), sides, atol=0.08)
    assert box.height == pytest.approx(solid.size[2], abs=0.08)


@needs_extra
def test_a_few_points_on_their_own_get_no_box(room_frame) -> None:
    alone = np.array([2.0, -1.5, -2.0])
    beside = alone + np.array([[0, 0, 0], [0.004, 0, 0], [0, 0.004, 0]])
    with pytest.raises(NothingThere):
        fitting.click_box(np.vstack([room_frame, beside]).astype(np.float32), alone)


@needs_extra
def test_one_click_levels_the_box_on_a_tilted_scan(room_frame) -> None:
    """A scan whose floor is 20 degrees off the file's up still gets an upright box."""
    from scipy.spatial.transform import Rotation

    tilt = Rotation.from_euler("x", 20, degrees=True).as_matrix()
    centre, sides = _expected(SOLIDS[0])
    box = fitting.click_box((room_frame @ tilt.T).astype(np.float32), tilt @ (centre - [0, 0.25, 0]))
    assert np.allclose(sorted((box.width, box.length)), sides, atol=0.03)
    assert box.height == pytest.approx(SOLIDS[0].size[2], abs=0.03)
    assert np.allclose([box.cx, box.cy, box.cz], tilt @ centre, atol=0.03)


@needs_extra
def test_a_click_on_bare_floor_finds_no_object(room_frame) -> None:

    with pytest.raises(NothingThere):
        fitting.click_box(room_frame, np.array([2.5, 0.0, -2.5]))


@needs_extra
def test_a_click_that_joins_the_whole_scene_is_refused() -> None:
    """On a scan left on its side no floor is under the click, and the room is all one piece."""

    points, _ = room(200_000)
    sideways = points.astype(np.float32)  # the file's +z taken as the box frame's +z: up is sideways
    with pytest.raises(NothingThere):
        fitting.click_box(sideways, np.array([1.0, 0.5, 0.5]))


@needs_extra
def test_fit_to_points_takes_the_object_and_leaves_the_floor(room_frame) -> None:

    centre, sides = _expected(SOLIDS[0])
    loose = Box3D(cx=centre[0] + 0.05, cy=centre[1], cz=centre[2], width=0.6, length=0.8, height=0.7, yaw=0.0)
    fitted = fitting.fit_to_points(room_frame, loose)
    assert np.allclose(sorted((fitted.width, fitted.length)), sides, atol=0.02)
    assert fitted.height == pytest.approx(SOLIDS[0].size[2], abs=0.03)
    assert np.allclose([fitted.cx, fitted.cz], centre[[0, 2]], atol=0.02)
