"""Depth maps and point clouds for a project's images.

A depth estimate is cached on disk beside the image it describes, because the
model costs a second or two per image and the 3D view asks for the same map
every time it opens. The cache is a 16-bit PNG plus the two numbers that turn
those integers back into metres; see :class:`visiofirm.inference.depth.DepthMap`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from visiofirm.db.repository import DepthRecord, ProjectRepository
from visiofirm.domain import BBox, Box3D
from visiofirm.errors import InferenceFailed, NotFound, ValidationFailed
from visiofirm.inference.depth import (
    DEFAULT_HFOV_DEGREES,
    DEFAULT_MODEL,
    DepthMap,
    Intrinsics,
)

logger = logging.getLogger(__name__)

DEPTH_DIRECTORY = "depth"


@dataclass(frozen=True, slots=True)
class Cloud:
    """A coloured point cloud, ready to pack for the browser."""

    points: np.ndarray  # (N, 3) float32 metres
    colours: np.ndarray  # (N, 3) uint8
    intrinsics: Intrinsics

    def __len__(self) -> int:
        return int(self.points.shape[0])


def depth_path(repo: ProjectRepository, image_id: int) -> Path:
    """Where one image's depth map is cached.

    Keyed by image id, not by filename: a project may hold both ``scene.jpg``
    and ``scene.png``, and a shared stem meant one silently read the other's
    depth, rescaled to the wrong metres. Inside the project folder, so
    deleting a project takes its depth maps with it.
    """
    return repo.root / DEPTH_DIRECTORY / f"{image_id}.png"


def _read_image(path: str) -> np.ndarray:
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(path) as handle:
            return np.asarray(handle.convert("RGB"))
    except (OSError, UnidentifiedImageError) as exc:
        raise NotFound("Image file is missing or unreadable", path=path) from exc


def estimate_for_image(
    repo: ProjectRepository,
    image_path: str,
    *,
    model: str = DEFAULT_MODEL,
    device: str | None = None,
    refresh: bool = False,
) -> tuple[DepthMap, DepthRecord]:
    """Depth for one image, from cache unless ``refresh`` or the model changed."""
    record = repo.require_image(image_path)
    cached = repo.depth_record(record.image_id)
    if cached is not None and not refresh and cached.model == model:
        stored = load_cached(cached)
        if stored is not None:
            return stored, cached

    from visiofirm.inference.depth import estimate

    colours = _read_image(image_path)
    depth = estimate(colours, model=model, device=device)

    raw, low, high = depth.to_png16()
    target = depth_path(repo, record.image_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    _write_png16(target, raw)

    camera = depth.intrinsics
    saved = repo.save_depth(
        record.image_id, path=str(target), model=model,
        min_depth=low, max_depth=high, width=depth.width, height=depth.height,
        fx=camera.fx if camera else None, fy=camera.fy if camera else None,
        cx=camera.cx if camera else None, cy=camera.cy if camera else None,
    )
    logger.info("Depth for %s: %.2f-%.2f m", Path(image_path).name, low, high)
    return depth, saved


def load_cached(record: DepthRecord) -> DepthMap | None:
    """Read a stored map back, or ``None`` if the file has gone."""
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(record.path) as handle:
            raw = np.asarray(handle)
    except (OSError, UnidentifiedImageError):
        logger.warning("Depth map missing from disk, re-estimating: %s", record.path)
        return None
    return DepthMap.from_png16(raw, record.min_depth, record.max_depth, record.model,
                               intrinsics=stored_intrinsics(record))


def stored_intrinsics(record: DepthRecord) -> Intrinsics | None:
    """The camera the backend inferred for this image, if it inferred one."""
    if record.fx is None or record.fy is None or record.cx is None or record.cy is None:
        return None
    return Intrinsics(fx=record.fx, fy=record.fy, cx=record.cx, cy=record.cy)


def intrinsics_for_image(
    repo: ProjectRepository, image_id: int, width: int, height: int,
    *, hfov_degrees: float | None = None,
) -> Intrinsics:
    """The camera to unproject this image with.

    An explicit `hfov_degrees` always wins -- that is the viewer's slider, and
    an annotator who knows the lens should be able to say so. Otherwise a
    stored estimate is used, and only failing that an assumed 60 degrees.
    """
    if hfov_degrees is not None:
        return Intrinsics.assumed(width, height, hfov_degrees)
    record = repo.depth_record(image_id)
    inferred = stored_intrinsics(record) if record else None
    return inferred or Intrinsics.assumed(width, height, DEFAULT_HFOV_DEGREES)


def _write_png16(target: Path, raw: np.ndarray) -> None:
    from PIL import Image

    # Pillow infers "I;16" from a uint16 array and round-trips it losslessly.
    # Passing the mode explicitly is rejected as "invalid mode for data type".
    Image.fromarray(raw).save(target, format="PNG", optimize=True)


def cloud_for_image(
    repo: ProjectRepository,
    image_path: str,
    *,
    model: str | None = None,
    device: str | None = None,
    stride: int = 2,
    hfov_degrees: float | None = None,
    max_depth: float | None = None,
) -> Cloud:
    """The point cloud the 3D view renders, estimating depth if needed.

    ``model=None`` keeps whatever is cached. Defaulting here instead meant
    opening the 3D view threw away a map the annotator had deliberately
    produced with a larger model.
    """
    if model is None:
        cached = repo.depth_record(repo.require_image(image_path).image_id)
        model = cached.model if cached else DEFAULT_MODEL
    depth, _ = estimate_for_image(repo, image_path, model=model, device=device)
    colours = _read_image(image_path)
    if colours.shape[:2] != depth.data.shape:
        raise InferenceFailed(
            "Cached depth map no longer matches the image",
            image=colours.shape[:2], depth=depth.data.shape,
        )

    if hfov_degrees is not None:
        intrinsics = Intrinsics.assumed(depth.width, depth.height, hfov_degrees)
    else:
        intrinsics = depth.intrinsics or Intrinsics.assumed(
            depth.width, depth.height, DEFAULT_HFOV_DEGREES
        )
    points, rgb = depth.unproject(colours, intrinsics, stride=stride, max_depth=max_depth)
    return Cloud(points=points, colours=rgb, intrinsics=intrinsics)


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


def colourise(depth: DepthMap) -> np.ndarray:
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
    rgb = np.stack([
        np.interp(scaled, stops, [anchor[channel] for anchor in TURBO_ANCHORS])
        for channel in (1, 2, 3)
    ], axis=-1).astype(np.uint8)
    rgb[~valid] = NO_ESTIMATE
    return rgb


def preview_png(depth: DepthMap) -> bytes:
    """The colourised map as PNG bytes, for the editor's Depth view."""
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.fromarray(colourise(depth)).save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def lift_rect(
    repo: ProjectRepository,
    image_path: str,
    rect: BBox,
    *,
    model: str | None = None,
    device: str | None = None,
) -> Box3D:
    """Stand a 3D box where the depth map says the 2D box's object is.

    This is what lets a 3D project be annotated on the photograph rather than
    only by clicking around in the point cloud: draw the object's rectangle,
    and the depth behind those pixels decides how far away it is and how big
    it has to be to subtend that rectangle.

    The median of the valid depths inside the rectangle, not the mean: a box
    drawn round a car always catches some road behind it and some sky through
    its windows, and the median ignores both.
    """
    if model is None:
        cached = repo.depth_record(repo.require_image(image_path).image_id)
        model = cached.model if cached else DEFAULT_MODEL
    depth, _ = estimate_for_image(repo, image_path, model=model, device=device)

    left = max(0, int(rect.x))
    top = max(0, int(rect.y))
    right = min(depth.width, int(rect.x + rect.width))
    bottom = min(depth.height, int(rect.y + rect.height))
    if right - left < 2 or bottom - top < 2:
        raise ValidationFailed("Box is too small to measure", width=right - left,
                               height=bottom - top)

    patch = depth.data[top:bottom, left:right]
    usable = patch[np.isfinite(patch) & (patch > 0)]
    if usable.size < 4:
        raise InferenceFailed(
            "The depth map has no estimate inside that box", image=Path(image_path).name,
        )

    intrinsics = depth.intrinsics or Intrinsics.assumed(
        depth.width, depth.height, DEFAULT_HFOV_DEGREES)
    distance = float(np.median(usable))

    # What the rectangle subtends at that distance is the object's size.
    width = (right - left) * distance / intrinsics.fx
    height = (bottom - top) * distance / intrinsics.fy
    # A single view barely constrains the extent along the view direction --
    # only the front surface is visible -- so this is an opening guess the
    # annotator adjusts in the panel, not a measurement.
    #
    # Measured over the middle of the rectangle rather than all of it: the
    # edges of a box drawn round a person catch the street metres behind them,
    # and taking the spread over the whole box made that person 5.8 m deep.
    core = patch[
        int(patch.shape[0] * 0.25):int(patch.shape[0] * 0.75) or None,
        int(patch.shape[1] * 0.25):int(patch.shape[1] * 0.75) or None,
    ]
    middle = core[np.isfinite(core) & (core > 0)]
    spread = (
        float(np.percentile(middle, 80) - np.percentile(middle, 20))
        if middle.size >= 4 else 0.0
    )
    # Clamped twice. Against the object's own width, because a single view
    # cannot tell a lorry from a car boot; and against the distance, because
    # perspective magnifies the near face by cz / (cz - length/2) -- let the
    # box run deep next to the camera and its front face swells to twice the
    # rectangle the annotator drew, which reads as a bug rather than as depth.
    # A third of the distance holds that magnification at about 1.2x.
    ceiling = max(min(width * 3.0, distance * 0.35), width * 0.5)
    length = min(max(spread, width * 0.5), ceiling)

    centre_column = (left + right) / 2
    centre_row = (top + bottom) / 2
    return Box3D(
        cx=(centre_column - intrinsics.cx) * distance / intrinsics.fx,
        cy=(centre_row - intrinsics.cy) * distance / intrinsics.fy,
        cz=distance,
        length=max(length, 0.1), width=max(width, 0.1), height=max(height, 0.1),
        yaw=0.0,
    )


def pack(cloud: Cloud) -> bytes:
    """Serialise a cloud for the browser.

    A binary payload rather than JSON: 250 000 points is 3 MB packed and about
    25 MB as text, and ``Float32Array`` can take the bytes as they arrive.
    Layout is a 32-byte header, then the positions, then the colours.
    """
    import struct

    header = struct.pack(
        "<4sIIffff",
        b"VFPC",                       # magic, so a stale response fails loudly
        1,                             # layout version
        len(cloud),
        cloud.intrinsics.fx, cloud.intrinsics.fy,
        cloud.intrinsics.cx, cloud.intrinsics.cy,
    )
    padding = b"\x00" * (32 - len(header))
    return b"".join((
        header, padding,
        np.ascontiguousarray(cloud.points, dtype="<f4").tobytes(),
        np.ascontiguousarray(cloud.colours, dtype=np.uint8).tobytes(),
    ))
