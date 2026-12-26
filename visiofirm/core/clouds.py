"""The binary layouts of the point clouds a server sends: a photograph's, and a converted 3D scene's.

:mod:`visiofirm.services.depth.clouds` and :mod:`visiofirm.services.scenes` write
them; the SDK reads them, and so does the viewer in the browser.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Self

import numpy as np
from numpy.typing import NDArray

from visiofirm.errors import ValidationFailed

# magic (so a stale response fails loudly), version, points, fx, fy, cx, cy, rotation (3x3, row-major).
CLOUD_HEADER = struct.Struct("<4sIIffff9f")
CLOUD_MAGIC, CLOUD_VERSION = b"VFPC", 2

SCENE_MAGIC, SCENE_VERSION = b"VFSC", 2
# magic, version, points, preview points, faces, flags, origin (float64 x3),
# rotation (float32 3x3, row-major), bounds min and max (float32 x3), padding.
SCENE_HEADER = struct.Struct("<4sIIIII3d9f3f3f4x")
_FLAG_COLOUR = 1
_FLAG_INTENSITY = 2


@dataclass(frozen=True, slots=True)
class SceneLayout:
    """What a converted scene's header says, and where its arrays start."""

    points: int
    preview_points: int
    faces: int
    has_colour: bool
    has_intensity: bool
    origin: tuple[float, float, float]  # what the stored points are offsets from
    rotation: tuple[float, ...]  # 3x3, row-major: levelled = rotation @ (file - origin)
    bounds_min: tuple[float, float, float]  # in the file's frame
    bounds_max: tuple[float, float, float]

    @classmethod
    def unpack(cls, raw: bytes, name: str) -> Self:
        """The header a converted scene starts with; ``name`` is for the refusals."""
        if len(raw) < SCENE_HEADER.size:
            raise ValidationFailed("Truncated scene file", scene=name)
        magic, version, points, preview, faces, flags, *rest = SCENE_HEADER.unpack_from(raw)
        if magic != SCENE_MAGIC or version != SCENE_VERSION:
            raise ValidationFailed("Not a converted scene of this version", scene=name)
        return cls(
            points=points,
            preview_points=preview,
            faces=faces,
            has_colour=bool(flags & _FLAG_COLOUR),
            has_intensity=bool(flags & _FLAG_INTENSITY),
            origin=(rest[0], rest[1], rest[2]),
            rotation=tuple(rest[3:12]),
            bounds_min=(rest[12], rest[13], rest[14]),
            bounds_max=(rest[15], rest[16], rest[17]),
        )

    def pack(self) -> bytes:
        return SCENE_HEADER.pack(
            SCENE_MAGIC,
            SCENE_VERSION,
            self.points,
            self.preview_points,
            self.faces,
            _FLAG_COLOUR * self.has_colour | _FLAG_INTENSITY * self.has_intensity,
            *self.origin,
            *self.rotation,
            *self.bounds_min,
            *self.bounds_max,
        )

    def level_bytes(self, count: int) -> int:
        """The bytes one level of ``count`` points takes, padded to four."""
        size = count * (12 + 3 * self.has_colour + self.has_intensity)
        return -(-size // 4) * 4

    @property
    def size(self) -> int:
        """The whole file's size."""
        rest = self.points - self.preview_points
        levels = self.level_bytes(self.preview_points) + self.level_bytes(rest)
        return SCENE_HEADER.size + levels + self.faces * 12

    @property
    def levelling(self) -> NDArray[np.float64]:
        return np.asarray(self.rotation, dtype=np.float64).reshape(3, 3)
