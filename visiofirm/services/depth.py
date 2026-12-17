"""Depth maps and point clouds for a project's images.

A depth estimate is cached on disk beside the image it describes, because the
model costs a second or two per image and the 3D view asks for the same map
every time it opens. The cache is a 16-bit PNG plus the two numbers that turn
those integers back into metres; see :class:`visiofirm.inference.depth.DepthMap`.
"""

from __future__ import annotations

import logging
import struct
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from visiofirm.config import DevicePreference
from visiofirm.db.repository import DepthRecord, ProjectRepository
from visiofirm.domain import BBox, Box3D
from visiofirm.errors import InferenceFailed, NotFound, ValidationFailed, VisioFirmError
from visiofirm.inference.depth import (
    DEFAULT_HFOV_DEGREES,
    DEFAULT_MODEL,
    DepthMap,
    Intrinsics,
)
from visiofirm.services.jobs import Job, JobBackend, JobHandle
from visiofirm.services.scenes import estimated_up, levelled_on
from visiofirm.storage import local_path

logger = logging.getLogger(__name__)

DEPTH_DIRECTORY = "depth"
# Up in the camera frame, OpenCV's: y points down the picture.
CAMERA_UP = np.array([0.0, -1.0, 0.0])


@dataclass(frozen=True, slots=True)
class Cloud:
    """A coloured point cloud, ready to pack for the browser."""

    points: np.ndarray  # (N, 3) float32 metres
    colours: np.ndarray  # (N, 3) uint8
    intrinsics: Intrinsics
    # Turns the camera frame onto the floor seen in it, for the view only;
    # see :func:`visiofirm.services.scenes.levelled_on`.
    rotation: np.ndarray  # (3, 3)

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
        with Image.open(local_path(path)) as handle:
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
        record.image_id,
        path=str(target),
        model=model,
        min_depth=low,
        max_depth=high,
        width=depth.width,
        height=depth.height,
        fx=camera.fx if camera else None,
        fy=camera.fy if camera else None,
        cx=camera.cx if camera else None,
        cy=camera.cy if camera else None,
    )
    logger.info("Depth for %s: %.2f-%.2f m", Path(image_path).name, low, high)
    return depth, saved


def estimate_project(
    jobs: JobBackend, repo: ProjectRepository, *, model: str, device: DevicePreference, refresh: bool
) -> Job:
    """Estimate every image without a depth map yet (all of them with ``refresh``), in the background."""
    pending = repo.images() if refresh else repo.images_without_depth()

    def work(handle: JobHandle) -> dict[str, int]:
        estimated = failed = 0
        for index, image in enumerate(pending):
            handle.raise_if_cancelled()
            handle.progress(
                100.0 * index / max(1, len(pending)),
                Path(image.path).name,
                done=index,
                total=len(pending),
                items="images",
            )
            try:
                estimate_for_image(repo, image.path, model=model, device=device, refresh=refresh)
                estimated += 1
            except VisioFirmError as exc:
                # One unreadable image should not abandon the other thousand.
                logger.warning("Depth failed for %s: %s", image.path, exc.detail)
                failed += 1
        return {"estimated": estimated, "failed": failed}

    return jobs.submit("depth", f"depth:{repo.folder}", work, project=repo.folder)


def load_cached(record: DepthRecord) -> DepthMap | None:
    """Read a stored map back, or ``None`` if the file has gone."""
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(record.path) as handle:
            raw = np.asarray(handle)
    except (OSError, UnidentifiedImageError):
        logger.warning("Depth map missing from disk, re-estimating: %s", record.path)
        return None
    return DepthMap.from_png16(
        raw, record.min_depth, record.max_depth, record.model, intrinsics=stored_intrinsics(record)
    )


def stored_intrinsics(record: DepthRecord) -> Intrinsics | None:
    """The camera the backend inferred for this image, if it inferred one."""
    if record.fx is None or record.fy is None or record.cx is None or record.cy is None:
        return None
    return Intrinsics(fx=record.fx, fy=record.fy, cx=record.cx, cy=record.cy)


def intrinsics_for_image(
    repo: ProjectRepository,
    image_id: int,
    width: int,
    height: int,
    *,
    hfov_degrees: float | None = None,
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
            image=colours.shape[:2],
            depth=depth.data.shape,
        )

    if hfov_degrees is not None:
        intrinsics = Intrinsics.assumed(depth.width, depth.height, hfov_degrees)
    else:
        intrinsics = depth.intrinsics or Intrinsics.assumed(depth.width, depth.height, DEFAULT_HFOV_DEGREES)
    points, rgb = depth.unproject(colours, intrinsics, stride=stride, max_depth=max_depth)
    return Cloud(points=points, colours=rgb, intrinsics=intrinsics, rotation=cloud_rotation(points))


def cloud_rotation(points: np.ndarray) -> np.ndarray:
    """The turn that stands a photograph's cloud on the floor it shows, or on the camera's own up."""
    up = estimated_up(points.astype(np.float64), prior=CAMERA_UP)
    # Not snapped onto the camera's axes: a camera tipped a few degrees is tipped.
    return np.eye(3) if up is None else levelled_on(up, snap_degrees=0.0)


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
    rgb = np.stack(
        [np.interp(scaled, stops, [anchor[channel] for anchor in TURBO_ANCHORS]) for channel in (1, 2, 3)],
        axis=-1,
    ).astype(np.uint8)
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
        raise ValidationFailed("Box is too small to measure", width=right - left, height=bottom - top)

    patch = depth.data[top:bottom, left:right]
    usable = patch[np.isfinite(patch) & (patch > 0)]
    if usable.size < 4:
        raise InferenceFailed(
            "The depth map has no estimate inside that box",
            image=Path(image_path).name,
        )

    intrinsics = depth.intrinsics or Intrinsics.assumed(depth.width, depth.height, DEFAULT_HFOV_DEGREES)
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
        int(patch.shape[0] * 0.25) : int(patch.shape[0] * 0.75) or None,
        int(patch.shape[1] * 0.25) : int(patch.shape[1] * 0.75) or None,
    ]
    middle = core[np.isfinite(core) & (core > 0)]
    spread = float(np.percentile(middle, 80) - np.percentile(middle, 20)) if middle.size >= 4 else 0.0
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
    box = Box3D(
        cx=(centre_column - intrinsics.cx) * distance / intrinsics.fx,
        cy=(centre_row - intrinsics.cy) * distance / intrinsics.fy,
        cz=distance,
        length=max(length, 0.1),
        width=max(width, 0.1),
        height=max(height, 0.1),
        yaw=0.0,
    )
    return fit_to_silhouette(box, (left, top, right, bottom), intrinsics, (depth.width, depth.height))


# How far round the vertical the footprint search steps, in degrees. One
# degree is finer than anyone reads a yaw off a photograph.
YAW_STEP_DEGREES = 1.0

# The share of points ignored at each end of every extent. The edge of a SAM
# mask always catches a few pixels of whatever is behind the object, and those
# would otherwise set the box's size.
EXTENT_TRIM_PERCENT = 2.0

# Enough points to fit a box well; more only costs time.
FIT_POINT_BUDGET = 20_000


def fit_box(points: np.ndarray) -> Box3D:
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
    than ``0.4`` of the other, it is grown to that, *away from the camera*:
    the visible face stays where the depth map put it and the hidden part
    extends behind it. A crate seen square-on gets some depth instead of being
    a sheet; one seen corner-on already shows both sides and is left alone.

    Length is the longer side of the footprint, as KITTI and nuScenes have it.
    """
    points = np.asarray(points, dtype=np.float64)
    points = points[np.isfinite(points).all(axis=1)]
    if len(points) < 8:
        raise InferenceFailed("Too few depth points on the object to fit a box", points=len(points))
    if len(points) > FIT_POINT_BUDGET:
        chosen = np.random.default_rng(0).choice(len(points), FIT_POINT_BUDGET, replace=False)
        points = points[chosen]

    low, high = EXTENT_TRIM_PERCENT, 100.0 - EXTENT_TRIM_PERCENT
    top, bottom = np.percentile(points[:, 1], (low, high))
    ground = points[:, [0, 2]]

    # How near an edge a point has to be to count fully: a centimetre, or a
    # little more for a big object, so depth noise does not decide the angle.
    spread = np.ptp(ground, axis=0)
    floor = max(0.01, 0.005 * float(np.hypot(*spread)))

    best = None
    for degrees in np.arange(0.0, 90.0, YAW_STEP_DEGREES):
        yaw = np.radians(degrees)
        # The box's width and length directions, on the ground (x, z).
        across = np.array([np.cos(yaw), -np.sin(yaw)])
        along = np.array([np.sin(yaw), np.cos(yaw)])
        u, v = ground @ across, ground @ along
        u_low, u_high = np.percentile(u, (low, high))
        v_low, v_high = np.percentile(v, (low, high))
        gap = np.minimum(
            np.minimum(np.abs(u - u_low), np.abs(u_high - u)),
            np.minimum(np.abs(v - v_low), np.abs(v_high - v)),
        )
        closeness = float(np.sum(1.0 / np.maximum(gap, floor)))
        if best is None or closeness > best[0] * (1 + 1e-9):
            best = (closeness, yaw, across, along, (u_low, u_high), (v_low, v_high))
    _, yaw, across, along, (u_low, u_high), (v_low, v_high) = best

    width, length = u_high - u_low, v_high - v_low
    u_mid, v_mid = (u_low + u_high) / 2, (v_low + v_high) / 2

    # Grow a side the camera could not see round, away from the camera.
    hidden = 0.4
    if width < hidden * length:
        grown = hidden * length
        u_mid += np.sign(u_mid or 1.0) * (grown - width) / 2
        width = grown
    elif length < hidden * width:
        grown = hidden * width
        v_mid += np.sign(v_mid or 1.0) * (grown - length) / 2
        length = grown

    centre = across * u_mid + along * v_mid
    if width > length:
        # Length is the long side: turn the box a quarter so it is.
        width, length = length, width
        yaw += np.pi / 2
    yaw = float((yaw + np.pi) % (2 * np.pi) - np.pi)

    return Box3D(
        cx=float(centre[0]),
        cy=float((top + bottom) / 2),
        cz=float(centre[1]),
        length=max(float(length), 0.05),
        width=max(float(width), 0.05),
        height=max(float(bottom - top), 0.05),
        yaw=yaw,
    )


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
    return float(u.min()), float(v.min()), float(u.max()), float(v.max())


def _largest(fits: Callable[[float], bool], low: float, high: float) -> float | None:
    """The largest ``t`` in ``[low, high]`` with ``fits(t)``, by bisection; None if none."""
    if not fits(low):
        return None
    for _ in range(24):
        middle = (low + high) / 2
        low, high = (middle, high) if fits(middle) else (low, middle)
    return low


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
    left, top, right, bottom = silhouette
    margin_x = SILHOUETTE_MARGIN * (right - left) + SILHOUETTE_PIXELS
    margin_y = SILHOUETTE_MARGIN * (bottom - top) + SILHOUETTE_PIXELS
    allowed = (
        max(0.0, left - margin_x),
        max(0.0, top - margin_y),
        min(float(size[0]), right + margin_x),
        min(float(size[1]), bottom + margin_y),
    )

    def fits(candidate: Box3D) -> bool:
        bounds = projected_bounds(candidate, intrinsics)
        return bounds is not None and (
            bounds[0] >= allowed[0] - 0.5
            and bounds[1] >= allowed[1] - 0.5
            and bounds[2] <= allowed[2] + 0.5
            and bounds[3] <= allowed[3] + 0.5
        )

    def moved(candidate: Box3D, du: float, dv: float) -> Box3D:
        return replace(
            candidate,
            cx=candidate.cx + du * candidate.cz / intrinsics.fx,
            cy=candidate.cy + dv * candidate.cz / intrinsics.fy,
        )

    def centred(candidate: Box3D) -> Box3D:
        """Slid onto the silhouette's centre, then inside the allowed area if it fits there."""
        for _ in range(3):
            bounds = projected_bounds(candidate, intrinsics)
            if bounds is None:
                return candidate
            du = (left + right - bounds[0] - bounds[2]) / 2
            dv = (top + bottom - bounds[1] - bounds[3]) / 2
            if abs(du) < 0.5 and abs(dv) < 0.5:
                break
            candidate = moved(candidate, du, dv)
        bounds = projected_bounds(candidate, intrinsics)
        if bounds is None:
            return candidate

        def push(low: float, high: float, lo_allowed: float, hi_allowed: float) -> float:
            if high - low > hi_allowed - lo_allowed:
                return 0.0
            return max(0.0, lo_allowed - low) - max(0.0, high - hi_allowed)

        return moved(
            candidate,
            push(bounds[0], bounds[2], allowed[0], allowed[2]),
            push(bounds[1], bounds[3], allowed[1], allowed[3]),
        )

    # Which ground side runs along the line of sight: the rotation's columns
    # are the box's width, height and length directions.
    rotation = np.asarray(box.rotation(), dtype=np.float64)
    ray = np.array([box.cx, box.cy, box.cz]) / max(float(np.linalg.norm([box.cx, box.cy, box.cz])), 1e-9)
    length_is_deep = abs(rotation[:, 2] @ ray) >= abs(rotation[:, 0] @ ray)

    def with_depth(candidate: Box3D, depth: float) -> Box3D:
        return replace(candidate, length=depth) if length_is_deep else replace(candidate, width=depth)

    depth, side = (box.length, box.width) if length_is_deep else (box.width, box.length)
    box = with_depth(box, min(depth, max(DEPTH_TO_SIDE * side, DEPTH_TO_HEIGHT * box.height)))
    if fits(box):
        return box
    box = centred(box)
    if fits(box):
        return box

    depth = box.length if length_is_deep else box.width
    floor = min(depth, max(SILHOUETTE_FLOOR, DEPTH_FLOOR * side))
    cut = _largest(lambda d: fits(with_depth(box, d)), floor, depth)
    if cut is not None:
        return with_depth(box, cut)
    box = with_depth(box, floor)

    def scaled(t: float) -> Box3D:
        return centred(
            replace(
                box,
                length=max(box.length * t, SILHOUETTE_FLOOR),
                width=max(box.width * t, SILHOUETTE_FLOOR),
                height=max(box.height * t, SILHOUETTE_FLOOR),
            )
        )

    smallest = min(1.0, SILHOUETTE_FLOOR / max(min(box.length, box.width, box.height), 1e-9))
    return scaled(_largest(lambda t: fits(scaled(t)), smallest, 1.0) or smallest)


def lift_mask(
    repo: ProjectRepository,
    image_path: str,
    polygon: list[tuple[float, float]],
    *,
    model: str | None = None,
    device: str | None = None,
) -> Box3D:
    """Fit a 3D box to the object a one-click segmentation outlined.

    The outline gives what a rectangle cannot: exactly which pixels are the
    object. Their depths, lifted into the camera frame, are a piece of its
    surface, and :func:`fit_box` stands a box round that surface -- turned to
    face the way the object does, rather than square to the camera.

    Two clean-ups before the fit. The mask is shrunk by two pixels, because
    depth models blur across an object's silhouette and its outermost pixels
    sit somewhere between it and the background. And depths far from the
    object's median are dropped, for whatever the mask still let through.
    """
    from PIL import Image, ImageDraw

    if len(polygon) < 3:
        raise ValidationFailed("An outline needs at least three points", points=len(polygon))
    with Image.open(local_path(image_path)) as handle:
        width, height = handle.size
    canvas = Image.new("L", (width, height), 0)
    ImageDraw.Draw(canvas).polygon([(float(x), float(y)) for x, y in polygon], fill=255)
    return lift_object(repo, image_path, np.asarray(canvas) > 0, model=model, device=device)


def lift_object(
    repo: ProjectRepository,
    image_path: str,
    mask: np.ndarray,
    *,
    model: str | None = None,
    device: str | None = None,
) -> Box3D:
    """Fit a 3D box to the object a segmentation mask covers.

    ``mask`` is ``(H, W)`` bool at the image's size; the one-click tool's
    mask comes here directly, and an outline is rasterised into one first.
    """
    from PIL import Image, ImageFilter

    if model is None:
        cached = repo.depth_record(repo.require_image(image_path).image_id)
        model = cached.model if cached else DEFAULT_MODEL
    depth, _ = estimate_for_image(repo, image_path, model=model, device=device)

    canvas = Image.fromarray(np.asarray(mask, dtype=bool).astype(np.uint8) * 255)
    if canvas.size != (depth.width, depth.height):
        canvas = canvas.resize((depth.width, depth.height), Image.NEAREST)
    mask = np.asarray(canvas) > 0
    shrunk = np.asarray(canvas.filter(ImageFilter.MinFilter(5))) > 0
    if shrunk.sum() >= 0.5 * mask.sum():
        mask = shrunk

    z = depth.data
    usable = mask & np.isfinite(z) & (z > 0)
    if usable.sum() < 8:
        raise InferenceFailed("The depth map has no estimate on that object", image=Path(image_path).name)
    values = z[usable]
    median = float(np.median(values))
    spread = 1.4826 * float(np.median(np.abs(values - median)))
    usable &= np.abs(z - median) <= max(4.0 * spread, 0.05 * median)

    intrinsics = depth.intrinsics or Intrinsics.assumed(depth.width, depth.height, DEFAULT_HFOV_DEGREES)
    rows, columns = np.nonzero(usable)
    distances = z[rows, columns].astype(np.float64)
    points = np.stack(
        (
            (columns - intrinsics.cx) * distances / intrinsics.fx,
            (rows - intrinsics.cy) * distances / intrinsics.fy,
            distances,
        ),
        axis=1,
    )
    # The silhouette is the whole mask, not the eroded, filtered pixels the
    # depth came from: it is what the annotator sees the object cover.
    outline_rows, outline_columns = np.nonzero(np.asarray(canvas) > 0)
    silhouette = (
        float(outline_columns.min()),
        float(outline_rows.min()),
        float(outline_columns.max() + 1),
        float(outline_rows.max() + 1),
    )
    return fit_to_silhouette(fit_box(points), silhouette, intrinsics, (depth.width, depth.height))


# magic (so a stale response fails loudly), version, points, fx, fy, cx, cy, rotation (3x3, row-major).
CLOUD_HEADER = struct.Struct("<4sIIffff9f")
CLOUD_MAGIC, CLOUD_VERSION = b"VFPC", 2


def pack(cloud: Cloud) -> bytes:
    """Serialise a cloud for the browser.

    A binary payload rather than JSON: 250 000 points is 3 MB packed and about
    25 MB as text, and ``Float32Array`` can take the bytes as they arrive.
    Layout is a 64-byte header -- the camera, then the turn that levels the
    view, row-major -- then the positions, then the colours.
    """
    header = CLOUD_HEADER.pack(
        CLOUD_MAGIC,
        CLOUD_VERSION,
        len(cloud),
        cloud.intrinsics.fx,
        cloud.intrinsics.fy,
        cloud.intrinsics.cx,
        cloud.intrinsics.cy,
        *cloud.rotation.ravel(),
    )
    return b"".join(
        (
            header,
            np.ascontiguousarray(cloud.points, dtype="<f4").tobytes(),
            np.ascontiguousarray(cloud.colours, dtype=np.uint8).tobytes(),
        )
    )
