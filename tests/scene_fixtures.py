"""Small synthetic 3D scenes, made in the test rather than committed.

A floor with a crate and a drum standing on it, +z up as lidar and most PLY
files have it, so the unit tests and the browser sessions have objects with
known boxes to click on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from visiofirm.domain import Box3D

FLOOR = (180, 180, 180)


@dataclass(frozen=True)
class Solid:
    """An upright box-shaped object standing on the floor, in the file's +z-up frame."""

    centre: tuple[float, float]  # x, y on the floor
    size: tuple[float, float, float]  # along x, along y, height
    colour: tuple[int, int, int]


SOLIDS = (
    Solid(centre=(1.0, 0.5), size=(0.6, 0.4, 0.5), colour=(200, 40, 40)),
    Solid(centre=(-1.2, -0.8), size=(0.5, 0.5, 0.9), colour=(40, 70, 200)),
)


def _surface(rng: np.random.Generator, solid: Solid, count: int) -> np.ndarray:
    """Points on the sides and top of ``solid``: what a scan all round it sees."""
    low = np.array([solid.centre[0] - solid.size[0] / 2, solid.centre[1] - solid.size[1] / 2, 0.0])
    high = low + np.array(solid.size)
    points = rng.uniform(low, high, (count, 3))
    face = rng.integers(0, 5, count)  # +-x, +-y, top: the bottom is on the floor
    axis = np.minimum(face // 2, 2)
    side = np.where(face % 2 == 0, high[axis], low[axis])
    side[face == 4] = high[2]
    points[np.arange(count), axis] = side
    return points


def room(points: int = 400_000, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """A 6 m square floor and :data:`SOLIDS` on it: ``(N, 3)`` float32 metres, ``(N, 3)`` RGB bytes."""
    rng = np.random.default_rng(seed)
    per_solid = points // 8
    floor_count = points - per_solid * len(SOLIDS)
    parts = [np.c_[rng.uniform(-3, 3, (floor_count, 2)), rng.normal(0, 0.002, floor_count)]]
    colours = [np.tile(FLOOR, (floor_count, 1))]
    for solid in SOLIDS:
        parts.append(_surface(rng, solid, per_solid))
        colours.append(np.tile(solid.colour, (per_solid, 1)))
    return np.concatenate(parts).astype(np.float32), np.concatenate(colours).astype(np.uint8)


def camera_scan(points: np.ndarray, pitch_degrees: float = 25.0) -> np.ndarray:
    """``points`` as a depth camera looking down at them records them: -y up, tipped by ``pitch_degrees``.

    The frame RGB-D reconstructions are saved in, PLY or not, so neither +z
    nor any other axis of the file is up.
    """
    to_camera = np.array([(0.0, -1.0, 0.0), (0.0, 0.0, -1.0), (1.0, 0.0, 0.0)])
    pitch = np.radians(pitch_degrees)
    tip = np.array(
        [(1.0, 0.0, 0.0), (0.0, np.cos(pitch), -np.sin(pitch)), (0.0, np.sin(pitch), np.cos(pitch))]
    )
    return (points.astype(np.float64) @ (tip @ to_camera).T).astype(np.float32)


def ply_bytes(points: np.ndarray, colours: np.ndarray | None = None, *, ascii: bool = False) -> bytes:
    """``points`` as a PLY file, binary little-endian or ASCII, with RGB when given."""
    fields = [("x", "<f4"), ("y", "<f4"), ("z", "<f4")]
    if colours is not None:
        fields += [("red", "u1"), ("green", "u1"), ("blue", "u1")]
    vertex = np.empty(len(points), dtype=fields)
    vertex["x"], vertex["y"], vertex["z"] = points.T
    if colours is not None:
        vertex["red"], vertex["green"], vertex["blue"] = colours.T
    kinds = {"<f4": "float", "u1": "uchar"}
    header = [
        "ply",
        f"format {'ascii' if ascii else 'binary_little_endian'} 1.0",
        f"element vertex {len(points)}",
        *(f"property {kinds[kind]} {name}" for name, kind in fields),
        "end_header",
    ]
    head = ("\n".join(header) + "\n").encode()
    if not ascii:
        return head + vertex.tobytes()
    rows = (" ".join(str(value) for value in row) for row in vertex.tolist())
    return head + "\n".join(rows).encode() + b"\n"


def kitti_to_box(line: str) -> Box3D:
    """Read a KITTI line back, so the conversion can be checked both ways."""
    fields = line.split()
    height, width, length = (float(v) for v in fields[8:11])
    cx, base_y, cz = (float(v) for v in fields[11:14])
    yaw = math.remainder(float(fields[14]) + math.pi / 2, 2 * math.pi)  # KITTI's 0 is long along +x
    return Box3D(cx=cx, cy=base_y - height / 2, cz=cz, length=length, width=width, height=height, yaw=yaw)
