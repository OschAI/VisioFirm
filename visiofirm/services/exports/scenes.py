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
* KITTI's only angle is ``rotation_y``, 0 where a box is long along +x and not
  along +z as ours, so a KITTI export drops any pitch or roll; its README says so.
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
from pathlib import Path
from zipfile import ZipFile

from visiofirm.domain import Annotation, ImageRecord
from visiofirm.errors import ValidationFailed
from visiofirm.services.exports.archive import note_missing
from visiofirm.services.exports.contents import Contents
from visiofirm.services.exports.text import one_token
from visiofirm.services.scenes.converting import current_path
from visiofirm.services.scenes.stored import converted_path, read_header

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
            # Its length is along +x at 0; ours is along +z.
            round(math.remainder(box.yaw - math.pi / 2, 2 * math.pi), 4),
        )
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
    # One sign per orientation, so equal boxes write equal JSON.
    sign = -1.0 if rotation[0] < 0 else 1.0
    return {
        "sample_token": sample_token,
        "category_name": annotation.label,
        "translation": [round(value, 4) for value in translation],
        # width, length, height -- nuScenes' order, different again.
        "size": [round(box.width, 4), round(box.length, 4), round(box.height, 4)],
        # Real part first.
        "rotation": [round(sign * value, 6) + 0.0 for value in rotation],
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


def _boxes(contents: Contents, record: ImageRecord) -> list[Annotation]:
    """The 3D boxes, a scene's turned from its file's frame into its levelled one."""
    boxes = [a for a in contents.of(record) if a.box3d]
    if not contents.repo.setup_type.is_scene or not boxes:
        return boxes
    header = read_header(current_path(contents.repo.live, record.image_id))
    return [replace(a, box3d=header.level_box(a.box3d)) for a in boxes if a.box3d]


def _scene_frames(contents: Contents) -> dict[str, dict[str, object]]:
    """Per scene, its levelled frame (``levelled = R (file - origin)``) and its boxes as stored."""
    live = contents.repo.live
    frames: dict[str, dict[str, object]] = {}
    for record in (record for records in contents.splits.values() for record in records):
        if converted_path(live, record.image_id).is_file():
            header = read_header(current_path(live, record.image_id))
            drawn = ((a.label, a.box3d) for a in contents.of(record))
            frames[Path(record.path).name] = {
                "up_axis": header.up_axis,
                "origin": list(header.origin),
                "rotation": [list(header.rotation[row * 3 : row * 3 + 3]) for row in range(3)],
                "boxes": [{"label": label, **box.as_values()} for label, box in drawn if box],
            }
    return frames


def _turnable(contents: Contents) -> Contents:
    """What to write; scenes whose boxes cannot be turned, as their file is gone, are left out and noted."""

    def is_there(record: ImageRecord) -> bool:
        if not any(a.box3d for a in contents.of(record)):
            return True
        try:
            current_path(contents.repo.live, record.image_id)
        except FileNotFoundError:
            note_missing(Path(record.path).name)
            return False
        return True

    if not contents.repo.setup_type.is_scene:
        return contents
    kept = {name: [r for r in records if is_there(r)] for name, records in contents.splits.items()}
    return replace(contents, splits=kept)


def _add_readme(archive: ZipFile, contents: Contents, readme: str) -> None:
    """The format's README, and for 3D scenes each file's frame and its boxes in it."""
    if not contents.repo.setup_type.is_scene:
        archive.writestr("README.txt", readme + _MONOCULAR)
        return
    archive.writestr("README.txt", readme + _SCENES)
    archive.writestr("scenes.json", json.dumps(_scene_frames(contents), indent=2))


def write_kitti(contents: Contents, archive: ZipFile) -> None:
    """KITTI's directory layout: one label file per image, named by its stem."""
    contents = _turnable(contents)
    for split, records in contents.splits.items():
        for record in records:
            lines = "".join(f"{kitti_line(a)}\n" for a in _boxes(contents, record))
            archive.writestr(f"{split}/label_2/{contents.own_stem(record)}.txt", lines)
    _add_readme(archive, contents, _KITTI_README)


def write_nuscenes(contents: Contents, archive: ZipFile) -> None:
    """nuScenes' sample_annotation table, one JSON file per split."""
    contents = _turnable(contents)
    for split, records in contents.splits.items():
        rows = [nuscenes_record(a, contents.own_stem(r)) for r in records for a in _boxes(contents, r)]
        archive.writestr(f"{split}/sample_annotation.json", json.dumps(rows, indent=2))
    _add_readme(archive, contents, _NUSCENES_README)


_KITTI_README = """KITTI 3D object labels exported from VisioFirm.

One file per image under <split>/label_2/, named after the image.
Fields: type truncated occluded alpha bbox(4) dimensions(h w l) location(x y z) rotation_y

Coordinates are the camera frame: +x right, +y down, +z forward, in metres.
`location` is the centre of the BOTTOM face, which is KITTI's convention.
`alpha` is -10 (unset): VisioFirm does not compute the observation angle.
The 2D bbox is the footprint drawn on the image, or zeros when none was.
`rotation_y` is the box's turn about +y, 0 where its length is along +x. KITTI
has no field for pitch or roll, so a box tilted in VisioFirm is written level
here; export nuScenes to keep the tilt.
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
