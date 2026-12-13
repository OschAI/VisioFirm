"""Monocular depth estimation.

Everything downstream -- the 3D box editor, the point cloud, the KITTI and
nuScenes exports -- works in metres, so a backend here has to return metres
rather than disparity or a normalised 0-1 map.

Two backends qualify, and they are not equivalent:

* **MoGe-2** (default) returns metric depth, a validity mask, and the camera
  intrinsics it inferred for the shot.  Those intrinsics matter: unprojection
  is linear in 1/f, so a wrong focal length shears the cloud and tilts every
  box drawn in it.
* **YOLO26's depth heads** (only with the optional ``ultralytics`` extra) are small and quick but return depth alone, and
  measured on `tools/tutorial/samples` they saturate near 51 m -- a road
  running to the horizon comes back as a wall.  They are kept for CPU-bound
  installs and for projects whose cached maps were made with them.

Imports torch, so it is loaded only when depth is asked for; see
:mod:`visiofirm.inference.registry` for why that matters.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

import numpy as np

from visiofirm.errors import InferenceFailed, ValidationFailed

if TYPE_CHECKING:  # DevicePolicy imports torch; this module must not, at import
    from visiofirm.inference.device import DevicePolicy

logger = logging.getLogger(__name__)

Backend = Literal["moge", "yolo"]


@dataclass(frozen=True, slots=True)
class DepthModel:
    """One entry in the depth catalogue."""

    name: str
    label: str
    backend: Backend
    parameters_m: float
    predicts_intrinsics: bool
    note: str


# MoGe first: it is what makes a 3D box land where the object is. Within each
# backend, smallest first, so a laptop has an obvious step down.
DEPTH_MODELS: tuple[DepthModel, ...] = (
    DepthModel(
        "moge-2-vits",
        "MoGe-2 small",
        "moge",
        35.0,
        True,
        "Quickest of the three; a few seconds per image on a CPU.",
    ),
    DepthModel(
        "moge-2-vitb",
        "MoGe-2 base",
        "moge",
        105.0,
        True,
        "A middle step when the large model is too slow to iterate with.",
    ),
    DepthModel(
        "moge-2-vitl",
        "MoGe-2 large",
        "moge",
        326.0,
        True,
        "Best geometry, and the default. Roughly 1.3 GB on first use.",
    ),
    DepthModel(
        "yolo26n-depth.pt",
        "YOLO26 nano (depth)",
        "yolo",
        3.0,
        False,
        "Tiny and fast, but saturates near 50 m; indoor scenes only.",
    ),
    DepthModel(
        "yolo26s-depth.pt", "YOLO26 small (depth)", "yolo", 11.0, False, "As above, with the same ceiling."
    ),
    DepthModel(
        "yolo26m-depth.pt", "YOLO26 medium (depth)", "yolo", 26.0, False, "As above, with the same ceiling."
    ),
    DepthModel(
        "yolo26l-depth.pt", "YOLO26 large (depth)", "yolo", 44.0, False, "As above, with the same ceiling."
    ),
    DepthModel(
        "yolo26x-depth.pt", "YOLO26 extra (depth)", "yolo", 68.0, False, "As above, with the same ceiling."
    ),
)

_BY_NAME = {spec.name: spec for spec in DEPTH_MODELS}

DEFAULT_MODEL = "moge-2-vitl"

# A plausible horizontal field of view for an ordinary photograph, used only
# when the backend does not infer one. Unprojection is linear in 1/f, so
# getting this wrong shears the cloud along x and y and leaves z untouched --
# which is why it is adjustable from the viewer rather than baked in.
DEFAULT_HFOV_DEGREES = 60.0


def available_models() -> list[DepthModel]:
    """The catalogue minus the YOLO depth heads when the Ultralytics extra is absent."""
    from visiofirm.inference.registry import ultralytics_installed

    return [spec for spec in DEPTH_MODELS if spec.backend != "yolo" or ultralytics_installed()]


def model_named(name: str) -> DepthModel:
    """The catalogue entry for ``name``, or a listing of what is on offer."""
    spec = _BY_NAME.get(name)
    if spec is None:
        raise ValidationFailed(
            "Unknown depth model", model=name, supported=[entry.name for entry in DEPTH_MODELS]
        )
    return spec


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
        derived from the horizontal field of view. Only reached when the
        backend infers nothing better.
        """
        if not 10.0 <= hfov_degrees <= 170.0:
            raise ValidationFailed("Field of view is out of range", hfov=hfov_degrees)
        focal = (width / 2.0) / math.tan(math.radians(hfov_degrees) / 2.0)
        return cls(fx=focal, fy=focal, cx=(width - 1) / 2.0, cy=(height - 1) / 2.0)

    @property
    def hfov_degrees(self) -> float:
        """The horizontal field of view these intrinsics imply, for display.

        Half the sensor width is ``cx + 0.5``, not ``cx``: pixel centres sit on
        integers, so the image edge is half a pixel beyond the last one.
        """
        return 2.0 * math.degrees(math.atan((self.cx + 0.5) / self.fx)) if self.fx > 0 else 0.0


@dataclass(frozen=True, slots=True)
class DepthMap:
    """Per-pixel depth in metres, aligned with the image it came from."""

    data: np.ndarray  # (H, W) float32; non-finite where invalid
    model: str
    intrinsics: Intrinsics | None = None  # what the backend inferred, if any

    @property
    def height(self) -> int:
        return int(self.data.shape[0])

    @property
    def width(self) -> int:
        return int(self.data.shape[1])

    @property
    def valid(self) -> np.ndarray:
        """Which pixels carry a usable estimate."""
        return np.isfinite(self.data) & (self.data > 0)

    @property
    def range(self) -> tuple[float, float]:
        finite = self.data[self.valid]
        if finite.size == 0:
            return (0.0, 1.0)
        return (float(finite.min()), float(finite.max()))

    def to_png16(self) -> tuple[np.ndarray, float, float]:
        """Quantise to 16-bit for storage, with the scale needed to undo it.

        A float32 map is four bytes a pixel; a PNG of the same map is around a
        twentieth of that, and 65 535 steps across a scene's depth range is
        finer than the estimate itself.

        Zero is reserved to mean "no estimate here", so the sky MoGe masks out
        survives the cache instead of being flattened onto the far plane.
        Valid depths therefore occupy 1..65535.
        """
        low, high = self.range
        span = max(high - low, 1e-6)
        scaled = np.clip((self.data - low) / span, 0.0, 1.0)
        raw = (scaled * 65534.0 + 1.0).astype(np.uint16)
        return np.where(self.valid, raw, np.uint16(0)), low, high

    @classmethod
    def from_png16(
        cls, raw: np.ndarray, low: float, high: float, model: str, intrinsics: Intrinsics | None = None
    ) -> DepthMap:
        span = max(high - low, 1e-6)
        data = (raw.astype(np.float32) - 1.0) / 65534.0 * span + low
        return cls(
            data=np.where(raw > 0, data, np.inf).astype(np.float32), model=model, intrinsics=intrinsics
        )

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
        ``(N, 3)`` uint8 RGB, in OpenCV axes: x right, y down, z forward.
        ``stride`` is how the caller hits a point budget: a 1080p image at
        stride 2 is around 260 000 points.
        """
        if colours.shape[:2] != self.data.shape:
            raise InferenceFailed(
                "Depth map and image differ in size",
                depth=self.data.shape,
                image=colours.shape[:2],
            )
        stride = max(1, int(stride))
        z = self.data[::stride, ::stride].astype(np.float32)
        rows, columns = np.mgrid[0 : self.height : stride, 0 : self.width : stride]

        # Invalid pixels are infinite, and the principal point makes one column
        # and one row exactly zero -- inf * 0 is a NaN and a RuntimeWarning.
        # They are dropped either way, so neutralise them before the multiply.
        usable = np.isfinite(z) & (z > 0)
        z = np.where(usable, z, 0.0)
        x = (columns - intrinsics.cx) * z / intrinsics.fx
        y = (rows - intrinsics.cy) * z / intrinsics.fy
        points = np.stack((x, y, z), axis=-1).reshape(-1, 3)
        rgb = colours[::stride, ::stride].reshape(-1, 3)

        keep = usable.reshape(-1)
        if max_depth is not None:
            keep &= points[:, 2] <= max_depth
        return points[keep].astype(np.float32), rgb[keep].astype(np.uint8)


def estimate(image: np.ndarray, *, model: str = DEFAULT_MODEL, device: str | None = None) -> DepthMap:
    """Depth in metres for one RGB image, at the image's own resolution.

    Everything from here down is wrapped: a missing optional dependency, a
    checkpoint that will not download, a CUDA driver that will not initialise.
    Without this such failures reached the browser as "an unexpected error
    occurred, quote this incident id", which tells the person at the keyboard
    nothing about what to install or configure.
    """
    spec = model_named(model)
    try:
        from visiofirm.inference.device import DevicePolicy

        policy = DevicePolicy.resolve(device or "auto")
    except ImportError as exc:  # torch missing: the platform-only install
        raise InferenceFailed(
            "Depth estimation needs the inference extra: pip install 'visiofirm[inference]'",
            model=model,
            missing=str(exc),
        ) from exc
    except Exception as exc:  # noqa: BLE001 - a device that will not initialise
        raise InferenceFailed(
            "Could not select a device for depth estimation", model=model, device=device
        ) from exc

    if spec.backend == "moge":
        return _estimate_moge(image, spec, policy)
    return _estimate_yolo(image, spec, policy)


def _estimate_moge(image: np.ndarray, spec: DepthModel, policy: DevicePolicy) -> DepthMap:
    try:
        from visiofirm.inference import moge
    except ImportError as exc:
        raise InferenceFailed(
            "The MoGe depth backend could not be loaded",
            model=spec.name,
            missing=str(exc),
        ) from exc

    prediction = moge.estimate(image, name=spec.name, device=policy.device)
    data = np.where(prediction.mask, prediction.depth, np.inf).astype(np.float32)
    return DepthMap(
        data=data,
        model=spec.name,
        intrinsics=Intrinsics(fx=prediction.fx, fy=prediction.fy, cx=prediction.cx, cy=prediction.cy),
    )


@lru_cache(maxsize=2)
def _load_yolo(model_name: str):
    from ultralytics import YOLO

    from visiofirm.utils.downloader import get_or_download_model

    return YOLO(get_or_download_model(model_name))


def _estimate_yolo(image: np.ndarray, spec: DepthModel, policy: DevicePolicy) -> DepthMap:
    from visiofirm.inference.registry import ULTRALYTICS_HINT, ultralytics_installed

    if not ultralytics_installed():
        raise InferenceFailed(
            "YOLO depth models need the Ultralytics extra", model=spec.name, hint=ULTRALYTICS_HINT
        )
    try:
        # The same guard every other backend uses: no autograd graph, and the
        # precision the policy chose for this device.
        with policy.inference():
            result = _load_yolo(spec.name).predict(image, verbose=False, device=policy.device)[0]
    except Exception as exc:  # noqa: BLE001 - any model failure is one failure here
        raise InferenceFailed("Depth estimation failed", model=spec.name, device=policy.device) from exc

    if result.depth is None:
        raise InferenceFailed("Model returned no depth map", model=spec.name)
    return DepthMap(data=result.depth.data.cpu().numpy().astype(np.float32), model=spec.name)


def release() -> None:
    """Drop the loaded models and their device memory.

    Both backends cache their weights so a batch of images pays for them once;
    this is how a long-lived worker gives them back.
    """
    from visiofirm.inference import moge
    from visiofirm.inference.device import DevicePolicy

    _load_yolo.cache_clear()
    moge.release()
    DevicePolicy.resolve().release()
