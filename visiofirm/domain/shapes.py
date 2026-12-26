"""The shapes an annotation can carry, in absolute pixels."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Self

from visiofirm.errors import ValidationFailed

# How far from a line, in parts of its length, points still count as on it; and the least side of a box, in pixels.
_FLAT = 1e-9
_SLIVER = 1e-3


@dataclass(frozen=True, slots=True)
class BBox:
    """Axis-aligned box in absolute pixels, ``xywh`` with a positive extent."""

    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        if not (self.width > 0 and self.height > 0):
            raise ValidationFailed(
                "Bounding box must have a positive extent",
                width=self.width,
                height=self.height,
            )

    @classmethod
    def from_xyxy(cls, x1: float, y1: float, x2: float, y2: float) -> Self:
        return cls(float(x1), float(y1), float(x2 - x1), float(y2 - y1))

    @classmethod
    def from_sequence(cls, values: Sequence[float]) -> Self:
        if len(values) != 4:
            raise ValidationFailed("Bounding box needs exactly 4 values", given=len(values))
        return cls(*(float(v) for v in values))

    @property
    def xyxy(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.x + self.width, self.y + self.height)

    @property
    def xywh(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.width, self.height)

    @property
    def area(self) -> float:
        return self.width * self.height

    def padded(self, pixels: float, *, bounds: tuple[int, int] | None = None) -> BBox:
        """Grow on every side, optionally clipped to an ``(width, height)`` image."""
        x1, y1, x2, y2 = (
            self.x - pixels,
            self.y - pixels,
            self.x + self.width + pixels,
            self.y + self.height + pixels,
        )
        if bounds is not None:
            max_x, max_y = bounds
            x1, y1 = max(0.0, x1), max(0.0, y1)
            x2, y2 = min(float(max_x), x2), min(float(max_y), y2)
        return BBox.from_xyxy(x1, y1, max(x1 + 1.0, x2), max(y1 + 1.0, y2))

    def clamped(self, width: int, height: int) -> BBox:
        """Move and shrink until the box sits inside a ``width`` x ``height`` frame.

        A tracker drifts boxes off the edge of the frame over time, and every
        write-back path had its own four-line copy of this.
        """
        x = max(0.0, min(self.x, float(width) - 1.0))
        y = max(0.0, min(self.y, float(height) - 1.0))
        return BBox(
            x, y, max(1.0, min(self.width, float(width) - x)), max(1.0, min(self.height, float(height) - y))
        )

    def iou(self, other: BBox) -> float:
        ax1, ay1, ax2, ay2 = self.xyxy
        bx1, by1, bx2, by2 = other.xyxy
        overlap = max(0.0, min(ax2, bx2) - max(ax1, bx1)) * max(0.0, min(ay2, by2) - max(ay1, by1))
        union = self.area + other.area - overlap
        return overlap / union if union > 0 else 0.0


@dataclass(frozen=True, slots=True)
class Polygon:
    """Closed polygon as a flat ``(x0, y0, x1, y1, ...)`` tuple of pixels."""

    points: tuple[float, ...]

    def __post_init__(self) -> None:
        if len(self.points) < 6 or len(self.points) % 2:
            raise ValidationFailed(
                "Polygon needs an even number of coordinates forming at least 3 points",
                given=len(self.points),
            )

    @classmethod
    def from_flat(cls, values: Sequence[float]) -> Self:
        return cls(tuple(float(v) for v in values))

    @classmethod
    def from_pairs(cls, pairs: Sequence[Sequence[float]]) -> Self:
        return cls(tuple(float(c) for pair in pairs for c in pair[:2]))

    @property
    def area(self) -> float:
        """Enclosed area (shoelace), which is what COCO's size thresholds measure for a mask."""
        xs, ys = self.points[0::2], self.points[1::2]
        parts = [xs[i - 1] * ys[i] - xs[i] * ys[i - 1] for i in range(len(xs))]
        if not math.isfinite(sum(map(abs, parts))):
            return math.inf  # fsum refuses what overflows
        # The digits of a plain sum depend on the version of Python.
        return abs(math.fsum(parts)) / 2

    @property
    def is_flat(self) -> bool:
        """Every point is on one line, so that it encloses nothing."""
        points = list(zip(self.points[0::2], self.points[1::2], strict=True))
        x0, y0 = points[0]
        dx, dy = max(((x - x0, y - y0) for x, y in points), key=lambda away: math.hypot(*away))
        return all(abs(dx * (y - y0) - dy * (x - x0)) <= _FLAT * (dx * dx + dy * dy) for x, y in points)

    def enclosing(self, label: str) -> Self:
        """Itself, refused when it has no area: what a new one has to have."""
        if self.is_flat:
            x, y = self.points[:2]
            raise ValidationFailed(
                f"The polygon of '{label}' at ({x:g}, {y:g}) has no area: all its points are on one line",
                label=label,
                points=list(self.points),
            )
        return self

    @property
    def bbox(self) -> BBox:
        """The box around it. That of points on a level or upright line, which imports have stored, is a sliver."""
        xs, ys = self.points[0::2], self.points[1::2]
        x, y = min(xs), min(ys)
        return BBox(x, y, max(max(xs) - x, _SLIVER), max(max(ys) - y, _SLIVER))


@dataclass(frozen=True, slots=True)
class Mask:
    """The pixels of one class on one image, as COCO's uncompressed RLE.

    ``counts`` alternate unlabelled and labelled runs, starting with an
    unlabelled one (zero long when the first pixel is labelled), over the
    pixels in column-major order -- COCO's order, so a mask is written to a
    COCO file as it is. A per-image label map is these masks, one per class.
    """

    height: int
    width: int
    counts: tuple[int, ...]

    def __post_init__(self) -> None:
        if self.height <= 0 or self.width <= 0:
            raise ValidationFailed("A mask needs a positive size", height=self.height, width=self.width)
        if any(run < 0 for run in self.counts) or sum(self.counts) != self.height * self.width:
            raise ValidationFailed(
                "Mask runs must be non-negative and cover the image exactly",
                covered=sum(self.counts),
                pixels=self.height * self.width,
            )

    @property
    def area(self) -> int:
        """Labelled pixels."""
        return sum(self.counts[1::2])

    @property
    def bbox(self) -> BBox | None:
        """The box around the labelled pixels, if there are any."""
        lefts, rights, tops, bottoms = [], [], [], []
        start = 0
        for index, run in enumerate(self.counts):
            if index % 2 and run:
                left, top = divmod(start, self.height)
                right, bottom = divmod(start + run - 1, self.height)
                lefts.append(left)
                rights.append(right)
                # A run into the next column has the bottom of one and the top of the other.
                tops.append(top if left == right else 0)
                bottoms.append(bottom if left == right else self.height - 1)
            start += run
        if not lefts:
            return None
        return BBox.from_xyxy(min(lefts), min(tops), max(rights) + 1, max(bottoms) + 1)

    def as_values(self) -> dict[str, list[int]]:
        """COCO's shape: ``{"size": [height, width], "counts": [...]}``."""
        return {"size": [self.height, self.width], "counts": list(self.counts)}

    @classmethod
    def from_values(cls, values: Mapping[str, Sequence[int]]) -> Mask:
        height, width = values["size"]
        return cls(int(height), int(width), tuple(int(run) for run in values["counts"]))
