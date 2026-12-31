"""The two export conventions of 3D boxes, KITTI and nuScenes."""

from __future__ import annotations

import io
import json
import math
import zipfile
from pathlib import Path

import box3d_fixtures
import pytest
from box3d_fixtures import BOX
from scene_fixtures import kitti_to_box

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D
from visiofirm.errors import ValidationFailed
from visiofirm.exporter import VFExporter
from visiofirm.services.exports.scenes import kitti_line, nuscenes_record

project = box3d_fixtures.project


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
    # The benchmark's own corners: long along +x at rotation_y 0, and turned about +y from there.
    turn = float(fields[14])
    ahead = (math.cos(turn), 0.0, -math.sin(turn))
    assert ahead == pytest.approx([row[2] for row in BOX.rotation()], abs=1e-4)

    back = kitti_to_box(kitti_line(annotation))
    assert back.as_values() == pytest.approx(BOX.as_values(), abs=1e-4)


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
def _archive(repo: ProjectRepository, fmt: str, tmp_path: Path) -> dict[str, bytes]:
    payload = VFExporter(project=repo, path=str(tmp_path), format=fmt)._generate_export()
    with zipfile.ZipFile(io.BytesIO(payload.getvalue())) as handle:
        return {name: handle.read(name) for name in handle.namelist()}


def test_kitti_export_writes_one_label_file_per_image(project, tmp_path) -> None:
    image = project.images.all()[0]
    project.annotations.replace(
        image.image_id,
        [Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=BOX, box=BBox(10, 20, 100, 60))],
        user_id=1,
    )
    entries = _archive(project, "KITTI_3D", tmp_path)
    assert "train/label_2/scene.txt" in entries
    back = kitti_to_box(entries["train/label_2/scene.txt"].decode().strip())
    assert back.as_values() == pytest.approx(BOX.as_values(), abs=1e-4)


def test_nuscenes_export_writes_one_table_per_split(project, tmp_path) -> None:
    image = project.images.all()[0]
    project.annotations.replace(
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
