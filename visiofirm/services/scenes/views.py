"""Pictures of a scene from above: the grid's thumbnail, and what a model is shown."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from visiofirm.core.arrays import Bytes, Floats
from visiofirm.domain import Box3D
from visiofirm.storage import THUMBNAIL_SIDE, atomic_write

BACKGROUND = (26, 19, 17)  # the viewer's #11131a, in OpenCV's BGR


@dataclass(frozen=True, slots=True)
class TopView:
    """A picture of a scene from above, and how its pixels map back to metres.

    Looking down the levelled frame's +y, so +x runs right and +z runs up the
    picture: ``x = left + column / scale`` and ``z = top - row / scale``.
    """

    image: Bytes  # (H, W, 3) uint8, BGR
    scale: float  # pixels per metre
    left: float
    top: float

    def pixel(self, x: float, z: float) -> tuple[int, int]:
        return round((x - self.left) * self.scale), round((self.top - z) * self.scale)


def top_view(points: Floats, colours: Bytes | None, side: int) -> TopView:
    """The scene from above, each pixel the colour of its highest point.

    Without colours a point is coloured by its height, on the same ramp the
    viewer uses for "colour by height".
    """
    import cv2

    if colours is None:
        height = -points[:, 1]
        span = max(float(np.ptp(height)), 1e-6)
        ramp = np.rint((height - np.min(height)) * 255.0 / span).astype(np.uint8)
        bgr = cv2.applyColorMap(ramp.reshape(-1, 1), cv2.COLORMAP_TURBO).reshape(-1, 3)
    else:
        bgr = colours[:, ::-1]
    low = points[:, [0, 2]].min(axis=0)
    high = points[:, [0, 2]].max(axis=0)
    scale = (side - 1) / max(float(np.max(high - low)), 1e-6)
    width = int((high[0] - low[0]) * scale) + 1
    height_px = int((high[1] - low[1]) * scale) + 1
    columns = ((points[:, 0] - low[0]) * scale).astype(np.int64)
    rows = ((high[1] - points[:, 2]) * scale).astype(np.int64)
    pixel = rows * width + columns
    # Sorted by pixel, then by y: +y is down, so the highest point comes first.
    order = np.lexsort((points[:, 1], pixel))
    first = np.unique(pixel[order], return_index=True)[1]
    canvas = np.empty((height_px * width, 3), dtype=np.uint8)
    canvas[:] = BACKGROUND
    canvas[pixel[order][first]] = bgr[order][first]
    return TopView(canvas.reshape(height_px, width, 3), scale, float(low[0]), float(high[1]))


def draw_boxes(view: TopView, boxes: list[tuple[str, Box3D, tuple[int, int, int]]]) -> Bytes:
    """``view`` with each box's footprint outlined and captioned, for a model to read."""
    import cv2

    image = view.image.copy()
    for caption, box, colour in boxes:
        footprint = np.array([view.pixel(x, z) for x, _, z in box.corners()[:4]], dtype=np.int32)
        cv2.polylines(image, [footprint], isClosed=True, color=colour, thickness=2)
        anchor = footprint.min(axis=0)
        cv2.putText(
            image,
            caption,
            (int(anchor[0]), max(12, int(anchor[1]) - 4)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            colour,
            1,
            cv2.LINE_AA,
        )
    return image


def write_thumbnail(target: Path, points: Floats, colours: Bytes | None) -> None:
    """The grid's preview of a scene: the view from above, as the image grid's WebP."""
    from PIL import Image

    view = top_view(points, colours, THUMBNAIL_SIDE)
    with atomic_write(target) as partial:
        Image.fromarray(view.image[:, :, ::-1]).save(partial, format="WEBP", quality=80, method=4)
