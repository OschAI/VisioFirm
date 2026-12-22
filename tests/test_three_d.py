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
import struct
import zipfile
from pathlib import Path

import numpy as np
import pytest
from conftest import ensure_organisation
from PIL import Image

from visiofirm.annotypes import get_type
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D, ProjectTask, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.exporter import VFExporter
from visiofirm.inference.depth import DepthMap, Intrinsics
from visiofirm.schemas import AnnotationIn
from visiofirm.services.depth import Cloud, cloud_rotation, pack
from visiofirm.utils.export_3d import kitti_line, kitti_to_box, nuscenes_record

BOX3D_TASK = ProjectTask(task_id=1, key="box3d", name="3D box", type_key="box3d")
BOX = Box3D(cx=1.25, cy=-0.4, cz=8.5, length=4.2, width=1.8, height=1.55, yaw=0.73)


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
@pytest.fixture
def project(cache_dir: Path) -> ProjectRepository:
    import uuid

    folder = cache_dir / "three-d" / f"Yard-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        folder, name="Yard", setup_type=SetupType.BOUNDING_BOX_3D, org_id=ensure_organisation()
    )
    repo.add_classes(["car"])
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    path = repo.images_dir / "scene.png"
    rng = np.random.default_rng(3)
    Image.fromarray(rng.integers(0, 255, (120, 160, 3), dtype=np.uint8)).save(path)
    repo.add_images([(str(path.resolve()), 160, 120)])
    return repo


def test_a_3d_box_round_trips_through_the_database(project: ProjectRepository) -> None:
    image = project.images()[0]
    annotation = Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=BOX, box=BBox(10, 20, 100, 60))
    project.replace_annotations(image.image_id, [annotation], user_id=1)

    stored = project.annotations(image.image_id)[0]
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


# ------------------------------------------------------------------- exports
def test_kitti_orders_dimensions_hwl_and_anchors_y_at_the_bottom_face() -> None:
    annotation = Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=BOX, box=BBox(10, 20, 100, 60))
    fields = kitti_line(annotation).split()
    assert len(fields) == 15
    assert fields[0] == "car"

    height, width, length = (float(v) for v in fields[8:11])
    assert (height, width, length) == (BOX.height, BOX.width, BOX.length)

    # +y is down, so the base of the box is below its centre.
    assert float(fields[12]) == pytest.approx(BOX.cy + BOX.height / 2)
    assert kitti_to_box(kitti_line(annotation)) == BOX


@pytest.mark.parametrize(
    ("name", "written"),
    [("pickup truck", "pickup_truck"), ("big\tred\r\ncar", "big_red_car")],
)
def test_kitti_keeps_a_name_in_its_one_field(name: str, written: str) -> None:
    fields = kitti_line(Annotation(label=name, kind=AnnotationKind.BOX3D, box3d=BOX))
    assert len(fields.splitlines()) == 1
    assert len(fields.split(" ")) == len(fields.split()) == 15
    assert fields.split()[0] == written


def test_nuscenes_uses_the_global_frame_wlh_and_a_real_first_quaternion() -> None:
    annotation = Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=BOX)
    record = nuscenes_record(annotation, "scene")

    # camera (x right, y down, z forward) -> global (x forward, y left, z up)
    assert record["translation"] == [
        pytest.approx(BOX.cz),
        pytest.approx(-BOX.cx),
        pytest.approx(-BOX.cy),
    ]
    assert record["size"] == [
        pytest.approx(BOX.width),
        pytest.approx(BOX.length),
        pytest.approx(BOX.height),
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
        for dx, dy in (
            (length / 2, width / 2),
            (length / 2, -width / 2),
            (-length / 2, -width / 2),
            (-length / 2, width / 2),
        ):
            cos, sin = math.cos(yaw), math.sin(yaw)
            rebuilt.append((tx + dx * cos - dy * sin, ty + dx * sin + dy * cos, tz + dz))

    # The same corners, taken from the stored box and mapped into the frame.
    # The tolerance is the record's own rounding, not a fudge: a mirrored box
    # misses by metres, which is four orders of magnitude away from this.
    expected = [(z, -x, -y) for x, y, z in BOX.corners()]
    for actual, wanted in zip(sorted(rebuilt), sorted(expected)):
        assert actual == pytest.approx(wanted, abs=1e-4)


TILTED = Box3D(cx=-0.6, cy=0.3, cz=6.0, length=3.1, width=1.2, height=0.9, yaw=2.4, pitch=0.35, roll=-0.5)


def _rotate(q, v):
    """A vector turned by a real-first unit quaternion."""
    w, x, y, z = q
    tx, ty, tz = 2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])
    return (v[0] + w * tx + y * tz - z * ty, v[1] + w * ty + z * tx - x * tz, v[2] + w * tz + x * ty - y * tx)


def test_pitch_and_roll_turn_the_box_about_its_own_axes() -> None:
    # Pitch is about the box's width axis after yaw, roll about its length.
    pitched = Box3D(cx=0, cy=0, cz=5, length=4, width=2, height=1, pitch=math.pi / 2)
    zs = sorted({round(z, 6) for _, _, z in pitched.corners()})
    assert zs == [4.5, 5.5]  # the height now lies along the view direction
    rolled = Box3D(cx=0, cy=0, cz=5, length=4, width=2, height=1, roll=math.pi / 2)
    xs = sorted({round(x, 6) for x, _, _ in rolled.corners()})
    assert xs == [-0.5, 0.5]  # and here across it
    # Every edge keeps its length: a rotation, not a shear.
    corners = TILTED.corners()
    assert math.dist(corners[0], corners[1]) == pytest.approx(TILTED.width)
    assert math.dist(corners[0], corners[4]) == pytest.approx(TILTED.height)
    assert math.dist(corners[1], corners[2]) == pytest.approx(TILTED.length)


def test_a_box_stored_before_pitch_and_roll_reads_back_level() -> None:
    old = {"cx": 1, "cy": 0, "cz": 4, "length": 2, "width": 1, "height": 1, "yaw": 0.2}
    box = Box3D.from_values(old)
    assert (box.pitch, box.roll) == (0.0, 0.0)
    assert Box3D.from_values(TILTED.as_values()) == TILTED


def test_nuscenes_quaternion_carries_pitch_and_roll() -> None:
    record = nuscenes_record(Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=TILTED), "s")
    q = record["rotation"]
    assert sum(v * v for v in q) == pytest.approx(1.0, abs=1e-5)
    width, length, height = record["size"]
    t = record["translation"]
    rebuilt = []
    for dz in (-height / 2, height / 2):
        for dx, dy in (
            (length / 2, width / 2),
            (length / 2, -width / 2),
            (-length / 2, -width / 2),
            (-length / 2, width / 2),
        ):
            r = _rotate(q, (dx, dy, dz))
            rebuilt.append((t[0] + r[0], t[1] + r[1], t[2] + r[2]))
    expected = [(z, -x, -y) for x, y, z in TILTED.corners()]
    for actual, wanted in zip(sorted(rebuilt), sorted(expected)):
        assert actual == pytest.approx(wanted, abs=1e-4)


def test_kitti_keeps_the_yaw_and_drops_the_tilt() -> None:
    line = kitti_line(Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=TILTED))
    back = kitti_to_box(line)
    assert back.yaw == pytest.approx(TILTED.yaw, abs=1e-4)
    assert (back.pitch, back.roll) == (0.0, 0.0)


# ------------------------------------------------------------- one-click fit
def _visible_surface(box: Box3D, per_face: int = 1500) -> np.ndarray:
    """Points on the faces of ``box`` that a camera at the origin can see."""
    rng = np.random.default_rng(7)
    rotation = np.array(box.rotation())
    centre = np.array([box.cx, box.cy, box.cz])
    half = np.array([box.width, box.height, box.length]) / 2
    seen = []
    for axis in range(3):
        for sign in (-1.0, 1.0):
            normal = rotation[:, axis] * sign
            face_centre = centre + normal * half[axis]
            if normal @ face_centre >= 0:  # faces away from the camera
                continue
            local = rng.uniform(-1, 1, (per_face, 3)) * half
            local[:, axis] = sign * half[axis]
            seen.append(centre + local @ rotation.T)
    return np.concatenate(seen)


def _same_heading(a: float, b: float) -> bool:
    """Yaws equal up to a half turn: a box has no front a fit could see."""
    return abs((a - b + math.pi / 2) % math.pi - math.pi / 2) < math.radians(2)


def test_a_box_seen_corner_on_is_fitted_to_its_own_size_and_heading() -> None:
    from visiofirm.services.depth import fit_box

    truth = Box3D(cx=1.0, cy=0.4, cz=12.0, length=4.2, width=1.8, height=1.5, yaw=0.6)
    fitted = fit_box(_visible_surface(truth))

    assert _same_heading(fitted.yaw, truth.yaw)
    assert fitted.length == pytest.approx(4.2, rel=0.08)
    assert fitted.width == pytest.approx(1.8, rel=0.08)
    assert fitted.height == pytest.approx(1.5, rel=0.08)
    assert (fitted.cx, fitted.cy, fitted.cz) == pytest.approx((1.0, 0.4, 12.0), abs=0.15)
    assert (fitted.pitch, fitted.roll) == (0.0, 0.0)


def test_a_face_seen_square_on_gets_depth_behind_it_not_in_front() -> None:
    from visiofirm.services.depth import fit_box

    # A 2 m-wide wall at 10 m: only the front is visible, so nothing says how
    # deep it is. The box grows away from the camera, the face stays put.
    rng = np.random.default_rng(1)
    face = np.column_stack((rng.uniform(-1, 1, 4000), rng.uniform(-0.5, 0.5, 4000), np.full(4000, 10.0)))
    fitted = fit_box(face)

    assert fitted.length == pytest.approx(2.0, rel=0.05)
    assert fitted.width == pytest.approx(0.8, rel=0.05)
    near = fitted.cz - fitted.width / 2
    assert near == pytest.approx(10.0, abs=0.05)


def test_an_outline_lifts_to_the_object_and_ignores_the_wall_behind(project, monkeypatch) -> None:
    import visiofirm.services.depth as service

    # A 40x30 px object 8 m out, in front of a wall at 20 m, and an outline
    # drawn a few pixels too generously, so it catches some of the wall.
    camera = Intrinsics(fx=100.0, fy=100.0, cx=80.0, cy=60.0)
    data = np.full((120, 160), 20.0, dtype=np.float32)
    data[45:75, 60:100] = 8.0
    fake = DepthMap(data=data, model="test", intrinsics=camera)
    monkeypatch.setattr(service, "estimate_for_image", lambda *a, **k: (fake, None))
    monkeypatch.setattr(project, "depth_record", lambda _id: None)

    image = project.images()[0]
    box = service.lift_mask(project, image.path, [(56, 41), (104, 41), (104, 79), (56, 79)])

    assert box.length == pytest.approx(40 * 8 / 100, rel=0.15)
    assert box.height == pytest.approx(30 * 8 / 100, rel=0.15)
    assert box.cz - box.width / 2 == pytest.approx(8.0, abs=0.1)
    assert abs(box.cx) < 0.1 and abs(box.cy) < 0.1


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


CAMERA = Intrinsics(fx=500.0, fy=500.0, cx=320.0, cy=240.0)


def test_a_box_that_already_fits_its_outline_is_left_alone() -> None:
    from visiofirm.services.depth import fit_to_silhouette, projected_bounds

    box = Box3D(cx=0.0, cy=0.0, cz=10.0, length=4.0, width=1.8, height=1.5, yaw=0.3)
    outline = projected_bounds(box, CAMERA)

    assert fit_to_silhouette(box, outline, CAMERA, (640, 480)) == box


def test_a_box_stretched_along_the_line_of_sight_is_cut_back_to_the_object() -> None:
    """Depth noise made a person forty metres deep; their outline says otherwise."""
    from visiofirm.services.depth import fit_to_silhouette, projected_bounds

    person = Box3D(cx=1.0, cy=0.0, cz=30.0, length=0.6, width=0.6, height=1.8, yaw=0.0)
    outline = projected_bounds(person, CAMERA)
    smeared = Box3D(cx=1.0, cy=0.0, cz=30.0, length=40.0, width=0.6, height=1.8, yaw=0.0)

    fitted = fit_to_silhouette(smeared, outline, CAMERA, (640, 480))

    assert fitted.length <= 1.5 * 1.8 + 1e-9, "the depth along the ray is what gave way"
    assert (fitted.width, fitted.height) == (0.6, 1.8), "the sides the photo measures are kept"
    left, top, right, bottom = projected_bounds(fitted, CAMERA)
    assert left >= 0 and top >= 0 and right <= 640 and bottom <= 480


def test_a_box_never_reaches_past_the_edge_of_the_image() -> None:
    """An object cut by the image's left edge, with the box running off it."""
    from visiofirm.services.depth import (
        SILHOUETTE_MARGIN,
        SILHOUETTE_PIXELS,
        fit_to_silhouette,
        projected_bounds,
    )

    box = Box3D(cx=-4.5, cy=0.5, cz=6.0, length=4.5, width=1.8, height=1.5, yaw=0.6)
    assert projected_bounds(box, CAMERA)[0] < 0, "the setup really runs off the image"

    fitted = fit_to_silhouette(box, (0.0, 150.0, 120.0, 330.0), CAMERA, (640, 480))

    left, _, right, _ = projected_bounds(fitted, CAMERA)
    assert left >= -0.5 and right <= 120 * (1 + SILHOUETTE_MARGIN) + SILHOUETTE_PIXELS + 0.5


def test_a_corner_behind_the_camera_is_brought_in_front_of_it() -> None:
    from visiofirm.services.depth import fit_to_silhouette, projected_bounds

    box = Box3D(cx=0.0, cy=0.3, cz=1.2, length=3.0, width=0.8, height=0.5, yaw=0.0)
    assert projected_bounds(box, CAMERA) is None

    fitted = fit_to_silhouette(box, (200.0, 200.0, 440.0, 400.0), CAMERA, (640, 480))

    assert projected_bounds(fitted, CAMERA) is not None
