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
from visiofirm.errors import InferenceFailed, NotFound
from visiofirm.inference.depth import DEFAULT_MODEL, DepthMap, Intrinsics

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

    saved = repo.save_depth(
        record.image_id, path=str(target), model=model,
        min_depth=low, max_depth=high, width=depth.width, height=depth.height,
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
    return DepthMap.from_png16(raw, record.min_depth, record.max_depth, record.model)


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

    from visiofirm.inference.depth import DEFAULT_HFOV_DEGREES

    intrinsics = Intrinsics.assumed(
        depth.width, depth.height, hfov_degrees or DEFAULT_HFOV_DEGREES
    )
    points, rgb = depth.unproject(colours, intrinsics, stride=stride, max_depth=max_depth)
    return Cloud(points=points, colours=rgb, intrinsics=intrinsics)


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
