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
  camera's down axis inverted.

Both orderings are easy to get backwards and silent when you do, which is why
each is spelled out once here rather than inline in a writer.
"""

from __future__ import annotations

import json
import math
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, Box3D
from visiofirm.errors import ValidationFailed

# KITTI's sentinel for "not measured".
UNSET = -10.0


def kitti_line(annotation: Annotation) -> str:
    """One KITTI object line: 15 space-separated fields."""
    box = annotation.box3d
    if box is None:
        raise ValidationFailed("Annotation carries no 3D box", label=annotation.label)
    flat = annotation.box
    left, top, right, bottom = flat.xyxy if flat else (0.0, 0.0, 0.0, 0.0)
    return " ".join(str(value) for value in (
        annotation.label.replace(" ", "_"),
        0.0,              # truncated
        0,                # occluded
        round(UNSET, 2),  # alpha: the observation angle, which we do not compute
        round(left, 2), round(top, 2), round(right, 2), round(bottom, 2),
        # height, width, length -- KITTI's order, not ours.
        round(box.height, 3), round(box.width, 3), round(box.length, 3),
        # The bottom face, not the centre; +y is down, so the base is below it.
        round(box.cx, 3), round(box.cy + box.height / 2, 3), round(box.cz, 3),
        round(box.yaw, 4),
    ))


def kitti_to_box(line: str) -> Box3D:
    """Read a KITTI line back, so the conversion can be checked both ways."""
    fields = line.split()
    height, width, length = (float(v) for v in fields[8:11])
    cx, base_y, cz = (float(v) for v in fields[11:14])
    return Box3D(cx=cx, cy=base_y - height / 2, cz=cz,
                 length=length, width=width, height=height, yaw=float(fields[14]))


def nuscenes_record(annotation: Annotation, sample_token: str) -> dict[str, object]:
    """One nuScenes sample annotation, in the global frame."""
    box = annotation.box3d
    if box is None:
        raise ValidationFailed("Annotation carries no 3D box", label=annotation.label)
    # camera (x right, y down, z forward) -> global (x forward, y left, z up)
    translation = [box.cz, -box.cx, -box.cy]
    # Yaw is about the camera's +y, which is *down*; global yaw is about +z,
    # which is up. The axes are opposed, so the angle negates. Getting this
    # wrong mirrors every oriented box and nothing complains.
    half = -box.yaw / 2.0
    return {
        "sample_token": sample_token,
        "category_name": annotation.label,
        "translation": [round(value, 4) for value in translation],
        # width, length, height -- nuScenes' order, different again.
        "size": [round(box.width, 4), round(box.length, 4), round(box.height, 4)],
        # Real part first.
        "rotation": [round(math.cos(half), 6), 0.0, 0.0, round(math.sin(half), 6)],
        "num_lidar_pts": 0,
        "num_radar_pts": 0,
    }


def generate_kitti_export(repo: ProjectRepository, splits: dict[str, list[str]]) -> BytesIO:
    """KITTI's directory layout: one label file per image, named by its stem."""
    from visiofirm.utils.export_utils import _context

    context = _context(repo, splits)
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for split, records in context.splits.items():
            for record in records:
                stem = Path(record.path).stem
                lines = [kitti_line(a) for a in context.of(record) if a.box3d]
                body = "\n".join(lines) + "\n" if lines else ""
                archive.writestr(f"{split}/label_2/{stem}.txt", body)
        archive.writestr("README.txt", _KITTI_README)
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
                for annotation in context.of(record)
                if annotation.box3d
            ]
            archive.writestr(f"{split}/sample_annotation.json", json.dumps(rows, indent=2))
        archive.writestr("README.txt", _NUSCENES_README)
    buffer.seek(0)
    return buffer


_KITTI_README = """KITTI 3D object labels exported from VisioFirm.

One file per image under <split>/label_2/, named after the image.
Fields: type truncated occluded alpha bbox(4) dimensions(h w l) location(x y z) rotation_y

Coordinates are the camera frame: +x right, +y down, +z forward, in metres.
`location` is the centre of the BOTTOM face, which is KITTI's convention.
`alpha` is -10 (unset): VisioFirm does not compute the observation angle.
The 2D bbox is the footprint drawn on the image, or zeros when none was.

Depth is estimated monocularly, so these are metric but not survey-grade.
"""

_NUSCENES_README = """nuScenes-style 3D annotations exported from VisioFirm.

One sample_annotation.json per split. `sample_token` is the image's filename
stem rather than a real nuScenes token -- there is no ego pose or sensor
calibration here to anchor one.

translation is the box centre in the global frame (+x forward, +y left, +z up),
size is [width, length, height], and rotation is a quaternion with the real
part first.

Depth is estimated monocularly, so these are metric but not survey-grade.
"""
