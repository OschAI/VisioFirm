"""Boxes from a scene's points: one click on an object, and refitting a drawn box.

One click is three steps, each a library call where one exists:

1. **The support plane.** Objects stand on a floor or a table, and every
   point of that surface connects them to everything else on it. The largest
   roughly level plane *below* the click is found by RANSAC and set aside
   (and with it everything under it), unless the click was on it.
2. **The object.** The points still connected to the click -- each no further
   from the next than points of this scan are apart -- are the object: a radius graph from a
   k-d tree, split into connected components by scipy.
3. **The box.** The smallest level box round those points, its footprint
   OpenCV's minimum-area rectangle, levelled on the plane it was found on:
   it tilts with the plane when the scene's own up axis does not quite
   match it.

The search starts in a small neighbourhood of the click and widens while the
object reaches its edge, so a mug and a lorry both take one click.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from visiofirm.core.arrays import Doubles, Floats, Integers, Truths
from visiofirm.domain import Box3D
from visiofirm.errors import NothingThere
from visiofirm.services.scenes.levelling import levelled_on, turned
from visiofirm.services.scenes.stored import SceneHeader

UP = np.array([0.0, -1.0, 0.0])  # the levelled frame's up (see ``scenes``)

# The neighbourhood searched first, and the widest it grows to, in metres.
FIRST_RADIUS = 0.6
LAST_RADIUS = 19.2
# An object that comes this close to the neighbourhood's edge may run on past it.
EDGE_SHARE = 0.85
# The neighbourhood is thinned to one point per voxel this fraction of its
# radius across, so a wider search costs what a narrow one does and every
# part of it is equally dense, however close it was to the scanner.
VOXELS_PER_RADIUS = 100
# Two voxels belong together when nearer than this many voxels.
LINK_VOXELS = 2.5
# In a sparse scan, as from a car, points are further apart than that: there, as
# far as a point's this many-th neighbour. Along a scan line they are close, and
# the next line is far: on simulated scans fewer broke cars into lines, and more
# joined cars parked side by side.
LINK_NEIGHBOURS = 24
# The points nearest to the click, which say how far apart that is.
SPACING_SAMPLE = 64
# The neighbourhood searched first is at least this many links wide.
LINKS_PER_RADIUS = 4
# The click's nearest voxels, whose commonest group is the object.
SEED_NEIGHBOURS = 16
# Fewer points than this are no object to put a box round.
LEAST_POINTS = 8

# A support plane leans at most this far from the scene's up, and holds at
# least this share of the neighbourhood. Generous, because a scan's up is
# often only roughly its file's: an RGB-D camera looks down at the table.
PLANE_TILT_DEGREES = 45.0
PLANE_SUPPORT = 0.08
PLANE_TRIALS = 256
PLANE_SAMPLE = 20_000
# A surface is as thick as this many standard deviations of its points about
# the plane, and at least this many metres: thinner than that is noise.
BAND_SPREADS = 3.0
MIN_BAND = 0.003
# A click less than this many plane widths above a plane is on it: the
# tabletop clicked is the object, not what it stands on.
SEED_CLEARANCE = 3.0
# A plane holds an object up when its patch under it reaches this many times
# further than the object does.
SUPPORT_REACH = 2.0
# A plane tilted less than this is taken as level, so a box is not given a
# fraction of a degree of pitch by noise.
LEVEL_DEGREES = 2.0

# Refitting looks this much beyond the drawn box, as a share and in metres.
REFIT_MARGIN = 0.1
REFIT_PAD = 0.02
REFIT_TRIM_PERCENT = 0.5
# The floor is looked for in this share of the box's height, at its bottom.
REFIT_FLOOR_SHARE = 0.3
# A cluster holding more than this share of the scene's points is not an object.
WHOLE_SCENE_SHARE = 0.5
# Found standing on nothing and no taller than this share of its breadth, it is the ground.
FLAT_SHARE = 0.2
# The thinnest side a box is given, in metres.
MIN_SIDE = 0.01


def _upright_box(points: Floats) -> Box3D:
    """The smallest level box holding ``points``: OpenCV's minimum-area
    rectangle seen from above, standing from their lowest point to their highest.

    The smallest rather than :mod:`visiofirm.services.depth`'s L-shape fit,
    because a scan is made from all round: the whole footprint is there.
    """
    import cv2

    (u, v), (width, length), degrees = cv2.minAreaRect(points[:, [0, 2]].astype(np.float32))
    # The rectangle's first side runs at ``degrees`` from +x towards +z, which
    # is a box's width direction (cos yaw, -sin yaw) for yaw = -degrees.
    yaw = -np.radians(degrees)
    if width > length:
        width, length, yaw = length, width, yaw + np.pi / 2
    top, bottom = float(np.min(points[:, 1])), float(np.max(points[:, 1]))
    return Box3D(
        cx=float(u),
        cy=(top + bottom) / 2,
        cz=float(v),
        width=max(float(width), MIN_SIDE),
        length=max(float(length), MIN_SIDE),
        height=max(bottom - top, MIN_SIDE),
        yaw=float((yaw + np.pi) % (2 * np.pi) - np.pi),
    )


def _voxels(points: Floats, size: float) -> tuple[Integers, Floats]:
    """Which voxel each point falls in, numbered from 0, and one point standing for each."""
    cells = np.floor((points - points.min(axis=0)) / size).astype(np.int64)
    span = cells.max(axis=0) + 1
    keys = (cells[:, 0] * span[1] + cells[:, 1]) * span[2] + cells[:, 2]
    _, first, voxel = np.unique(keys, return_index=True, return_inverse=True)
    return voxel.astype(np.int64), points[first]


@dataclass(frozen=True)
class _Plane:
    """A floor or tabletop: ``normal @ p + offset`` is a point's height above it."""

    normal: Doubles  # unit, pointing up
    offset: float
    # How thick the surface is in the scan: points this close are part of it.
    band: float

    def above(self, points: Floats) -> Truths:
        higher: Truths = points @ self.normal + self.offset > self.band
        return higher


def _support_plane(points: Floats, seed: Doubles, threshold: float) -> _Plane | None:
    """The largest roughly level plane under ``seed``, at least ``threshold`` thick.

    Candidate planes come from random triples, all scored at once; the winner
    is refined by a least-squares fit to its inliers, whose spread then says
    how thick the scanned surface really is.
    """
    rng = np.random.default_rng(0)
    sample = points[rng.choice(len(points), min(len(points), PLANE_SAMPLE), replace=False)]
    triples = sample[rng.integers(0, len(sample), (PLANE_TRIALS, 3))]
    normals = np.cross(triples[:, 1] - triples[:, 0], triples[:, 2] - triples[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    usable = lengths > 1e-12
    normals = normals[usable] / lengths[usable, None]
    normals *= np.where(normals @ UP < 0, -1.0, 1.0)[:, None]
    offsets = -np.einsum("ij,ij->i", normals, triples[usable, 0])
    # Level enough to stand on, and with the click above it.
    keep = (normals @ UP >= np.cos(np.radians(PLANE_TILT_DEGREES))) & (
        normals @ seed + offsets > SEED_CLEARANCE * threshold
    )
    if not keep.any():
        return None
    normals, offsets = normals[keep], offsets[keep]
    support = (np.abs(sample @ normals.T + offsets) < threshold).sum(axis=0)
    best = int(np.argmax(support))
    if support[best] < PLANE_SUPPORT * len(sample):
        return None

    inliers = points[np.abs(points @ normals[best] + offsets[best]) < threshold]
    centre = inliers.mean(axis=0)
    normal = np.linalg.svd(inliers - centre, full_matrices=False)[2][2]
    normal = normal if normal @ UP >= 0 else -normal
    # A candidate that only passed under the click by leaning is not under it once refined.
    if normal @ (seed - centre) <= SEED_CLEARANCE * threshold:
        return None
    spread = float(np.std((inliers - centre) @ normal))
    return _Plane(normal, float(-normal @ centre), min(threshold, max(MIN_BAND, BAND_SPREADS * spread)))


def _spacing(points: Floats, seed: Doubles) -> float:
    """How far the points at the click are from their :data:`LINK_NEIGHBOURS`-th neighbours."""
    from scipy.spatial import cKDTree

    if len(points) <= LINK_NEIGHBOURS:
        return 0.0
    tree = cKDTree(points)
    _, nearest = tree.query(seed, k=min(SPACING_SAMPLE, len(points)))
    distances, _ = tree.query(points[nearest], k=[LINK_NEIGHBOURS + 1])  # the first is the point itself
    return float(np.median(distances))


def _connected(points: Floats, seed: Doubles, link: float) -> Truths:
    """Which points are joined to the click by steps shorter than ``link``.

    The click is answered by its nearest points' commonest group rather than
    the single nearest point's, which may be a stray on its own.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    tree = cKDTree(points)
    pairs = tree.query_pairs(link, output_type="ndarray")
    graph = coo_matrix(
        (np.ones(len(pairs), dtype=np.int8), (pairs[:, 0], pairs[:, 1])), shape=(len(points),) * 2
    )
    _, labels = connected_components(graph, directed=False)
    _, nearest = tree.query(seed, k=min(SEED_NEIGHBOURS, len(points)))
    group = np.argmax(np.bincount(labels[np.atleast_1d(nearest)]))
    same: Truths = labels == group
    return same


def _joined(voxels: Floats, at: Doubles, link: float, keep: Truths) -> Truths:
    """Which of the ``keep`` voxels are joined to the click."""
    chosen = np.flatnonzero(keep)
    if len(chosen) < LEAST_POINTS:
        raise NothingThere("Only the floor is there: click on an object", point=at.tolist())
    joined = np.zeros(len(voxels), dtype=bool)
    joined[chosen[_connected(voxels[chosen], at, link)]] = True
    return joined


def _holds_up(
    voxels: Floats,
    plane: _Plane,
    threshold: float,
    link: float,
    radius: float,
    joined: Truths,
) -> bool:
    """Whether ``plane`` is something the object stands on rather than part of it.

    A floor or a table runs on well past what stands on it; a chair's seat,
    under a click on its back, is no wider than the back. So the plane's
    patch under the object is measured against the object.
    """
    normal, offset = plane.normal, plane.offset
    centre = voxels[joined].mean(axis=0)
    foot = centre - (normal @ centre + offset) * normal
    on_plane = np.abs(voxels @ normal + offset) <= threshold
    if on_plane.sum() < LEAST_POINTS:
        return True
    patch = voxels[on_plane][_connected(voxels[on_plane], foot, link)]
    patch_reach = float(np.max(np.linalg.norm(patch - foot, axis=1)))
    object_reach = float(np.max(np.linalg.norm(voxels[joined] - foot, axis=1)))
    return patch_reach >= EDGE_SHARE * radius or patch_reach > SUPPORT_REACH * object_reach


def click_box(points: Floats, seed: Doubles, scene_points: int | None = None) -> Box3D:
    """The box round the object at ``seed``, from a scene's ``(N, 3)`` points, all in its levelled frame.

    ``points`` need only be those within :data:`LAST_RADIUS` of the seed, the
    whole scene then counting ``scene_points``.
    """
    at = seed.astype(np.float64)
    distance = np.linalg.norm(points - at, axis=1)
    spacing = _spacing(points, at)
    radius = FIRST_RADIUS
    while radius < min(LINKS_PER_RADIUS * spacing, LAST_RADIUS):
        radius *= 2
    while True:
        nearby = points[distance <= radius].astype(np.float64)
        if len(nearby) < LEAST_POINTS:
            raise NothingThere(
                "There are no points there to fit a box to: click on an object", point=at.tolist()
            )
        size = radius / VOXELS_PER_RADIUS
        threshold = max(2.0 * size, 0.01)
        link = max(LINK_VOXELS * size, spacing)
        voxel, voxels = _voxels(nearby, size)
        everything = np.ones(len(voxels), dtype=bool)
        plane = support = _support_plane(voxels, at, threshold)
        # The plane and everything beyond it go: a table's underside, its legs.
        joined = _joined(voxels, at, link, everything if plane is None else plane.above(voxels))
        if plane is not None and not _holds_up(voxels, plane, threshold, link, radius, joined):
            support = None
            joined = _joined(voxels, at, link, everything)
        members = nearby[joined[voxel]]
        reach = float(np.max(np.linalg.norm(members - at, axis=1)))
        if reach < EDGE_SHARE * radius or radius >= LAST_RADIUS:
            break
        radius *= 2
    if len(members) < LEAST_POINTS:
        raise NothingThere(
            "Too few points there belong together: draw the box by hand",
            points=len(members),
            point=at.tolist(),
        )
    if reach >= EDGE_SHARE * radius:
        raise NothingThere(
            "No separate object there, the points run on: draw the box by hand",
            radius_m=radius,
            point=at.tolist(),
        )
    # Nothing under it to set aside and everything joined: the room, not a
    # thing in it. (A coffee table filling a tabletop scan stands on a floor.)
    if support is None and len(members) > WHOLE_SCENE_SHARE * (scene_points or len(points)):
        raise NothingThere(
            "That joins most of the scene: click on an object standing on a floor or table", point=at.tolist()
        )

    levelling = np.eye(3) if support is None else levelled_on(support.normal, snap_degrees=LEVEL_DEGREES)
    box = _upright_box(members @ levelling.T)
    # No surface under it at all, and nothing to it but breadth: the ground itself.
    if plane is None and box.height < FLAT_SHARE * max(box.length, box.width):
        raise NothingThere("Only the floor is there: click on an object", point=at.tolist())
    return turned(box, levelling.T, np.zeros(3))


def fit_to_points(points: Floats, box: Box3D) -> Box3D:
    """``box`` shrunk or grown to the points inside it, its orientation kept.

    Looks a little beyond the box, so a box drawn slightly small still takes
    the object's edge; leaves out the floor or table it stands on; and ignores
    the extreme half percent on each side, so a stray point does not count.
    """
    rotation = np.array(box.rotation())
    centre = np.array([box.cx, box.cy, box.cz])
    half = _searched(box)
    near = points[np.linalg.norm(points - centre, axis=1) <= float(np.linalg.norm(half))]
    local = (near.astype(np.float64) - centre) @ rotation
    inside = local[(np.abs(local) <= half).all(axis=1)]
    # The floor under the object, if the box takes some in, is not the object.
    # It is a sliver of what the box holds, so it is looked for in the box's
    # bottom slab (+y is down), where it is most of what there is.
    bottom = inside[:, 1] >= half[1] * (1 - 2 * REFIT_FLOOR_SHARE)
    if bottom.sum() >= LEAST_POINTS:
        world = centre + inside @ rotation.T
        threshold = max(0.01, float(np.linalg.norm(half)) / 50)
        plane = _support_plane(world[bottom], centre, threshold)
        if plane is not None:
            inside = inside[plane.above(world)]
    if len(inside) < LEAST_POINTS:
        raise NothingThere(
            "Too few points inside the box to fit it: draw it round an object", points=len(inside)
        )
    low, high = np.percentile(inside, (REFIT_TRIM_PERCENT, 100.0 - REFIT_TRIM_PERCENT), axis=0)
    size = np.maximum(high - low, MIN_SIDE)
    middle = centre + rotation @ ((low + high) / 2)
    return replace(
        box,
        cx=float(middle[0]),
        cy=float(middle[1]),
        cz=float(middle[2]),
        width=float(size[0]),
        height=float(size[1]),
        length=float(size[2]),
    )


def _searched(box: Box3D) -> Doubles:
    """The half sides of the room :func:`fit_to_points` looks in round ``box``."""
    half: Doubles = np.array([box.width, box.height, box.length], dtype=np.float64) / 2
    return half * (1 + REFIT_MARGIN) + REFIT_PAD


def click_in_scene(header: SceneHeader, positions: Floats, at: Doubles) -> Box3D:
    """:func:`click_box` on a scene's stored points; only those it can reach are levelled."""
    return click_box(header.levelled_near(positions, at, LAST_RADIUS), at, len(positions))


def fit_in_scene(header: SceneHeader, positions: Floats, box: Box3D) -> Box3D:
    """:func:`fit_to_points` on a scene's stored points, ``box`` levelled; only those near it are levelled."""
    centre = np.array([box.cx, box.cy, box.cz])
    reach = float(np.linalg.norm(_searched(box)))
    return fit_to_points(header.levelled_near(positions, centre, reach), box)
