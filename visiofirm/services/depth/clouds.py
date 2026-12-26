"""A photograph's point cloud, and how the browser gets it."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from visiofirm.core.arrays import Bytes, Doubles, Floats
from visiofirm.core.clouds import CLOUD_HEADER, CLOUD_MAGIC, CLOUD_VERSION
from visiofirm.db.repository import ProjectRepository
from visiofirm.inference.depth import Intrinsics
from visiofirm.services.depth.maps import map_of, read_image
from visiofirm.services.scenes.levelling import estimated_up, levelled_on

# Up in the camera frame, OpenCV's: y points down the picture.
CAMERA_UP = np.array([0.0, -1.0, 0.0])


@dataclass(frozen=True, slots=True)
class Cloud:
    """A coloured point cloud, ready to pack for the browser."""

    points: Floats  # (N, 3) metres
    colours: Bytes  # (N, 3)
    intrinsics: Intrinsics
    # Turns the camera frame onto the floor seen in it, for the view only;
    # see :func:`visiofirm.services.scenes.levelling.levelled_on`.
    rotation: Doubles  # (3, 3)

    def __len__(self) -> int:
        return int(self.points.shape[0])


def cloud_for_image(
    repo: ProjectRepository,
    image_path: str,
    *,
    model: str | None = None,
    device: str | None = None,
    stride: int = 2,
    hfov_degrees: float | None = None,
    max_depth: float | None = None,
) -> Cloud:
    """The point cloud the 3D view renders, estimating depth if needed."""
    depth = map_of(repo, image_path, model=model, device=device)
    camera = depth.camera(hfov_degrees)
    points, rgb = depth.unproject(read_image(image_path), camera, stride=stride, max_depth=max_depth)
    return Cloud(points=points, colours=rgb, intrinsics=camera, rotation=cloud_rotation(points))


def cloud_rotation(points: Floats) -> Doubles:
    """The turn that stands a photograph's cloud on the floor it shows, or on the camera's own up."""
    up = estimated_up(points.astype(np.float64), prior=CAMERA_UP)
    # Not snapped onto the camera's axes: a camera tipped a few degrees is tipped.
    return np.eye(3) if up is None else levelled_on(up, snap_degrees=0.0)


def pack(cloud: Cloud) -> bytes:
    """Serialise a cloud for the browser.

    A binary payload rather than JSON: 250 000 points is 3 MB packed and about
    25 MB as text, and ``Float32Array`` can take the bytes as they arrive.
    Layout is a 64-byte header -- the camera, then the turn that levels the
    view, row-major -- then the positions, then the colours.
    """
    header = CLOUD_HEADER.pack(
        CLOUD_MAGIC,
        CLOUD_VERSION,
        len(cloud),
        cloud.intrinsics.fx,
        cloud.intrinsics.fy,
        cloud.intrinsics.cx,
        cloud.intrinsics.cy,
        *cloud.rotation.ravel(),
    )
    return b"".join(
        (
            header,
            np.ascontiguousarray(cloud.points, dtype="<f4").tobytes(),
            np.ascontiguousarray(cloud.colours, dtype=np.uint8).tobytes(),
        )
    )
