"""Wire contracts for one-click segmentation."""

from __future__ import annotations

from pydantic import Field

from visiofirm.schemas.annotations import Box3DIn, MaskIn
from visiofirm.schemas.base import Schema


class SegmentClient(Schema):
    """Which open editor is asking; the click model stays loaded while any is."""

    client: str | None = Field(
        default=None,
        min_length=8,
        max_length=64,
        description="A random id the editor makes once per tab. Omit from a script or an agent: "
        "the model then stays loaded for a short while after each call.",
    )


class SegmentRequest(SegmentClient):
    """One click (or several, or a box) on an image, to segment the object there."""

    points: list[tuple[float, float]] = Field(
        default_factory=list, max_length=64, description="Clicks in image pixels."
    )
    labels: list[int] = Field(
        default_factory=list,
        max_length=64,
        description="One per point: 1 keeps what is under it, 0 excludes it.",
    )
    box: tuple[float, float, float, float] | None = Field(
        default=None, description="An optional box prompt, x1 y1 x2 y2 in image pixels."
    )
    whole_object: bool = Field(
        default=False,
        description="Prefer the whole object over SAM's best-scored part -- a person "
        "rather than their jacket. 3D projects always do.",
    )
    box3d: bool = Field(
        default=False, description="Also fit a 3D box to the mask, from the image's depth map."
    )
    model: str | None = Field(default=None, description="Depth model for box3d; the cached one by default.")
    mask: bool = Field(default=False, description="Also return the mask itself, as COCO's RLE.")


class SegmentOut(Schema):
    polygon: list[tuple[float, float]]
    x: float
    y: float
    width: float
    height: float
    score: float
    backend: str = Field(description="The segmentation model that answered.")
    box3d: Box3DIn | None = None
    mask: MaskIn | None = None
