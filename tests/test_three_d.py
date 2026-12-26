"""3D boxes: geometry, storage and depth."""

from __future__ import annotations

import math
import struct

import box3d_fixtures
import numpy as np
import pytest
from box3d_fixtures import BOX, BOX3D_TASK

from visiofirm.annotypes import get_type
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.inference.depth import DepthMap, Intrinsics
from visiofirm.schemas import AnnotationIn
from visiofirm.services.depth.clouds import Cloud, cloud_rotation, pack

project = box3d_fixtures.project


# ------------------------------------------------------------------ geometry
def test_a_box_must_have_extent_and_sit_in_front_of_the_camera() -> None:
    with pytest.raises(ValidationFailed):
        Box3D(cx=0, cy=0, cz=5, length=0, width=1, height=1)
    behind = {"cx": 0, "cy": 0, "cz": -1, "length": 1, "width": 1, "height": 1}
    with pytest.raises(ValidationFailed):
        AnnotationIn(label="car", box3d=behind).to_domain(BOX3D_TASK, "image")
    # A scene has no camera: its boxes go wherever its points are.
    assert AnnotationIn(label="car", box3d=behind).to_domain(BOX3D_TASK, "scene").box3d.cz == -1


def test_corners_are_eight_and_respect_yaw() -> None:
    upright = Box3D(cx=0, cy=0, cz=5, length=4, width=2, height=1)
    assert len(upright.corners()) == 8
    xs = [corner[0] for corner in upright.corners()]
    zs = [corner[2] for corner in upright.corners()]
    assert max(xs) == pytest.approx(1.0) and max(zs) == pytest.approx(7.0)

    # A quarter turn swaps which axis the length runs along.
    turned = Box3D(cx=0, cy=0, cz=5, length=4, width=2, height=1, yaw=math.pi / 2)
    assert max(corner[0] for corner in turned.corners()) == pytest.approx(2.0)


# ------------------------------------------------------------------- storage
def test_a_3d_box_round_trips_through_the_database(project: ProjectRepository) -> None:
    image = project.images.all()[0]
    annotation = Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=BOX, box=BBox(10, 20, 100, 60))
    project.annotations.replace(image.image_id, [annotation], user_id=1)

    stored = project.annotations.of_image(image.image_id)[0]
    assert stored.kind is AnnotationKind.BOX3D
    assert stored.box3d == BOX
    # The 2D footprint survives alongside it; the exporters want both.
    assert stored.box is not None and stored.box.width == pytest.approx(100)


def test_the_preset_task_decides_the_geometry() -> None:
    assert get_type(SetupType.BOUNDING_BOX_3D.preset_type).kind is AnnotationKind.BOX3D
    assert get_type(SetupType.BOUNDING_BOX.preset_type).kind is AnnotationKind.RECT


# --------------------------------------------------------------------- depth
def test_png16_storage_round_trips_within_one_quantisation_step() -> None:
    """The error a 16-bit map can have is the scene's depth range over 65535.

    For a ten-metre scene that is 0.15 mm, which is finer than the estimate
    the number came from -- which is the argument for storing it this way.
    """
    rng = np.random.default_rng(1)
    original = DepthMap(data=(rng.random((40, 60)) * 9 + 1).astype(np.float32), model="test")
    raw, low, high = original.to_png16()
    assert raw.dtype == np.uint16

    recovered = DepthMap.from_png16(raw, low, high, "test")
    # float32 rounding can land the worst case a hair over the exact step.
    step = (high - low) / 65535
    assert float(np.abs(recovered.data - original.data).max()) == pytest.approx(step, rel=1e-3)
    assert step < 2e-4


def test_pixels_the_model_could_not_judge_survive_the_cache_as_invalid() -> None:
    """Sky has no depth, and MoGe says so rather than guessing.

    Zero is reserved in the 16-bit map for "no estimate". Without that the sky
    clamped onto the far plane and the point cloud grew a wall across the
    horizon.
    """
    data = np.full((8, 8), 5.0, dtype=np.float32)
    data[0, :] = np.inf
    original = DepthMap(data=data, model="test")

    raw, low, high = original.to_png16()
    assert (raw[0, :] == 0).all(), "invalid pixels must encode as zero"
    assert (raw[1:, :] > 0).all(), "valid pixels must not collide with the reserved value"

    recovered = DepthMap.from_png16(raw, low, high, "test")
    assert not recovered.valid[0, :].any()
    assert recovered.valid[1:, :].all()
    assert recovered.data[1:, :] == pytest.approx(5.0, abs=1e-3)


def test_invalid_pixels_are_left_out_of_the_point_cloud() -> None:
    data = np.full((4, 6), 2.0, dtype=np.float32)
    data[0, :] = np.inf
    depth = DepthMap(data=data, model="test")
    colours = np.zeros((4, 6, 3), dtype=np.uint8)

    points, rgb = depth.unproject(colours, Intrinsics.assumed(6, 4))
    assert len(points) == 3 * 6 and len(rgb) == len(points)
    assert np.isfinite(points).all()


def test_an_inferred_camera_is_carried_on_the_depth_map() -> None:
    """What makes MoGe worth the weight: the focal length is measured, not assumed."""
    camera = Intrinsics(fx=900.0, fy=900.0, cx=479.5, cy=269.5)
    depth = DepthMap(data=np.full((540, 960), 3.0, dtype=np.float32), model="moge-2-vitl", intrinsics=camera)
    assert depth.intrinsics is camera
    assert depth.intrinsics.hfov_degrees == pytest.approx(56.1, abs=0.1)
    # And the default stays absent for a backend that infers nothing.
    assert DepthMap(data=depth.data, model="yolo26n-depth.pt").intrinsics is None


def test_unprojection_puts_the_principal_point_on_the_optical_axis() -> None:
    depth = DepthMap(data=np.full((21, 31), 4.0, dtype=np.float32), model="test")
    intrinsics = Intrinsics.assumed(31, 21, hfov_degrees=60)
    colours = np.zeros((21, 31, 3), dtype=np.uint8)

    points, rgb = depth.unproject(colours, intrinsics)
    assert points.shape == (21 * 31, 3) and rgb.shape == points.shape
    # Every point is at the plane's depth, and the centre pixel is on the axis.
    assert np.allclose(points[:, 2], 4.0)
    centre = points[10 * 31 + 15]
    assert centre[0] == pytest.approx(0.0, abs=1e-6)
    assert centre[1] == pytest.approx(0.0, abs=1e-6)


def test_a_wider_field_of_view_spreads_the_cloud_without_moving_it_in_depth() -> None:
    depth = DepthMap(data=np.full((21, 31), 4.0, dtype=np.float32), model="test")
    colours = np.zeros((21, 31, 3), dtype=np.uint8)
    narrow, _ = depth.unproject(colours, Intrinsics.assumed(31, 21, 40))
    wide, _ = depth.unproject(colours, Intrinsics.assumed(31, 21, 100))

    assert wide[:, 0].max() > narrow[:, 0].max()
    assert np.allclose(wide[:, 2], narrow[:, 2])


def test_the_field_of_view_is_bounded() -> None:
    with pytest.raises(ValidationFailed):
        Intrinsics.assumed(100, 100, hfov_degrees=1)


def _room_photograph(pitch_degrees: float) -> DepthMap:
    """The depth a camera 1.5 m up, tipped down by ``pitch_degrees``, sees of a floor and a wall 6 m ahead."""
    width, height = 320, 240
    intrinsics = Intrinsics.assumed(width, height, 70)
    pitch = math.radians(pitch_degrees)
    up = np.array([0.0, -math.cos(pitch), -math.sin(pitch)])
    ahead = np.array([0.0, -math.sin(pitch), math.cos(pitch)])
    columns, rows = np.meshgrid(np.arange(width), np.arange(height))
    rays = np.stack(
        [
            (columns - intrinsics.cx) / intrinsics.fx,
            (rows - intrinsics.cy) / intrinsics.fy,
            np.ones(rows.shape),
        ],
        axis=-1,
    )
    with np.errstate(divide="ignore"):
        floor = -1.5 / (rays @ up)
        wall = 6.0 / (rays @ ahead)
    depth = np.minimum(np.where(floor > 0, floor, np.inf), np.where(wall > 0, wall, np.inf))
    return DepthMap(data=depth.astype(np.float32), model="test", intrinsics=intrinsics)


def test_a_photographs_cloud_is_sent_with_the_turn_onto_its_floor() -> None:
    """The view stands on the floor the photograph shows; the points stay in the camera frame."""
    pytest.importorskip("scipy")
    depth = _room_photograph(20)
    colours = np.zeros((depth.height, depth.width, 3), dtype=np.uint8)
    points, rgb = depth.unproject(colours, depth.intrinsics)
    rotation = cloud_rotation(points)
    payload = pack(Cloud(points=points, colours=rgb, intrinsics=depth.intrinsics, rotation=rotation))

    magic, version, count = struct.unpack_from("<4sII", payload)
    assert (magic, version, count) == (b"VFPC", 2, len(points))
    sent = np.array(struct.unpack_from("<9f", payload, 28)).reshape(3, 3)
    floor_up = np.array([0.0, -math.cos(math.radians(20)), -math.sin(math.radians(20))])
    assert math.degrees(math.acos(float(-sent[1] @ floor_up))) < 1.0
    assert np.array_equal(np.frombuffer(payload, "<f4", len(points) * 3, 64).reshape(-1, 3), points)


def test_a_photograph_without_a_floor_keeps_the_cameras_own_down() -> None:
    pytest.importorskip("scipy")
    depth = DepthMap(data=np.full((60, 80), 3.0, dtype=np.float32), model="test")
    points, _ = depth.unproject(np.zeros((60, 80, 3), dtype=np.uint8), Intrinsics.assumed(80, 60))
    assert np.array_equal(cloud_rotation(points), np.eye(3))
