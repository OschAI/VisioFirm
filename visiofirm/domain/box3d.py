"""An oriented box in three dimensions."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from visiofirm.errors import ValidationFailed


@dataclass(frozen=True, slots=True)
class Box3D:
    """An oriented 3D box, in metres, in the camera frame.

    The frame is OpenCV's -- +x right, +y down, +z forward -- which is also
    KITTI's camera frame; only its angle starts elsewhere, see ``services.exports.scenes``.
    A box drawn in a 3D scene is in that scene's file's own frame instead,
    whatever way up it is: the scene keeps its coordinates, and only its view
    is levelled. Only a box lifted from a photograph has to be in front of the
    camera, and that is checked where such boxes arrive.
    The centre is the true centre of the box, unlike KITTI's on-disk form,
    where ``y`` is the bottom face.

    Orientation is yaw, pitch and roll, applied in that order to the box's
    own axes: yaw about the camera's down axis, then pitch about the box's
    width axis, then roll about its length axis -- ``R = Ry(yaw) Rx(pitch)
    Rz(roll)``. With pitch and roll at zero that is the plain yaw it used to
    be, and a box stored before they existed reads back with both at zero.
    nuScenes' quaternion carries all three; KITTI has only ``rotation_y``, a
    quarter turn from the yaw, so a KITTI export drops the tilt.
    """

    cx: float
    cy: float
    cz: float
    length: float  # along +z, the camera's view direction
    width: float  # along +x
    height: float  # along +y
    yaw: float = 0.0  # radians about the camera's +y (down) axis
    pitch: float = 0.0  # radians about the box's own width (+x) axis
    roll: float = 0.0  # radians about the box's own length (+z) axis

    def __post_init__(self) -> None:
        for name, extent in (("length", self.length), ("width", self.width), ("height", self.height)):
            if extent <= 0:
                raise ValidationFailed("3D box needs a positive extent", field=name)

    @classmethod
    def from_values(cls, values: Mapping[str, float]) -> Box3D:
        return cls(
            cx=float(values["cx"]),
            cy=float(values["cy"]),
            cz=float(values["cz"]),
            length=float(values["length"]),
            width=float(values["width"]),
            height=float(values["height"]),
            yaw=float(values.get("yaw", 0.0)),
            pitch=float(values.get("pitch", 0.0)),
            roll=float(values.get("roll", 0.0)),
        )

    def as_values(self) -> dict[str, float]:
        return {
            "cx": self.cx,
            "cy": self.cy,
            "cz": self.cz,
            "length": self.length,
            "width": self.width,
            "height": self.height,
            "yaw": self.yaw,
            "pitch": self.pitch,
            "roll": self.roll,
        }

    def rotation(self) -> tuple[tuple[float, float, float], ...]:
        """The 3x3 rotation, rows, taking the box's own axes to the camera's.

        ``Ry(yaw) @ Rx(pitch) @ Rz(roll)``. Its columns are the box's width,
        height and length directions in the camera frame.
        """
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        cr, sr = math.cos(self.roll), math.sin(self.roll)
        return (
            (cy * cr + sy * sp * sr, -cy * sr + sy * sp * cr, sy * cp),
            (cp * sr, cp * cr, -sp),
            (-sy * cr + cy * sp * sr, sy * sr + cy * sp * cr, cy * cp),
        )

    def corners(self) -> tuple[tuple[float, float, float], ...]:
        """The eight corners, rotation applied, in the camera frame.

        Order is the four bottom corners then the four top ones, each
        anticlockwise seen from above, which is what a wireframe wants.
        "Bottom" is the box's own: tilt it and the face moves with it.
        """
        r = self.rotation()
        half_w, half_h, half_l = self.width / 2, self.height / 2, self.length / 2
        points = []
        for dy in (half_h, -half_h):  # +y is down, so bottom first
            for dx, dz in ((-half_w, -half_l), (half_w, -half_l), (half_w, half_l), (-half_w, half_l)):
                points.append(
                    (
                        self.cx + r[0][0] * dx + r[0][1] * dy + r[0][2] * dz,
                        self.cy + r[1][0] * dx + r[1][1] * dy + r[1][2] * dz,
                        self.cz + r[2][0] * dx + r[2][1] * dy + r[2][2] * dz,
                    )
                )
        return tuple(points)
