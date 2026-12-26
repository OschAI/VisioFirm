"""A depth map in colours, for the editor's Depth view."""

from __future__ import annotations

import numpy as np
from PIL import Image

from visiofirm.core.arrays import Bytes
from visiofirm.inference.depth import DepthMap

# A compact turbo. Nine anchors interpolated per channel land within a few
# levels of the real thing, and keep the depth view from depending on
# matplotlib -- which is an optional extra, while the depth view is not.
TURBO_ANCHORS: tuple[tuple[float, int, int, int], ...] = (
    (0.000, 48, 18, 59),
    (0.125, 70, 107, 227),
    (0.250, 54, 174, 248),
    (0.375, 29, 225, 194),
    (0.500, 103, 250, 112),
    (0.625, 191, 237, 55),
    (0.750, 249, 186, 35),
    (0.875, 249, 110, 20),
    (1.000, 122, 4, 3),
)
# What a pixel with no estimate is painted. Near-black, so a masked sky reads
# as "the model could not say" rather than as a depth.
NO_ESTIMATE = (11, 15, 25)


def colourise(depth: DepthMap) -> Bytes:
    """A depth map as an 8-bit RGB image, ready to show on the canvas.

    Two decisions make the difference between a readable map and a grey smear,
    and the viewer gets neither for free from a 16-bit PNG:

    * **Inverse depth, not metres.** A street scene runs from ten metres to
      the horizon, so a linear ramp spends almost the whole colour range on
      the far field and leaves everything you are annotating one flat shade.
    * **Percentile ends, not the extremes.** A handful of stray far pixels
      would otherwise set the scale for the entire image.

    Pixels the model marked invalid are painted flat rather than coloured as
    if they had an estimate.
    """
    valid = depth.valid
    if not valid.any():
        return np.full((depth.height, depth.width, 3), NO_ESTIMATE, dtype=np.uint8)

    inverse = np.zeros(depth.data.shape, dtype=np.float32)
    inverse[valid] = 1.0 / depth.data[valid]
    near, far = np.percentile(inverse[valid], (2, 98))
    scaled = np.clip((inverse - near) / max(float(far - near), 1e-6), 0.0, 1.0)

    stops = np.array([anchor[0] for anchor in TURBO_ANCHORS], dtype=np.float32)
    rgb = np.stack(
        [np.interp(scaled, stops, [anchor[channel] for anchor in TURBO_ANCHORS]) for channel in (1, 2, 3)],
        axis=-1,
    ).astype(np.uint8)
    rgb[~valid] = NO_ESTIMATE
    return rgb


def preview_png(depth: DepthMap) -> bytes:
    """The colourised map as PNG bytes, for the editor's Depth view."""
    import io

    buffer = io.BytesIO()
    Image.fromarray(colourise(depth)).save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
