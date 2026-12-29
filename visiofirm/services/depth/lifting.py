"""From an object's rectangle, outline or mask on the photograph to its 3D box in metres."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from visiofirm.core.arrays import Doubles, Floats, Truths
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import BBox, Box3D
from visiofirm.errors import NothingThere, ValidationFailed
from visiofirm.inference.depth import DepthMap
from visiofirm.services.depth.fitting import fit_box, fit_to_silhouette
from visiofirm.services.depth.maps import map_of, size_of_image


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
    depth = map_of(repo, image_path, model=model, device=device)

    left = max(0, int(rect.x))
    top = max(0, int(rect.y))
    right = min(depth.width, int(rect.x + rect.width))
    bottom = min(depth.height, int(rect.y + rect.height))
    if right - left < 2 or bottom - top < 2:
        raise ValidationFailed("Box is too small to measure", width=right - left, height=bottom - top)

    patch = depth.data[top:bottom, left:right]
    usable = patch[np.isfinite(patch) & (patch > 0)]
    if usable.size < 4:
        raise NothingThere(
            "The depth map has no estimate inside that box: draw it on another part, or by hand",
            image=Path(image_path).name,
        )

    intrinsics = depth.camera()
    distance = float(np.median(usable))

    # What the rectangle subtends at that distance is the object's size.
    width = (right - left) * distance / intrinsics.fx
    height = (bottom - top) * distance / intrinsics.fy
    length = _guessed_length(patch, width, distance)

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


def _guessed_length(patch: Floats, width: float, distance: float) -> float:
    """How deep an object of that ``width`` is, from the depths in its rectangle.

    A single view barely constrains the extent along the view direction --
    only the front surface is visible -- so this is an opening guess the
    annotator adjusts in the panel, not a measurement.
    """
    # Measured over the middle of the rectangle rather than all of it: the
    # edges of a box drawn round a person catch the street metres behind them,
    # and taking the spread over the whole box made that person 5.8 m deep.
    core = patch[
        int(patch.shape[0] * 0.25) : int(patch.shape[0] * 0.75) or None,
        int(patch.shape[1] * 0.25) : int(patch.shape[1] * 0.75) or None,
    ]
    middle = core[np.isfinite(core) & (core > 0)]
    spread = (
        float(np.subtract(np.percentile(middle, 80), np.percentile(middle, 20))) if middle.size >= 4 else 0.0
    )
    # Clamped twice. Against the object's own width, because a single view
    # cannot tell a lorry from a car boot; and against the distance, because
    # perspective magnifies the near face by cz / (cz - length/2) -- let the
    # box run deep next to the camera and its front face swells to twice the
    # rectangle the annotator drew, which reads as a bug rather than as depth.
    # A third of the distance holds that magnification at about 1.2x.
    ceiling = max(min(width * 3.0, distance * 0.35), width * 0.5)
    return min(max(spread, width * 0.5), ceiling)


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
    if len(polygon) < 3:
        raise ValidationFailed("An outline needs at least three points", points=len(polygon))
    canvas = Image.new("L", size_of_image(image_path), 0)
    ImageDraw.Draw(canvas).polygon([(float(x), float(y)) for x, y in polygon], fill=255)
    return lift_object(repo, image_path, np.asarray(canvas) > 0, model=model, device=device)


def lift_object(
    repo: ProjectRepository,
    image_path: str,
    mask: Truths,
    *,
    model: str | None = None,
    device: str | None = None,
) -> Box3D:
    """Fit a 3D box to the object a segmentation mask covers.

    ``mask`` is ``(H, W)`` bool at the image's size; the one-click tool's
    mask comes here directly, and an outline is rasterised into one first.
    """
    depth = map_of(repo, image_path, model=model, device=device)

    canvas = Image.fromarray(mask.astype(np.uint8) * 255)
    if canvas.size != (depth.width, depth.height):
        canvas = canvas.resize((depth.width, depth.height), Image.Resampling.NEAREST)
    surface = _surface(depth, canvas)
    if len(surface) < 8:
        raise NothingThere(
            "The depth map has no estimate on that object: draw its box by hand", image=Path(image_path).name
        )

    # The silhouette is the whole mask, not the eroded, filtered pixels the
    # depth came from: it is what the annotator sees the object cover.
    rows, columns = np.nonzero(np.asarray(canvas) > 0)
    silhouette = (
        float(np.min(columns)),
        float(np.min(rows)),
        float(np.max(columns) + 1),
        float(np.max(rows) + 1),
    )
    return fit_to_silhouette(fit_box(surface), silhouette, depth.camera(), (depth.width, depth.height))


def _surface(depth: DepthMap, canvas: Image.Image) -> Doubles:
    """The object's visible points in the camera frame, ``(N, 3)`` metres, without what the mask let through."""
    mask = np.asarray(canvas) > 0
    shrunk = np.asarray(canvas.filter(ImageFilter.MinFilter(5))) > 0
    if shrunk.sum() >= 0.5 * mask.sum():
        mask = shrunk
    usable = mask & depth.valid
    values = depth.data[usable]
    if not values.size:
        return np.zeros((0, 3))
    median = float(np.median(values))
    spread = 1.4826 * float(np.median(np.abs(values - median)))
    usable &= np.abs(depth.data - median) <= max(4.0 * spread, 0.05 * median)

    camera = depth.camera()
    rows, columns = np.nonzero(usable)
    distances = depth.data[rows, columns].astype(np.float64)
    return np.stack(
        (
            (columns - camera.cx) * distances / camera.fx,
            (rows - camera.cy) * distances / camera.fy,
            distances,
        ),
        axis=1,
    )
