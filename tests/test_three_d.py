"""3D boxes: geometry, storage, depth, and the two export conventions.

The conversions are the part most worth pinning. KITTI orders dimensions
height-width-length and anchors y at the bottom face; nuScenes orders them
width-length-height, uses a different coordinate frame, and puts the real part
of its quaternion first. Each is silent when written backwards.
"""

from __future__ import annotations

import io
import json
import math
import zipfile
from pathlib import Path

import numpy as np
import pytest
from conftest import ensure_organisation
from PIL import Image

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.exporter import VFExporter
from visiofirm.inference.depth import DepthMap, Intrinsics
from visiofirm.utils.export_3d import kitti_line, kitti_to_box, nuscenes_record

BOX = Box3D(cx=1.25, cy=-0.4, cz=8.5, length=4.2, width=1.8, height=1.55, yaw=0.73)


# ------------------------------------------------------------------ geometry
def test_a_box_must_have_extent_and_sit_in_front_of_the_camera() -> None:
    with pytest.raises(ValidationFailed):
        Box3D(cx=0, cy=0, cz=5, length=0, width=1, height=1)
    with pytest.raises(ValidationFailed):
        Box3D(cx=0, cy=0, cz=-1, length=1, width=1, height=1)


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
@pytest.fixture
def project(cache_dir: Path) -> ProjectRepository:
    import uuid

    folder = cache_dir / "three-d" / f"Yard-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(folder, name="Yard", setup_type=SetupType.BOUNDING_BOX_3D,
                                    org_id=ensure_organisation())
    repo.add_classes(["car"])
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    path = repo.images_dir / "scene.png"
    rng = np.random.default_rng(3)
    Image.fromarray(rng.integers(0, 255, (120, 160, 3), dtype=np.uint8)).save(path)
    repo.add_images([(str(path.resolve()), 160, 120)])
    return repo


def test_a_3d_box_round_trips_through_the_database(project: ProjectRepository) -> None:
    image = project.images()[0]
    annotation = Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=BOX,
                            box=BBox(10, 20, 100, 60))
    project.replace_annotations(image.image_id, [annotation], user_id=1)

    stored = project.annotations(image.image_id)[0]
    assert stored.kind is AnnotationKind.BOX3D
    assert stored.box3d == BOX
    # The 2D footprint survives alongside it; the exporters want both.
    assert stored.box is not None and stored.box.width == pytest.approx(100)


def test_setup_type_decides_the_geometry() -> None:
    assert SetupType.BOUNDING_BOX_3D.kind is AnnotationKind.BOX3D
    assert SetupType.BOUNDING_BOX_3D.is_3d
    assert not SetupType.BOUNDING_BOX.is_3d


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
    depth = DepthMap(data=np.full((540, 960), 3.0, dtype=np.float32),
                     model="moge-2-vitl", intrinsics=camera)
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


# ------------------------------------------------------------------- exports
def test_kitti_orders_dimensions_hwl_and_anchors_y_at_the_bottom_face() -> None:
    annotation = Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=BOX,
                            box=BBox(10, 20, 100, 60))
    fields = kitti_line(annotation).split()
    assert len(fields) == 15
    assert fields[0] == "car"

    height, width, length = (float(v) for v in fields[8:11])
    assert (height, width, length) == (BOX.height, BOX.width, BOX.length)

    # +y is down, so the base of the box is below its centre.
    assert float(fields[12]) == pytest.approx(BOX.cy + BOX.height / 2)
    assert kitti_to_box(kitti_line(annotation)) == BOX


def test_nuscenes_uses_the_global_frame_wlh_and_a_real_first_quaternion() -> None:
    annotation = Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=BOX)
    record = nuscenes_record(annotation, "scene")

    # camera (x right, y down, z forward) -> global (x forward, y left, z up)
    assert record["translation"] == [
        pytest.approx(BOX.cz), pytest.approx(-BOX.cx), pytest.approx(-BOX.cy),
    ]
    assert record["size"] == [
        pytest.approx(BOX.width), pytest.approx(BOX.length), pytest.approx(BOX.height),
    ]
    # Yaw turns about the camera's down axis; global yaw turns about up. The
    # two are opposed, so the angle negates on the way out.
    assert record["rotation"][0] == pytest.approx(math.cos(BOX.yaw / 2), abs=1e-5)
    assert record["rotation"][3] == pytest.approx(-math.sin(BOX.yaw / 2), abs=1e-5)


def test_nuscenes_corners_land_where_the_camera_frame_says_they_should() -> None:
    """The conversion is checked by geometry, not by restating the formula.

    An export that mirrors every box is silent: the JSON is well-formed and
    the numbers look plausible. Reconstructing the corners is what catches it.
    """
    annotation = Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=BOX)
    record = nuscenes_record(annotation, "scene")

    width, length, height = record["size"]
    yaw = 2 * math.atan2(record["rotation"][3], record["rotation"][0])
    tx, ty, tz = record["translation"]

    rebuilt = []
    for dz in (-height / 2, height / 2):
        for dx, dy in ((length / 2, width / 2), (length / 2, -width / 2),
                       (-length / 2, -width / 2), (-length / 2, width / 2)):
            cos, sin = math.cos(yaw), math.sin(yaw)
            rebuilt.append((tx + dx * cos - dy * sin, ty + dx * sin + dy * cos, tz + dz))

    # The same corners, taken from the stored box and mapped into the frame.
    # The tolerance is the record's own rounding, not a fudge: a mirrored box
    # misses by metres, which is four orders of magnitude away from this.
    expected = [(z, -x, -y) for x, y, z in BOX.corners()]
    for actual, wanted in zip(sorted(rebuilt), sorted(expected)):
        assert actual == pytest.approx(wanted, abs=1e-4)


def _archive(repo: ProjectRepository, fmt: str, tmp_path: Path) -> dict[str, bytes]:
    payload = VFExporter(project=repo, path=str(tmp_path), format=fmt)._generate_export()
    with zipfile.ZipFile(io.BytesIO(payload.getvalue())) as handle:
        return {name: handle.read(name) for name in handle.namelist()}


def test_kitti_export_writes_one_label_file_per_image(project, tmp_path) -> None:
    image = project.images()[0]
    project.replace_annotations(
        image.image_id,
        [Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=BOX, box=BBox(10, 20, 100, 60))],
        user_id=1,
    )
    entries = _archive(project, "KITTI_3D", tmp_path)
    assert "train/label_2/scene.txt" in entries
    assert kitti_to_box(entries["train/label_2/scene.txt"].decode().strip()) == BOX


def test_nuscenes_export_writes_one_table_per_split(project, tmp_path) -> None:
    image = project.images()[0]
    project.replace_annotations(
        image.image_id,
        [Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=BOX)],
        user_id=1,
    )
    entries = _archive(project, "NUSCENES", tmp_path)
    rows = json.loads(entries["train/sample_annotation.json"])
    assert len(rows) == 1 and rows[0]["category_name"] == "car"
    assert rows[0]["sample_token"] == "scene"


def test_a_3d_project_refuses_formats_that_cannot_carry_a_box(project, tmp_path) -> None:
    with pytest.raises(ValidationFailed):
        VFExporter(project=project, path=str(tmp_path), format="PASCAL_VOC")
