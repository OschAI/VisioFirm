"""Exporting 3D boxes, in the two conventions the field actually uses.

VisioFirm stores a box as its true centre plus extents and a yaw, in the
camera frame (+x right, +y down, +z forward). Neither target writes it that
way, and they disagree with each other, so both conversions live here:

* **KITTI** is text, in the same camera frame, but its ``dimensions`` are
  ordered height, width, length, and its ``location.y`` is the *bottom* face
  rather than the centre.
* **nuScenes** is JSON in a global frame (+x forward, +y left, +z up), its
  ``size`` is width, length, height, and its rotation is a quaternion with the
  real part first -- the opposite of almost every library's ``x, y, z, w``.
  Its yaw also runs the other way, because the axis it turns about is the
  camera's down axis inverted. The quaternion carries pitch and roll too.
* KITTI's only angle is ``rotation_y``, so a KITTI export keeps the yaw and
  drops any pitch or roll; its README says so.
* A 3D scene's boxes are stored in its file's own frame, whichever way up
  that is. Both formats want a camera frame with a known up, so they get the
  scene's levelled frame, and ``scenes.json`` the transform back to the file.

Both orderings are easy to get backwards and silent when you do, which is why
each is spelled out once here rather than inline in a writer.
"""

from __future__ import annotations

import json
import math
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING
from zipfile import ZIP_DEFLATED, ZipFile

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, Box3D, ImageRecord
from visiofirm.errors import ValidationFailed
from visiofirm.utils.export_text import one_token

if TYPE_CHECKING:
    from visiofirm.utils.export_utils import _Export

# KITTI's sentinel for "not measured".
UNSET = -10.0


def kitti_line(annotation: Annotation) -> str:
    """One KITTI object line: 15 space-separated fields."""
    box = annotation.box3d
    if box is None:
        raise ValidationFailed("Annotation carries no 3D box", label=annotation.label)
    flat = annotation.box
    left, top, right, bottom = flat.xyxy if flat else (0.0, 0.0, 0.0, 0.0)
    return " ".join(
        str(value)
        for value in (
            one_token(annotation.label),
            0.0,  # truncated
            0,  # occluded
            round(UNSET, 2),  # alpha: the observation angle, which we do not compute
            round(left, 2),
            round(top, 2),
            round(right, 2),
            round(bottom, 2),
            # height, width, length -- KITTI's order, not ours.
            round(box.height, 3),
            round(box.width, 3),
            round(box.length, 3),
            # The bottom face, not the centre; +y is down, so the base is below it.
            round(box.cx, 3),
            round(box.cy + box.height / 2, 3),
            round(box.cz, 3),
            round(box.yaw, 4),
        )
    )


def kitti_to_box(line: str) -> Box3D:
    """Read a KITTI line back, so the conversion can be checked both ways."""
    fields = line.split()
    height, width, length = (float(v) for v in fields[8:11])
    cx, base_y, cz = (float(v) for v in fields[11:14])
    return Box3D(
        cx=cx, cy=base_y - height / 2, cz=cz, length=length, width=width, height=height, yaw=float(fields[14])
    )


def nuscenes_record(annotation: Annotation, sample_token: str) -> dict[str, object]:
    """One nuScenes sample annotation, in the global frame."""
    box = annotation.box3d
    if box is None:
        raise ValidationFailed("Annotation carries no 3D box", label=annotation.label)
    # camera (x right, y down, z forward) -> global (x forward, y left, z up)
    translation = [box.cz, -box.cx, -box.cy]
    # A turn about a camera axis is the same turn about wherever that axis
    # lands globally: camera +y (down) is global -z, +x (right) is global -y,
    # +z (forward) is global +x. So Ry(yaw) Rx(pitch) Rz(roll) becomes
    # Rz(-yaw) Ry(-pitch) Rx(roll). The negations are what mirror every box,
    # silently, when they are missed.
    rotation = _multiply(
        _multiply(_about((0.0, 0.0, 1.0), -box.yaw), _about((0.0, 1.0, 0.0), -box.pitch)),
        _about((1.0, 0.0, 0.0), box.roll),
    )
    if rotation[0] < 0:  # one sign per orientation, so equal boxes write equal JSON
        rotation = tuple(-value for value in rotation)
    return {
        "sample_token": sample_token,
        "category_name": annotation.label,
        "translation": [round(value, 4) for value in translation],
        # width, length, height -- nuScenes' order, different again.
        "size": [round(box.width, 4), round(box.length, 4), round(box.height, 4)],
        # Real part first.
        "rotation": [round(value, 6) + 0.0 for value in rotation],
        "num_lidar_pts": 0,
        "num_radar_pts": 0,
    }


Quaternion = tuple[float, float, float, float]


def _about(axis: tuple[float, float, float], angle: float) -> Quaternion:
    """A quaternion, real part first, turning ``angle`` radians about a unit axis."""
    half = angle / 2.0
    s = math.sin(half)
    return (math.cos(half), axis[0] * s, axis[1] * s, axis[2] * s)


def _multiply(a: Quaternion, b: Quaternion) -> Quaternion:
    """The Hamilton product: ``b`` applied first, then ``a``."""
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    )


def _boxes(repo: ProjectRepository, record: ImageRecord, annotations: list[Annotation]) -> list[Annotation]:
    """The 3D boxes, a scene's turned from its file's frame into its levelled one."""
    boxes = [a for a in annotations if a.box3d]
    if not repo.setup_type.is_scene or not boxes:
        return boxes
    from visiofirm.services.scenes import current_path, read_header

    header = read_header(current_path(repo, record.image_id))
    return [replace(a, box3d=header.level_box(a.box3d)) for a in boxes if a.box3d]


def _scene_frames(repo: ProjectRepository, context: _Export) -> dict[str, dict[str, object]]:
    """Per scene, its levelled frame (``levelled = R (file - origin)``) and its boxes as stored."""
    from visiofirm.services.scenes import converted_path, current_path, read_header

    frames: dict[str, dict[str, object]] = {}
    for records in context.splits.values():
        for record in records:
            if converted_path(repo, record.image_id).is_file():
                header = read_header(current_path(repo, record.image_id))
                frames[Path(record.path).name] = {
                    "up_axis": header.up_axis,
                    "origin": list(header.origin),
                    "rotation": [list(header.rotation[row * 3 : row * 3 + 3]) for row in range(3)],
                    "boxes": [
                        {"label": a.label, **a.box3d.as_values()} for a in context.of(record) if a.box3d
                    ],
                }
    return frames


def _write_readme(archive: ZipFile, repo: ProjectRepository, context: _Export, readme: str) -> None:
    """The format's README, and for 3D scenes each file's frame and its boxes in it."""
    if not repo.setup_type.is_scene:
        archive.writestr("README.txt", readme + _MONOCULAR)
        return
    archive.writestr("README.txt", readme + _SCENES)
    archive.writestr("scenes.json", json.dumps(_scene_frames(repo, context), indent=2))


def generate_kitti_export(repo: ProjectRepository, splits: dict[str, list[str]]) -> BytesIO:
    """KITTI's directory layout: one label file per image, named by its stem."""
    from visiofirm.utils.export_utils import _context

    context = _context(repo, splits)
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for split, records in context.splits.items():
            for record in records:
                stem = Path(record.path).stem
                lines = [kitti_line(a) for a in _boxes(repo, record, context.of(record))]
                body = "\n".join(lines) + "\n" if lines else ""
                archive.writestr(f"{split}/label_2/{stem}.txt", body)
        _write_readme(archive, repo, context, _KITTI_README)
    buffer.seek(0)
    return buffer


def generate_nuscenes_export(repo: ProjectRepository, splits: dict[str, list[str]]) -> BytesIO:
    """nuScenes' sample_annotation table, one JSON file per split."""
    from visiofirm.utils.export_utils import _context

    context = _context(repo, splits)
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for split, records in context.splits.items():
            rows = [
                nuscenes_record(annotation, Path(record.path).stem)
                for record in records
                for annotation in _boxes(repo, record, context.of(record))
            ]
            archive.writestr(f"{split}/sample_annotation.json", json.dumps(rows, indent=2))
        _write_readme(archive, repo, context, _NUSCENES_README)
    buffer.seek(0)
    return buffer


_KITTI_README = """KITTI 3D object labels exported from VisioFirm.

One file per image under <split>/label_2/, named after the image.
Fields: type truncated occluded alpha bbox(4) dimensions(h w l) location(x y z) rotation_y

Coordinates are the camera frame: +x right, +y down, +z forward, in metres.
`location` is the centre of the BOTTOM face, which is KITTI's convention.
`alpha` is -10 (unset): VisioFirm does not compute the observation angle.
The 2D bbox is the footprint drawn on the image, or zeros when none was.
`rotation_y` is the yaw. KITTI has no field for pitch or roll, so a box
tilted in VisioFirm is written level here; export nuScenes to keep the tilt.
"""

_NUSCENES_README = """nuScenes-style 3D annotations exported from VisioFirm.

One sample_annotation.json per split. `sample_token` is the image's filename
stem rather than a real nuScenes token -- there is no ego pose or sensor
calibration here to anchor one.

translation is the box centre in the global frame (+x forward, +y left, +z up),
size is [width, length, height], and rotation is a quaternion with the real
part first. It carries the full orientation: yaw, pitch and roll.
"""

_MONOCULAR = """
Depth is estimated monocularly, so these are metric but not survey-grade.
"""

_SCENES = """
These boxes were drawn in 3D scenes, and VisioFirm keeps them in each scene
file's own frame. Here they are in the scene's levelled frame, its up axis
being -y as in a camera frame; scenes.json gives, per file, the `origin` and
3x3 `rotation` of that frame: levelled = rotation @ (file - origin), so
file = origin + rotation^T @ levelled. That is KITTI's velodyne-to-camera
transform. Each scene's `boxes` in scenes.json are VisioFirm's own, in the
file's frame exactly as they were drawn: cx, cy, cz, length (box z), width
(box x), height (box y), and yaw, pitch, roll in radians, the box turned by
Ry(yaw) Rx(pitch) Rz(roll).
"""
