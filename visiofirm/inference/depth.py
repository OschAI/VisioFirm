"""Monocular depth estimation.

YOLO26's depth heads return metres directly -- not disparity, not a normalised
0-1 map -- so the output can be unprojected into a point cloud without a
calibration step. Everything downstream (the 3D box editor, the KITTI export)
assumes metres because of that.

Imports torch through ultralytics, so it is loaded only when depth is asked
for; see :mod:`visiofirm.inference.registry` for why that matters.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from visiofirm.errors import InferenceFailed, ValidationFailed

logger = logging.getLogger(__name__)

# Smallest first: a laptop should get a usable default, not the best one.
DEPTH_MODELS = (
    "yolo26n-depth.pt",
    "yolo26s-depth.pt",
    "yolo26m-depth.pt",
    "yolo26l-depth.pt",
    "yolo26x-depth.pt",
)
DEFAULT_MODEL = DEPTH_MODELS[0]

# A plausible horizontal field of view for an ordinary photograph. Unprojection
# is linear in 1/f, so getting this wrong shears the cloud along x and y and
# leaves z untouched -- which is why it is adjustable from the viewer rather
# than baked in.
DEFAULT_HFOV_DEGREES = 60.0


@dataclass(frozen=True, slots=True)
class Intrinsics:
    """A pinhole camera, in pixels."""

    fx: float
    fy: float
    cx: float
    cy: float

    @classmethod
    def assumed(cls, width: int, height: int, hfov_degrees: float = DEFAULT_HFOV_DEGREES) -> Intrinsics:
        """Intrinsics for an image whose camera is unknown.

        Square pixels and a centred principal point, with the focal length
        derived from the horizontal field of view.
        """
        if not 10.0 <= hfov_degrees <= 170.0:
            raise ValidationFailed("Field of view is out of range", hfov=hfov_degrees)
        focal = (width / 2.0) / math.tan(math.radians(hfov_degrees) / 2.0)
        return cls(fx=focal, fy=focal, cx=(width - 1) / 2.0, cy=(height - 1) / 2.0)


@dataclass(frozen=True, slots=True)
class DepthMap:
    """Per-pixel depth in metres, aligned with the image it came from."""

    data: np.ndarray  # (H, W) float32
    model: str

    @property
    def height(self) -> int:
        return int(self.data.shape[0])

    @property
    def width(self) -> int:
        return int(self.data.shape[1])

    @property
    def range(self) -> tuple[float, float]:
        finite = self.data[np.isfinite(self.data)]
        if finite.size == 0:
            return (0.0, 1.0)
        return (float(finite.min()), float(finite.max()))

    def to_png16(self) -> tuple[np.ndarray, float, float]:
        """Quantise to 16-bit for storage, with the scale needed to undo it.

        A float32 map is four bytes a pixel; a PNG of the same map is around a
        twentieth of that, and 65 535 steps across a scene's depth range is
        finer than the estimate itself.
        """
        low, high = self.range
        span = max(high - low, 1e-6)
        scaled = np.clip((self.data - low) / span, 0.0, 1.0)
        return (scaled * 65535.0).astype(np.uint16), low, high

    @classmethod
    def from_png16(cls, raw: np.ndarray, low: float, high: float, model: str) -> DepthMap:
        span = max(high - low, 1e-6)
        return cls(data=raw.astype(np.float32) / 65535.0 * span + low, model=model)

    def unproject(
        self,
        colours: np.ndarray,
        intrinsics: Intrinsics,
        *,
        stride: int = 1,
        max_depth: float | None = None,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Lift the map into a coloured point cloud in the camera frame.

        Returns ``(points, colours)`` as ``(N, 3)`` float32 metres and
        ``(N, 3)`` uint8 RGB. ``stride`` is how the caller hits a point budget:
        a 1080p image at stride 2 is around 260 000 points.
        """
        if colours.shape[:2] != self.data.shape:
            raise InferenceFailed(
                "Depth map and image differ in size",
                depth=self.data.shape, image=colours.shape[:2],
            )
        stride = max(1, int(stride))
        z = self.data[::stride, ::stride].astype(np.float32)
        rows, columns = np.mgrid[0:self.height:stride, 0:self.width:stride]

        x = (columns - intrinsics.cx) * z / intrinsics.fx
        y = (rows - intrinsics.cy) * z / intrinsics.fy
        points = np.stack((x, y, z), axis=-1).reshape(-1, 3)
        rgb = colours[::stride, ::stride].reshape(-1, 3)

        keep = np.isfinite(points).all(axis=1) & (points[:, 2] > 0)
        if max_depth is not None:
            keep &= points[:, 2] <= max_depth
        return points[keep].astype(np.float32), rgb[keep].astype(np.uint8)


@lru_cache(maxsize=2)
def _load(model_name: str):
    from ultralytics import YOLO

    from visiofirm.utils.downloader import get_or_download_model

    return YOLO(get_or_download_model(model_name))


def estimate(image: np.ndarray, *, model: str = DEFAULT_MODEL, device: str | None = None) -> DepthMap:
    """Depth in metres for one RGB image, at the image's own resolution."""
    if model not in DEPTH_MODELS:
        raise ValidationFailed("Unknown depth model", model=model, supported=list(DEPTH_MODELS))

    from visiofirm.config import get_settings
    from visiofirm.inference.device import DevicePolicy

    policy = DevicePolicy.resolve(device or get_settings().device)
    try:
        # The same guard every other backend uses: no autograd graph, and the
        # precision the policy chose for this device.
        with policy.inference():
            result = _load(model).predict(image, verbose=False, device=policy.device)[0]
    except Exception as exc:  # noqa: BLE001 - any model failure is one failure here
        raise InferenceFailed("Depth estimation failed", model=model, device=policy.device) from exc

    if result.depth is None:
        raise InferenceFailed("Model returned no depth map", model=model)
    return DepthMap(data=result.depth.data.cpu().numpy().astype(np.float32), model=model)


def release() -> None:
    """Drop the loaded models and their device memory.

    ``_load`` is cached so a batch of images pays for the weights once; this
    is how a long-lived worker gives them back.
    """
    from visiofirm.inference.device import DevicePolicy

    _load.cache_clear()
    DevicePolicy.resolve().release()
