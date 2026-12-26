"""Which way is up in a scan, and the turns between its file's frame and the levelled one."""

from __future__ import annotations

import warnings
from dataclasses import replace

import numpy as np

from visiofirm.core.arrays import Doubles, Floats
from visiofirm.domain import Box3D, UpAxis

# Turns a file's coordinates into the levelled frame, whose up is -y. "+z" is what
# lidar, surveying and CAD write, and maps the way KITTI's velodyne-to-camera
# convention does; "+y" is glTF's rule and what most OBJ files follow; "-y" is
# a camera frame (OpenCV, RGB-D scans), already the box frame.
ROTATIONS: dict[str, tuple[tuple[float, float, float], ...]] = {
    "+z": ((0.0, -1.0, 0.0), (0.0, 0.0, -1.0), (1.0, 0.0, 0.0)),
    "+y": ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, -1.0)),
    "-y": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
}
DEFAULT_UP: dict[str, str] = {
    ".ply": "+z",
    ".pcd": "+z",
    ".las": "+z",
    ".laz": "+z",
    ".stl": "+z",
    ".obj": "+y",
    ".glb": "+y",
    ".gltf": "+y",
}
# Up is read off at most this many points, each with this many neighbours.
UP_SAMPLE = 40_000
UP_NEIGHBOURS = 16
# What flipping up does to the levelled frame: half a turn about its x axis.
FLIP = np.diag([1.0, -1.0, -1.0])
# A point is on a plane when its neighbourhood is this flat: the smallest
# eigenvalue's share of the three.
UP_FLATNESS = 0.01
# Normals within this many degrees of one another are the same direction.
UP_SPREAD_DEGREES = 8.0
UP_CANDIDATES = 256
# The horizontal surfaces must outnumber the next family of planes (walls) by
# this much, or the scan has no clear floor and its format's convention holds.
UP_DOMINANCE = 3.0
# Each end of the scan along the normal, as a share of its span, where the
# floor (dense) and the ceiling (rarely scanned) are looked for.
UP_END_SHARE = 0.03
# An estimate this close to a format's axis is that axis, exactly.
UP_SNAP_DEGREES = 10.0
# With a rough up known beforehand -- a photograph's camera is held about
# level -- only planes within this many degrees of it can be the floor.
UP_PRIOR_DEGREES = 50.0


def turned(box: Box3D, rotation: Doubles, shift: Doubles) -> Box3D:
    """``box`` in another frame, whose coordinates are ``rotation @ p + shift``."""
    from scipy.spatial.transform import Rotation

    centre = rotation @ np.array([box.cx, box.cy, box.cz]) + shift
    # Box3D's rotation is Ry(yaw) Rx(pitch) Rz(roll): intrinsic Y-X-Z. A box
    # standing in a +z-up file is pitched a right angle in its frame, where
    # yaw and roll are one turn: scipy puts it all in yaw, exactly, and warns.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", "Gimbal lock", UserWarning)
        yaw, pitch, roll = Rotation.from_matrix(rotation @ np.array(box.rotation())).as_euler("YXZ")
    return replace(
        box,
        cx=float(centre[0]),
        cy=float(centre[1]),
        cz=float(centre[2]),
        yaw=float(yaw),
        pitch=float(pitch),
        roll=float(roll),
    )


def estimated_up(points: Floats, prior: Doubles | None = None) -> Doubles | None:
    """The scan's up, in its own frame, from its horizontal surfaces; None if it has no clear floor.

    Each point's normal is its neighbourhood's flattest direction. The most
    common direction among flat points is the vertical when the floor and the
    tabletops outnumber the walls, and the floor, the densest plane at one end
    along it, says which way is up.

    A ``prior`` -- a photograph's camera up -- settles both questions instead:
    the vertical is the most common direction within :data:`UP_PRIOR_DEGREES`
    of it, however much wall the picture holds, and up is its side.
    """
    from scipy.spatial import cKDTree

    rng = np.random.default_rng(0)
    sample = points[rng.choice(len(points), min(len(points), UP_SAMPLE), replace=False)]
    if len(sample) <= UP_NEIGHBOURS:
        return None
    _, neighbours = cKDTree(sample).query(sample, k=UP_NEIGHBOURS)
    around = sample[neighbours] - sample[neighbours].mean(axis=1, keepdims=True)
    values, vectors = np.linalg.eigh(np.einsum("nki,nkj->nij", around, around))
    flat = values[:, 0] < UP_FLATNESS * values.sum(axis=1)
    normals = vectors[flat, :, 0]
    if prior is not None:
        normals = normals[np.abs(normals @ prior) > np.cos(np.radians(UP_PRIOR_DEGREES))]
    if len(normals) < UP_CANDIDATES:
        return None
    same = np.cos(np.radians(UP_SPREAD_DEGREES))
    candidates = normals[rng.choice(len(normals), UP_CANDIDATES, replace=False)]
    agreeing = np.abs(normals @ candidates.T) > same
    best = int(agreeing.sum(axis=0).argmax())
    members = normals[agreeing[:, best]]
    vertical = np.linalg.eigh(members.T @ members)[1][:, 2]
    if prior is not None:
        return vertical if vertical @ prior > 0 else -vertical
    # The next family -- walls, mostly -- among what is well away from the vertical.
    across = np.cos(np.radians(30.0))
    rest = normals[np.abs(normals @ vertical) < across]
    picks = candidates[np.abs(candidates @ vertical) < across]
    second = (
        int((np.abs(rest @ picks.T) > same).sum(axis=0).max(initial=0)) if len(rest) and len(picks) else 0
    )
    if len(members) < UP_DOMINANCE * second:
        return None
    heights = points @ vertical
    low, high = np.percentile(heights, (0.5, 99.5))
    end = UP_END_SHARE * (high - low)
    floor_low = np.count_nonzero(heights < low + end) >= np.count_nonzero(heights > high - end)
    return vertical if floor_low else -vertical


def rotation_for(points: Floats, suffix: str, up_axis: UpAxis) -> Doubles:
    """The rotation from a file's frame into the levelled frame, whose up is -y."""
    if up_axis != "auto":
        return np.asarray(ROTATIONS[up_axis], dtype=np.float64)
    up = estimated_up(points)
    if up is None:
        return np.asarray(ROTATIONS[DEFAULT_UP.get(suffix, "+z")], dtype=np.float64)
    return levelled_on(up)


def levelled_on(up: Doubles, snap_degrees: float = UP_SNAP_DEGREES) -> Doubles:
    """The rotation into the levelled frame that stands a cloud on ``up``, a unit vector in its frame.

    An ``up`` within ``snap_degrees`` of one of :data:`ROTATIONS` is taken
    as that axis exactly.
    """
    from scipy.spatial.transform import Rotation

    box_up = np.array([0.0, -1.0, 0.0])
    # The format's own axis when the scan agrees with one; otherwise the
    # nearest of them, tipped by the least turn that levels the floor.
    nearest = np.asarray(max(ROTATIONS.values(), key=lambda rows: float(np.asarray(rows) @ up @ box_up)))
    turned = nearest @ up
    if np.degrees(np.arccos(np.clip(turned @ box_up, -1.0, 1.0))) <= snap_degrees:
        return nearest
    turn: Doubles = Rotation.align_vectors(box_up[None], turned[None])[0].as_matrix()
    levelling: Doubles = turn @ nearest
    return levelling
