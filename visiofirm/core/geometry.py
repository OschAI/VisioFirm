"""Rotated boxes as corners, and back: what exports, imports and agreement share."""

from __future__ import annotations

import math

from visiofirm.domain import Annotation


def rotated_corners(annotation: Annotation) -> list[float]:
    """Flat ``[x0, y0, x1, y1, ...]`` corners of a rotated box, in pixels.

    Rotation is applied about the box centre, matching how the canvas draws it.
    """
    box = annotation.box
    if box is None:
        return []
    cx, cy = box.x + box.width / 2, box.y + box.height / 2
    angle = math.radians(annotation.rotation or 0.0)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    half_w, half_h = box.width / 2, box.height / 2

    flat: list[float] = []
    for dx, dy in ((-half_w, -half_h), (half_w, -half_h), (half_w, half_h), (-half_w, half_h)):
        flat.extend((dx * cos_a - dy * sin_a + cx, dx * sin_a + dy * cos_a + cy))
    return flat


def obb_from_corners(flat: list[float]) -> tuple[tuple[float, float, float, float], float]:
    """Four corners (flat x,y pairs) to ``(x, y, w, h)`` plus rotation about the centre.

    The inverse of :func:`rotated_corners`: the extents of the
    turned corners would grow the object on every round trip.
    """
    xs, ys = flat[0::2], flat[1::2]
    sides = [math.hypot(xs[(i + 1) % 4] - xs[i], ys[(i + 1) % 4] - ys[i]) for i in range(4)]
    along, across = (sides[0] + sides[2]) / 2, (sides[1] + sides[3]) / 2
    rotation = math.degrees(math.atan2(ys[1] - ys[0], xs[1] - xs[0]))
    return (
        (sum(xs) / 4 - along / 2, sum(ys) / 4 - across / 2, max(along, 1e-3), max(across, 1e-3)),
        rotation,
    )
