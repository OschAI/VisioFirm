"""Points placed on an item: read back from the geometry an annotation stores, checked, and boxed."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

from visiofirm.domain import Annotation, BBox


def derived_bbox(points: Sequence[Sequence[float]]) -> BBox | None:
    """The box around placed points; a single point or a straight line gets a 1 px side."""
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
    width = max(1.0, max_x - min_x)
    height = max(1.0, max_y - min_y)
    return BBox(min_x, min_y, width, height)


def normalise_point(raw: object) -> tuple[float, float, int]:
    """``[x, y, v]`` (or ``{x, y, v}``) to a float pair and a visibility of 0, 1 or 2."""
    if isinstance(raw, Mapping):
        x, y, v = raw.get("x"), raw.get("y"), raw.get("v", 2)
    elif isinstance(raw, (list, tuple)) and len(raw) >= 2:
        x, y = raw[0], raw[1]
        v = raw[2] if len(raw) >= 3 else 2
    else:
        raise ValueError("Each keypoint is [x, y, v]")
    if x is None or y is None or v is None or any(isinstance(part, bool) for part in (x, y, v)):
        raise ValueError("Keypoint coordinates and visibility must be numbers")
    try:
        fx, fy, fv = float(x), float(y), float(v)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Keypoint coordinates and visibility must be numbers") from None
    if fv not in (0.0, 1.0, 2.0):
        raise ValueError("Keypoint visibility is 0 (not labelled), 1 (occluded) or 2 (visible)")
    return fx, fy, int(fv)


def points_of(annotation: Annotation) -> list[tuple[float, float, int]]:
    """The keypoints stored on an annotation."""
    try:
        stored = json.loads(annotation.geometry or "{}")
    except json.JSONDecodeError:
        return []
    raw = stored.get("points", []) if isinstance(stored, dict) else []
    found: list[tuple[float, float, int]] = []
    try:
        for item in raw:
            found.append(normalise_point(item))
    except ValueError:
        return []
    return found


def point_of(annotation: Annotation) -> tuple[float, float]:
    """The location stored on an annotation; the origin when it cannot be read."""
    try:
        stored = json.loads(annotation.geometry or "{}")
    except json.JSONDecodeError:
        return 0.0, 0.0
    if not isinstance(stored, dict):
        return 0.0, 0.0
    try:
        return float(stored.get("x", 0.0)), float(stored.get("y", 0.0))
    except (TypeError, ValueError):
        return 0.0, 0.0
