"""Point clouds as arrays: an image's depth map in 3D, or a converted 3D scene."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from visiofirm.errors import ValidationFailed


@dataclass(frozen=True, slots=True, eq=False)
class PointCloud:
    """``cloud.points`` is ``(N, 3)`` in metres: in the camera's frame for an image (+x right,
    +y down, +z forward), in the file's own frame for a 3D scene, where its boxes are too."""

    points: np.ndarray
    # (N, 3) uint8 RGB, or None when the scene has no colour.
    colours: np.ndarray | None
    # (N,) uint8, or None when the scene has none.
    intensity: np.ndarray | None
    # (M, 3) indices into ``points``: a mesh's triangles.
    faces: np.ndarray | None
    # (3, 3): turns the points so that -y is up.
    rotation: np.ndarray

    def __len__(self) -> int:
        return int(self.points.shape[0])

    def levelled(self) -> np.ndarray:
        """The points standing on their floor, -y up: how the viewer shows them."""
        return self.points @ self.rotation.T


def image_cloud(data: bytes) -> PointCloud:
    """Read ``GET /images/{filename}/pointcloud``."""
    from visiofirm.services.depth import CLOUD_HEADER, CLOUD_MAGIC, CLOUD_VERSION

    magic, version, count, _fx, _fy, _cx, _cy, *rotation = CLOUD_HEADER.unpack_from(data)
    if magic != CLOUD_MAGIC or version != CLOUD_VERSION:
        raise ValidationFailed("Not a point cloud this version of VisioFirm can read")
    start = CLOUD_HEADER.size
    return PointCloud(
        points=np.frombuffer(data, "<f4", count * 3, start).reshape(-1, 3),
        colours=np.frombuffer(data, np.uint8, count * 3, start + count * 12).reshape(-1, 3),
        intensity=None,
        faces=None,
        rotation=np.asarray(rotation, dtype=np.float64).reshape(3, 3),
    )


def scene_cloud(data: bytes, filename: str) -> PointCloud:
    """Read ``GET /scenes/{filename}/data``: the preview level and the rest, joined."""
    from visiofirm.services.scenes import HEADER, parse_header

    header = parse_header(data, filename)
    points, colours, intensity = [], [], []
    start = HEADER.size
    for count in (header.preview_points, header.points - header.preview_points):
        at = start
        points.append(np.frombuffer(data, "<f4", count * 3, at).reshape(-1, 3))
        at += count * 12
        if header.has_colour:
            colours.append(np.frombuffer(data, np.uint8, count * 3, at).reshape(-1, 3))
            at += count * 3
        if header.has_intensity:
            intensity.append(np.frombuffer(data, np.uint8, count, at))
        start += header.level_bytes(count)
    return PointCloud(
        # float64: a georeferenced scene's coordinates are beyond float32.
        points=np.concatenate(points).astype(np.float64) + np.asarray(header.origin),
        colours=np.concatenate(colours) if colours else None,
        intensity=np.concatenate(intensity) if intensity else None,
        faces=np.frombuffer(data, "<u4", header.faces * 3, start).reshape(-1, 3) if header.faces else None,
        rotation=header.levelling,
    )
