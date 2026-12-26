"""Wire contracts for 3D: scenes, depth maps and fitting a box to an image."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from visiofirm.config import DevicePreference
from visiofirm.domain import SceneUp, UpAxis
from visiofirm.schemas.base import JobStatus, Schema


class DepthRequest(Schema):
    """Ask for one image's depth map."""

    model: str = Field(default="moge-2-vitl", description="A name from GET /depth/models.")
    device: DevicePreference = "auto"
    refresh: bool = Field(default=False, description="Re-estimate even if one is cached.")


class LiftRequest(Schema):
    """A 2D rectangle to stand a 3D box in, or an object's outline to fit one to."""

    x: float = Field(ge=0, description="Left edge, in image pixels.")
    y: float = Field(ge=0, description="Top edge, in image pixels.")
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    polygon: list[tuple[float, float]] | None = Field(
        default=None,
        min_length=3,
        description="The object's outline in image pixels, as a one-click "
        "segmentation gives it. When present the box is fitted to "
        "the depth inside it, turned to face the way the object "
        "does; the rectangle is then only its bounds.",
    )
    model: str | None = Field(default=None, description="Depth model; the cached one by default.")
    device: DevicePreference = "auto"


class SceneOut(Schema):
    """One 3D scene: whether it can be shown yet, and what it holds."""

    scene: str = Field(description="The scene's filename.")
    ready: bool = Field(description="Converted, so data_url serves it.")
    error: str | None = Field(default=None, description="Why it could not be converted.")
    job: JobStatus | None = Field(default=None, description="The conversion under way, if any.")
    points: int = 0
    preview_points: int = Field(default=0, description="Points in the level the viewer draws first.")
    faces: int = Field(default=0, description="Triangles, for a mesh; 0 for a point cloud.")
    colour: bool = False
    intensity: bool = False
    bounds_min: list[float] | None = Field(default=None, description="[x, y, z] in the file's frame.")
    bounds_max: list[float] | None = None
    up_axis: str | None = Field(
        default=None,
        description="The file axis the view takes as up, or 'levelled' when read off a tilted scan.",
    )
    origin: list[float] | None = Field(
        default=None, description="What the streamed points are offsets from, in the file's frame."
    )
    rotation: list[float] | None = Field(
        default=None,
        description="3x3, row-major, levelling the view: levelled = rotation @ (file - origin), "
        "with up along the levelled frame's -y. Points and boxes stay in the file's frame.",
    )
    data_url: str | None = None
    bytes: int = Field(default=0, description="Size of what data_url serves.")


class SceneConvert(Schema):
    """Convert a scene again, taking another axis as up."""

    up_axis: UpAxis = "auto"


class SceneUpIn(Schema):
    """Level a converted scene's view on another up."""

    up: SceneUp = Field(
        description="A file axis, 'auto' to read it off the scan again, or 'flip' to turn the view over."
    )


class ScenePoint(Schema):
    """A point in a scene, in its file's frame, as the viewer's click gives it."""

    point: tuple[float, float, float]


class DepthModelOut(Schema):
    """One depth backend on offer."""

    name: str
    label: str
    backend: Literal["moge", "yolo"]
    parameters_m: float = Field(description="Parameter count, in millions.")
    predicts_intrinsics: bool = Field(
        description="Whether it infers the camera, making the field of view setting unnecessary."
    )
    note: str
    default: bool


class CameraOut(Schema):
    """The pinhole model a point cloud was unprojected with."""

    fx: float
    fy: float
    cx: float
    cy: float
    hfov_degrees: float
    inferred: bool = Field(
        default=False,
        description="True when the depth backend estimated this camera rather than it being assumed.",
    )
    has_depth: bool = Field(default=False, description="Whether the image has a depth map that can be shown.")


class DepthOut(Schema):
    """Where an image's depth map is and what it spans."""

    image: str
    model: str
    min_depth: float = Field(description="Nearest estimated depth, in metres.")
    max_depth: float
    width: int
    height: int
    url: str = Field(description="The 16-bit PNG, scaled between min and max depth.")
    preview_url: str = Field(
        default="",
        description="The same map colour-mapped for display; what the Depth view shows.",
    )
    camera: CameraOut | None = Field(
        default=None, description="The camera the backend inferred, if it inferred one."
    )
