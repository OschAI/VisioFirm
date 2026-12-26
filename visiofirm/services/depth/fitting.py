"""The 3D box of an object that one photograph shows from one side."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np

from visiofirm.core.arrays import Doubles, Floats
from visiofirm.domain import Box3D
from visiofirm.errors import NothingThere
from visiofirm.inference.depth import Intrinsics

# How far round the vertical the footprint search steps, in degrees. One
# degree is finer than anyone reads a yaw off a photograph.
YAW_STEP_DEGREES = 1.0
# The share of points ignored at each end of every extent. The edge of a SAM
# mask always catches a few pixels of whatever is behind the object, and those
# would otherwise set the box's size.
EXTENT_TRIM_PERCENT = 2.0
ENDS = (EXTENT_TRIM_PERCENT, 100.0 - EXTENT_TRIM_PERCENT)
# Enough points to fit a box well; more only costs time.
FIT_POINT_BUDGET = 20_000


# The least a side of the footprint measures, as a share of the other.
HIDDEN = 0.4


@dataclass(frozen=True, slots=True)
class _Footprint:
    """A rectangle on the ground: its turn, its sides and where their middles are along its own axes."""

    yaw: float
    width: float
    length: float
    across_mid: float
    along_mid: float


def fit_box(points: Floats) -> Box3D:
    """The upright box that best encloses an object's visible surface.

    ``points`` are the object's pixels lifted into the camera frame, ``(N, 3)``
    metres. The box stands on the camera's horizontal plane (pitch and roll
    zero, which the annotator can still change), so the fit is two problems:

    * **Height** is the vertical spread of the points.
    * **Footprint** is the rectangle round the points seen from above whose
      edges the points hug most closely, found by turning it through a
      quarter turn. That angle is the yaw. Closeness rather than the smallest
      area, because what a camera sees of a box from above is an L -- its two
      near faces -- and the rectangle along the L's diagonal encloses it in
      exactly the same area as the true one (Zhang et al., "Efficient L-shape
      fitting for vehicle detection using laser scanners", 2017).

    A single view sees only an object's near faces, so the footprint is short
    along any side the camera cannot see round. Where one side measures less
    than ``HIDDEN`` of the other, it is grown to that, *away from the camera*:
    the visible face stays where the depth map put it and the hidden part
    extends behind it. A crate seen square-on gets some depth instead of being
    a sheet; one seen corner-on already shows both sides and is left alone.

    Length is the longer side of the footprint, as KITTI and nuScenes have it.
    """
    points = np.asarray(points, dtype=np.float64)
    points = points[np.isfinite(points).all(axis=1)]
    if len(points) < 8:
        raise NothingThere(
            "Too few depth points on the object to fit a box: draw it by hand", points=len(points)
        )
    if len(points) > FIT_POINT_BUDGET:
        chosen = np.random.default_rng(0).choice(len(points), FIT_POINT_BUDGET, replace=False)
        points = points[chosen]

    top, bottom = np.percentile(points[:, 1], ENDS).tolist()
    seen = _footprint(points[:, [0, 2]])
    width, u_mid = _grown(seen.width, seen.across_mid, HIDDEN * seen.length)
    length, v_mid = _grown(seen.length, seen.along_mid, HIDDEN * seen.width)
    yaw = seen.yaw
    across, along = _directions(yaw)
    centre = across * u_mid + along * v_mid
    if width > length:
        # Length is the long side: turn the box a quarter so it is.
        width, length = length, width
        yaw += np.pi / 2
    yaw = float((yaw + np.pi) % (2 * np.pi) - np.pi)

    return Box3D(
        cx=float(centre[0]),
        cy=(top + bottom) / 2,
        cz=float(centre[1]),
        length=max(length, 0.05),
        width=max(width, 0.05),
        height=max(bottom - top, 0.05),
        yaw=yaw,
    )


def _directions(yaw: float) -> tuple[Doubles, Doubles]:
    """A box's width and length directions, on the ground (x, z)."""
    return np.array([np.cos(yaw), -np.sin(yaw)]), np.array([np.sin(yaw), np.cos(yaw)])


def _footprint(ground: Doubles) -> _Footprint:
    """The rectangle whose edges the points hug most closely."""
    # How near an edge a point has to be to count fully: a centimetre, or a
    # little more for a big object, so depth noise does not decide the angle.
    floor = max(0.01, 0.005 * float(np.hypot(*np.ptp(ground, axis=0))))
    best = _Footprint(0.0, 0.0, 0.0, 0.0, 0.0)
    closest = 0.0
    for degrees in np.arange(0.0, 90.0, YAW_STEP_DEGREES):
        yaw = float(np.radians(degrees))
        across, along = _directions(yaw)
        u, v = ground @ across, ground @ along
        u_low, u_high = np.percentile(u, ENDS).tolist()
        v_low, v_high = np.percentile(v, ENDS).tolist()
        gap = np.minimum(
            np.minimum(np.abs(u - u_low), np.abs(u_high - u)),
            np.minimum(np.abs(v - v_low), np.abs(v_high - v)),
        )
        closeness = float(np.sum(1.0 / np.maximum(gap, floor)))
        if closeness > closest * (1 + 1e-9):
            closest = closeness
            best = _Footprint(yaw, u_high - u_low, v_high - v_low, (u_low + u_high) / 2, (v_low + v_high) / 2)
    return best


def _grown(side: float, middle: float, least: float) -> tuple[float, float]:
    """A side the camera could not see round, grown to ``least`` away from the camera."""
    if side >= least:
        return side, middle
    return least, middle + float(np.sign(middle or 1.0)) * (least - side) / 2


# How far a box's outline on the photograph may stand off the object's own
# 2D extent: a share of that extent, plus a few pixels. A box round an object
# is bigger than its silhouette -- a car's corners stick out past its rounded
# body, and close to the camera perspective swells the near face -- so this
# only catches a box that is grossly wrong. The image's edge is never crossed.
SILHOUETTE_MARGIN = 0.25
SILHOUETTE_PIXELS = 4.0
# The smallest any side is shrunk to, in metres.
SILHOUETTE_FLOOR = 0.05
# The side along the line of sight is capped against the ones the photograph
# measures: three times the other ground side (a car seen end-on keeps its
# 4.5 m against 1.8 m) or one and a half times the height.
DEPTH_TO_SIDE = 3.0
DEPTH_TO_HEIGHT = 1.5
# ... and, to fit the outline, cut to no less than this share of the other side.
DEPTH_FLOOR = 0.3
Bounds = tuple[float, float, float, float]


def projected_bounds(box: Box3D, intrinsics: Intrinsics) -> Bounds | None:
    """The box's outline on the image, ``(left, top, right, bottom)`` in pixels.

    ``None`` when a corner is at or behind the camera, where it has no place
    on the image at all.
    """
    corners = np.asarray(box.corners(), dtype=np.float64)
    if (corners[:, 2] <= 0.05).any():
        return None
    u = corners[:, 0] * intrinsics.fx / corners[:, 2] + intrinsics.cx
    v = corners[:, 1] * intrinsics.fy / corners[:, 2] + intrinsics.cy
    return float(np.min(u)), float(np.min(v)), float(np.max(u)), float(np.max(v))


def _largest(fits: Callable[[float], bool], low: float, high: float) -> float | None:
    """The largest ``t`` in ``[low, high]`` with ``fits(t)``, by bisection; None if none."""
    if not fits(low):
        return None
    for _ in range(24):
        middle = (low + high) / 2
        low, high = (middle, high) if fits(middle) else (low, middle)
    return low


@dataclass(frozen=True, slots=True)
class _Outline:
    """An object's 2D extent on the photograph, and how far a box's may go past it."""

    silhouette: Bounds
    allowed: Bounds
    camera: Intrinsics

    @classmethod
    def of(cls, silhouette: Bounds, camera: Intrinsics, size: tuple[int, int]) -> _Outline:
        left, top, right, bottom = silhouette
        margin_x = SILHOUETTE_MARGIN * (right - left) + SILHOUETTE_PIXELS
        margin_y = SILHOUETTE_MARGIN * (bottom - top) + SILHOUETTE_PIXELS
        allowed = (
            max(0.0, left - margin_x),
            max(0.0, top - margin_y),
            min(float(size[0]), right + margin_x),
            min(float(size[1]), bottom + margin_y),
        )
        return cls(silhouette, allowed, camera)

    def fits(self, box: Box3D) -> bool:
        bounds = projected_bounds(box, self.camera)
        return bounds is not None and (
            bounds[0] >= self.allowed[0] - 0.5
            and bounds[1] >= self.allowed[1] - 0.5
            and bounds[2] <= self.allowed[2] + 0.5
            and bounds[3] <= self.allowed[3] + 0.5
        )

    def centred(self, box: Box3D) -> Box3D:
        """Slid onto the silhouette's centre, then inside the allowed area if it fits there."""
        left, top, right, bottom = self.silhouette
        for _ in range(3):
            bounds = projected_bounds(box, self.camera)
            if bounds is None:
                return box
            du = (left + right - bounds[0] - bounds[2]) / 2
            dv = (top + bottom - bounds[1] - bounds[3]) / 2
            if abs(du) < 0.5 and abs(dv) < 0.5:
                break
            box = self._moved(box, du, dv)
        bounds = projected_bounds(box, self.camera)
        if bounds is None:
            return box
        allowed = self.allowed
        return self._moved(
            box,
            _push(bounds[0], bounds[2], allowed[0], allowed[2]),
            _push(bounds[1], bounds[3], allowed[1], allowed[3]),
        )

    def _moved(self, box: Box3D, du: float, dv: float) -> Box3D:
        return replace(
            box, cx=box.cx + du * box.cz / self.camera.fx, cy=box.cy + dv * box.cz / self.camera.fy
        )


def _push(low: float, high: float, least: float, most: float) -> float:
    """What moves an extent between its limits; nothing when it is too long for them."""
    if high - low > most - least:
        return 0.0
    return max(0.0, least - low) - max(0.0, high - most)


def _length_is_deep(box: Box3D) -> bool:
    """Whether the length, and not the width, runs along the line of sight."""
    # The rotation's columns are the box's width, height and length directions.
    rotation = np.asarray(box.rotation(), dtype=np.float64)
    centre = np.array([box.cx, box.cy, box.cz])
    ray = centre / max(float(np.linalg.norm(centre)), 1e-9)
    return bool(abs(rotation[:, 2] @ ray) >= abs(rotation[:, 0] @ ray))


def fit_to_silhouette(box: Box3D, silhouette: Bounds, intrinsics: Intrinsics, size: tuple[int, int]) -> Box3D:
    """Hold a box to its object's outline on the photograph, and to the image.

    One photograph measures an object across the image well and along the
    line of sight badly: depth noise, and the background a mask's edge
    catches, spread the points out along the ray. A box fitted to them comes
    out deep -- a person forty metres long at thirty metres -- and its near
    corners project far outside the object and off the image.

    So, in order, each step only if the box still does not fit:

    1. the side along the line of sight is capped against the others;
    2. the box is slid across the image, at its depth, onto the object's
       ``silhouette`` (its 2D extent in pixels) -- often it is the right size
       in the wrong place, beside a cut-off object;
    3. that side is cut back, to ``DEPTH_FLOOR`` of the other at most;
    4. the whole box shrinks in proportion, re-centred as it goes.

    "Fits" means the outline stays within the silhouette plus a margin, and
    within the image.
    """
    outline = _Outline.of(silhouette, intrinsics, size)
    deep = _length_is_deep(box)
    depth, side = (box.length, box.width) if deep else (box.width, box.length)

    def with_depth(candidate: Box3D, depth: float) -> Box3D:
        return replace(candidate, length=depth) if deep else replace(candidate, width=depth)

    depth = min(depth, max(DEPTH_TO_SIDE * side, DEPTH_TO_HEIGHT * box.height))
    box = with_depth(box, depth)
    if outline.fits(box):
        return box
    box = outline.centred(box)
    if outline.fits(box):
        return box

    floor = min(depth, max(SILHOUETTE_FLOOR, DEPTH_FLOOR * side))
    cut = _largest(lambda d: outline.fits(with_depth(box, d)), floor, depth)
    if cut is not None:
        return with_depth(box, cut)
    return _shrunk(with_depth(box, floor), outline)


def _shrunk(box: Box3D, outline: _Outline) -> Box3D:
    def scaled(t: float) -> Box3D:
        length, width, height = (max(s * t, SILHOUETTE_FLOOR) for s in (box.length, box.width, box.height))
        return outline.centred(replace(box, length=length, width=width, height=height))

    smallest = min(1.0, SILHOUETTE_FLOOR / max(min(box.length, box.width, box.height), 1e-9))
    return scaled(_largest(lambda t: outline.fits(scaled(t)), smallest, 1.0) or smallest)
