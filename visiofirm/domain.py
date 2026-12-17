"""Internal value objects.

Plain frozen dataclasses, deliberately not pydantic: these never cross the
process boundary, so they want cheap construction and structural equality
rather than coercion.  Pydantic models live in ``visiofirm.schemas`` and
describe what clients send and receive.

:class:`Annotation` in particular replaces four near-identical row-to-dict
blocks in the old ``models/project.py``; :meth:`Annotation.to_payload` is the
single definition of the JSON shape the annotation UI consumes.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal, Self

from visiofirm.errors import ValidationFailed

if TYPE_CHECKING:  # pragma: no cover
    from visiofirm.annotypes import AnnotationType


class AnnotationKind(StrEnum):
    """Geometry carried by a single annotation."""

    RECT = "rect"
    OBBOX = "obbox"
    POLYGON = "polygon"
    CLASSIFICATION = "classification"
    BOX3D = "box3d"
    # The pixels of one class on one image, run-length encoded.
    MASK = "mask"
    # A pose skeleton: [[x, y, v], ...] in template order, in the geometry column.
    KEYPOINTS = "keypoints"
    # An open line through [[x, y], ...] points, in the geometry column.
    POLYLINE = "polyline"
    # One point {x, y}, in the geometry column.
    POINT = "point"
    # Any other registry type's own geometry, as JSON; its task names the type.
    GEOMETRY = "geometry"


# What a project's items are: photographs, a video's frames, or 3D scenes.
Media = Literal["image", "video", "scene"]


class SetupType(StrEnum):
    """What a project asks its annotators to produce."""

    BOUNDING_BOX = "Bounding Box"
    ORIENTED_BOUNDING_BOX = "Oriented Bounding Box"
    SEGMENTATION = "Segmentation"
    CLASSIFICATION = "Classification"
    VIDEO_DETECTION = "Video Detection"
    VIDEO_SEGMENTATION = "Video Segmentation"
    VIDEO_KEYPOINTS = "Video Keypoints"
    BOUNDING_BOX_3D = "3D Bounding Box"
    # Point clouds and meshes imported as they are: no photograph, one 3D view.
    SCENE_3D = "3D Scene"
    # A class for every pixel: one mask per class per image, never overlapping.
    SEMANTIC_SEGMENTATION = "Semantic Segmentation"
    # Images with several tasks, each of its own annotation type.
    MULTI_TASK = "Multi-task"
    # Text regions transcribed in reading order, with optional entity classes.
    OCR = "Text Recognition (OCR)"

    @property
    def media(self) -> Media:
        """What the items are. The geometry is no longer the preset's: it is each task's type."""
        if self.is_video:
            return "video"
        return "scene" if self.is_scene else "image"

    @property
    def preset_type(self) -> str | None:
        """The annotation type of the one task this preset starts with; none for Multi-task."""
        return _PRESET_TYPE.get(self)

    @property
    def is_video(self) -> bool:
        return self in (SetupType.VIDEO_DETECTION, SetupType.VIDEO_SEGMENTATION, SetupType.VIDEO_KEYPOINTS)

    @property
    def is_scene(self) -> bool:
        """Annotates imported point clouds and meshes rather than images."""
        return self is SetupType.SCENE_3D

    @property
    def is_ocr(self) -> bool:
        """Text regions transcribed in reading order."""
        return self is SetupType.OCR


# Which axis of a 3D scene's file points up, for levelling its view. "auto"
# reads it off the scan; see ``visiofirm.services.scenes``.
UpAxis = Literal["auto", "+z", "+y", "-y"]
# A converted scene's view can also be flipped, when its up was guessed upside down.
SceneUp = Literal[UpAxis, "flip"]

# Who may create an account on /auth/register: anyone, only someone holding an
# invitation, or nobody (accounts then come from the CLI or SSO).
SignupMode = Literal["open", "invite", "closed"]
# What an administrator can do to an account.
UserActionName = Literal[
    "disable", "enable", "reset_two_factor", "make_admin", "remove_admin", "sign_out_everywhere"
]
# Where an unexpected error happened, and what an administrator decided about it.
IncidentSource = Literal["server", "browser", "job", "agent"]
IncidentStatus = Literal["open", "resolved", "ignored"]

# The team workflow (``visiofirm.services.workflow``): where an image stands,
# which queue a task is in, and where a skipped or rejected image goes next.
Stage = Literal["new", "in_progress", "submitted", "in_review", "rework", "done"]
QueueKind = Literal["annotate", "review"]
SkipRouting = Literal["requeue", "others", "ignore"]
RejectRouting = Literal["same", "others", "none"]

# Each preset is a project with one task of this annotation type (``visiofirm.annotypes``).
_PRESET_TYPE: dict[SetupType, str] = {
    SetupType.BOUNDING_BOX: "box",
    SetupType.ORIENTED_BOUNDING_BOX: "obb",
    SetupType.SEGMENTATION: "polygon",
    SetupType.CLASSIFICATION: "classification",
    SetupType.VIDEO_DETECTION: "box",
    SetupType.VIDEO_SEGMENTATION: "polygon",
    SetupType.VIDEO_KEYPOINTS: "keypoints",
    SetupType.BOUNDING_BOX_3D: "box3d",
    SetupType.SCENE_3D: "box3d",
    SetupType.SEMANTIC_SEGMENTATION: "mask",
    SetupType.OCR: "text_region",
}


@dataclass(frozen=True, slots=True)
class BBox:
    """Axis-aligned box in absolute pixels, ``xywh`` with a positive extent."""

    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        if not (self.width > 0 and self.height > 0):
            raise ValidationFailed(
                "Bounding box must have a positive extent",
                width=self.width,
                height=self.height,
            )

    @classmethod
    def from_xyxy(cls, x1: float, y1: float, x2: float, y2: float) -> Self:
        return cls(float(x1), float(y1), float(x2 - x1), float(y2 - y1))

    @classmethod
    def from_sequence(cls, values: Sequence[float]) -> Self:
        if len(values) != 4:
            raise ValidationFailed("Bounding box needs exactly 4 values", given=len(values))
        return cls(*(float(v) for v in values))

    @property
    def xyxy(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.x + self.width, self.y + self.height)

    @property
    def xywh(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.width, self.height)

    @property
    def area(self) -> float:
        return self.width * self.height

    def padded(self, pixels: float, *, bounds: tuple[int, int] | None = None) -> BBox:
        """Grow on every side, optionally clipped to an ``(width, height)`` image."""
        x1, y1, x2, y2 = (
            self.x - pixels,
            self.y - pixels,
            self.x + self.width + pixels,
            self.y + self.height + pixels,
        )
        if bounds is not None:
            max_x, max_y = bounds
            x1, y1 = max(0.0, x1), max(0.0, y1)
            x2, y2 = min(float(max_x), x2), min(float(max_y), y2)
        return BBox.from_xyxy(x1, y1, max(x1 + 1.0, x2), max(y1 + 1.0, y2))

    def clamped(self, width: int, height: int) -> BBox:
        """Move and shrink until the box sits inside a ``width`` x ``height`` frame.

        A tracker drifts boxes off the edge of the frame over time, and every
        write-back path had its own four-line copy of this.
        """
        x = max(0.0, min(self.x, float(width) - 1.0))
        y = max(0.0, min(self.y, float(height) - 1.0))
        return BBox(
            x, y, max(1.0, min(self.width, float(width) - x)), max(1.0, min(self.height, float(height) - y))
        )

    def iou(self, other: BBox) -> float:
        ax1, ay1, ax2, ay2 = self.xyxy
        bx1, by1, bx2, by2 = other.xyxy
        overlap = max(0.0, min(ax2, bx2) - max(ax1, bx1)) * max(0.0, min(ay2, by2) - max(ay1, by1))
        union = self.area + other.area - overlap
        return overlap / union if union > 0 else 0.0


@dataclass(frozen=True, slots=True)
class Polygon:
    """Closed polygon as a flat ``(x0, y0, x1, y1, ...)`` tuple of pixels."""

    points: tuple[float, ...]

    def __post_init__(self) -> None:
        if len(self.points) < 6 or len(self.points) % 2:
            raise ValidationFailed(
                "Polygon needs an even number of coordinates forming at least 3 points",
                given=len(self.points),
            )

    @classmethod
    def from_flat(cls, values: Sequence[float]) -> Self:
        return cls(tuple(float(v) for v in values))

    @classmethod
    def from_pairs(cls, pairs: Sequence[Sequence[float]]) -> Self:
        return cls(tuple(float(c) for pair in pairs for c in pair[:2]))

    def as_pairs(self) -> list[dict[str, float]]:
        it = iter(self.points)
        return [{"x": x, "y": y} for x, y in zip(it, it)]

    @property
    def area(self) -> float:
        """Enclosed area (shoelace), which is what COCO's size thresholds measure for a mask."""
        xs, ys = self.points[0::2], self.points[1::2]
        return abs(sum(xs[i - 1] * ys[i] - xs[i] * ys[i - 1] for i in range(len(xs)))) / 2

    @property
    def bbox(self) -> BBox:
        xs, ys = self.points[0::2], self.points[1::2]
        return BBox.from_xyxy(min(xs), min(ys), max(xs), max(ys))


@dataclass(frozen=True, slots=True)
class Mask:
    """The pixels of one class on one image, as COCO's uncompressed RLE.

    ``counts`` alternate unlabelled and labelled runs, starting with an
    unlabelled one (zero long when the first pixel is labelled), over the
    pixels in column-major order -- COCO's order, so a mask is written to a
    COCO file as it is. A per-image label map is these masks, one per class.
    """

    height: int
    width: int
    counts: tuple[int, ...]

    def __post_init__(self) -> None:
        if self.height <= 0 or self.width <= 0:
            raise ValidationFailed("A mask needs a positive size", height=self.height, width=self.width)
        if any(run < 0 for run in self.counts) or sum(self.counts) != self.height * self.width:
            raise ValidationFailed(
                "Mask runs must be non-negative and cover the image exactly",
                covered=sum(self.counts),
                pixels=self.height * self.width,
            )

    @property
    def area(self) -> int:
        """Labelled pixels."""
        return sum(self.counts[1::2])

    def as_values(self) -> dict[str, list[int]]:
        """COCO's shape: ``{"size": [height, width], "counts": [...]}``."""
        return {"size": [self.height, self.width], "counts": list(self.counts)}

    @classmethod
    def from_values(cls, values: Mapping[str, Sequence[int]]) -> Mask:
        height, width = values["size"]
        return cls(int(height), int(width), tuple(int(run) for run in values["counts"]))


@dataclass(frozen=True, slots=True)
class Box3D:
    """An oriented 3D box, in metres, in the camera frame.

    The frame is OpenCV's -- +x right, +y down, +z forward -- which is also
    KITTI's camera frame, so an export is a relabelling rather than a rotation.
    A box drawn in a 3D scene is in that scene's file's own frame instead,
    whatever way up it is: the scene keeps its coordinates, and only its view
    is levelled. Only a box lifted from a photograph has to be in front of the
    camera, and that is checked where such boxes arrive.
    The centre is the true centre of the box, unlike KITTI's on-disk form,
    where ``y`` is the bottom face.

    Orientation is yaw, pitch and roll, applied in that order to the box's
    own axes: yaw about the camera's down axis, then pitch about the box's
    width axis, then roll about its length axis -- ``R = Ry(yaw) Rx(pitch)
    Rz(roll)``. With pitch and roll at zero that is the plain yaw it used to
    be, and a box stored before they existed reads back with both at zero.
    nuScenes' quaternion carries all three; KITTI has only ``rotation_y``, so
    a KITTI export keeps the yaw and drops the tilt.
    """

    cx: float
    cy: float
    cz: float
    length: float  # along +z, the camera's view direction
    width: float  # along +x
    height: float  # along +y
    yaw: float = 0.0  # radians about the camera's +y (down) axis
    pitch: float = 0.0  # radians about the box's own width (+x) axis
    roll: float = 0.0  # radians about the box's own length (+z) axis

    def __post_init__(self) -> None:
        for name in ("length", "width", "height"):
            if getattr(self, name) <= 0:
                raise ValidationFailed("3D box needs a positive extent", field=name)

    @classmethod
    def from_values(cls, values: Mapping[str, float]) -> Box3D:
        return cls(
            cx=float(values["cx"]),
            cy=float(values["cy"]),
            cz=float(values["cz"]),
            length=float(values["length"]),
            width=float(values["width"]),
            height=float(values["height"]),
            yaw=float(values.get("yaw", 0.0)),
            pitch=float(values.get("pitch", 0.0)),
            roll=float(values.get("roll", 0.0)),
        )

    def as_values(self) -> dict[str, float]:
        return {
            "cx": self.cx,
            "cy": self.cy,
            "cz": self.cz,
            "length": self.length,
            "width": self.width,
            "height": self.height,
            "yaw": self.yaw,
            "pitch": self.pitch,
            "roll": self.roll,
        }

    @property
    def volume(self) -> float:
        return self.length * self.width * self.height

    def rotation(self) -> tuple[tuple[float, float, float], ...]:
        """The 3x3 rotation, rows, taking the box's own axes to the camera's.

        ``Ry(yaw) @ Rx(pitch) @ Rz(roll)``. Its columns are the box's width,
        height and length directions in the camera frame.
        """
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        cr, sr = math.cos(self.roll), math.sin(self.roll)
        return (
            (cy * cr + sy * sp * sr, -cy * sr + sy * sp * cr, sy * cp),
            (cp * sr, cp * cr, -sp),
            (-sy * cr + cy * sp * sr, sy * sr + cy * sp * cr, cy * cp),
        )

    def corners(self) -> tuple[tuple[float, float, float], ...]:
        """The eight corners, rotation applied, in the camera frame.

        Order is the four bottom corners then the four top ones, each
        anticlockwise seen from above, which is what a wireframe wants.
        "Bottom" is the box's own: tilt it and the face moves with it.
        """
        r = self.rotation()
        half_w, half_h, half_l = self.width / 2, self.height / 2, self.length / 2
        points = []
        for dy in (half_h, -half_h):  # +y is down, so bottom first
            for dx, dz in ((-half_w, -half_l), (half_w, -half_l), (half_w, half_l), (-half_w, half_l)):
                points.append(
                    (
                        self.cx + r[0][0] * dx + r[0][1] * dy + r[0][2] * dz,
                        self.cy + r[1][0] * dx + r[1][1] * dy + r[1][2] * dz,
                        self.cz + r[2][0] * dx + r[2][1] * dy + r[2][2] * dz,
                    )
                )
        return tuple(points)


@dataclass(frozen=True, slots=True)
class AnnotationHead:
    """An annotation but for its geometry: all that a change to many at once checks and records.

    A label map's pixels are most of a project's data, and slow to read.
    """

    annotation_id: int
    image_id: int
    task_id: int
    track_id: int | None
    label: str
    confidence: float | None
    origin: str | None
    attributes: str | None

    @property
    def is_prediction(self) -> bool:
        return self.confidence is not None


@dataclass(frozen=True, slots=True)
class Annotation:
    """One label on one image.

    A ``confidence`` of ``None`` means a human drew it; a value means a model
    proposed it.  That single flag is what used to be two parallel tables'
    worth of duplicated mapping code.
    """

    label: str
    kind: AnnotationKind
    box: BBox | None = None
    polygon: Polygon | None = None
    box3d: Box3D | None = None
    mask: Mask | None = None
    rotation: float = 0.0
    confidence: float | None = None
    annotation_id: int | None = None
    image_id: int | None = None
    user_id: int | None = None
    # Provenance: "human", "model:<name>", "agent:<session>", "import".
    origin: str | None = None
    # The project task it answers; ``None`` until the repository files it
    # under one (a single-task project's only task, or the task named).
    task_id: int | None = None
    # The geometry of a registry type beyond the built-in ones, as canonical JSON:
    # keypoints, polyline and point read it, and so does any plugin type (GEOMETRY).
    geometry: str | None = None
    # Values for the class's attributes, as canonical JSON; None when none are set.
    attributes: str | None = None
    # OCR text regions: the transcription, its place in reading order (1..n),
    # and its metadata (language, script, legibility, granularity) as JSON.
    text: str | None = None
    reading_order: int | None = None
    text_meta: str | None = None
    # The persistent track this object belongs to in a video; None for images and untracked rows.
    track_id: int | None = None
    # The prediction run (``prediction_run``) that wrote this proposal; kept on
    # an accepted annotation too. None for human work and older predictions.
    run_id: str | None = None

    @property
    def meta(self) -> dict[str, Any]:
        """The text metadata, parsed; empty when the annotation carries none."""
        if not self.text_meta:
            return {}
        try:
            found = json.loads(self.text_meta)
        except (TypeError, json.JSONDecodeError):
            return {}
        return found if isinstance(found, dict) else {}

    def __post_init__(self) -> None:
        if self.kind is AnnotationKind.POLYGON and self.polygon is None:
            raise ValidationFailed("Polygon annotation requires points", label=self.label)
        if self.kind in (AnnotationKind.RECT, AnnotationKind.OBBOX) and self.box is None:
            raise ValidationFailed("Box annotation requires a bbox", label=self.label, kind=self.kind)
        if self.kind is AnnotationKind.BOX3D and self.box3d is None:
            raise ValidationFailed("3D annotation requires a 3D box", label=self.label)
        if self.kind is AnnotationKind.MASK and self.mask is None:
            raise ValidationFailed("Mask annotation requires its pixels", label=self.label)
        if (
            self.kind
            in (
                AnnotationKind.GEOMETRY,
                AnnotationKind.KEYPOINTS,
                AnnotationKind.POLYLINE,
                AnnotationKind.POINT,
            )
            and self.geometry is None
        ):
            raise ValidationFailed("This annotation type requires its geometry", label=self.label)

    @property
    def is_prediction(self) -> bool:
        return self.confidence is not None

    @property
    def bounds(self) -> BBox | None:
        """Best available box, deriving one from the polygon when needed."""
        if self.box is not None:
            return self.box
        return self.polygon.bbox if self.polygon is not None else None

    def as_accepted(self, user_id: int | None) -> Annotation:
        """Promote a model proposal to a human annotation."""
        return replace(self, confidence=None, user_id=user_id, annotation_id=None)

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> Self:
        """Build from an ``annotations`` row.

        The ``kind`` column is CHECK-constrained by the schema, so unlike the
        old reader this needs no setup-type argument to guess the geometry.
        """
        polygon = mask = None
        if row["segmentation"]:
            try:
                stored = json.loads(row["segmentation"])
            except (TypeError, json.JSONDecodeError):
                stored = None
            # A polygon is stored as its flat points, a mask as COCO's RLE.
            if isinstance(stored, list) and len(stored) >= 6:
                polygon = Polygon.from_flat(stored)
            elif isinstance(stored, dict):
                mask = Mask.from_values(stored)

        box3d = None
        if row.get("box3d"):
            try:
                box3d = Box3D.from_values(json.loads(row["box3d"]))
            except (TypeError, KeyError, json.JSONDecodeError):
                box3d = None

        box = None
        if row["width"] is not None and row["height"] is not None:
            box = BBox(row["x"] or 0.0, row["y"] or 0.0, row["width"], row["height"])

        confidence = row["confidence"]
        return cls(
            label=row["label"],
            kind=AnnotationKind(row["kind"]),
            box=box,
            polygon=polygon,
            box3d=box3d,
            mask=mask,
            rotation=float(row["rotation"] or 0.0),
            confidence=float(confidence) if confidence is not None else None,
            annotation_id=row["id"],
            image_id=row["image_id"],
            user_id=row.get("user_id"),
            origin=row.get("origin"),
            task_id=row.get("task_id"),
            geometry=row.get("geometry"),
            attributes=row.get("attributes"),
            text=row.get("text"),
            reading_order=row.get("reading_order"),
            text_meta=row.get("text_meta"),
            track_id=row.get("track_id"),
            run_id=row.get("run_id"),
        )

    def to_payload(self) -> dict[str, Any]:
        """JSON shape consumed by the annotation UI.

        This is the single definition of that contract; it reproduces the keys
        the previous four mapping blocks emitted.
        """
        id_key = "preannotation_id" if self.is_prediction else "annotation_id"
        payload: dict[str, Any] = {
            id_key: self.annotation_id,
            "image_id": self.image_id,
            "type": str(self.kind),
            "label": self.label,
            "rotation": self.rotation,
        }
        if self.is_prediction:
            payload["confidence"] = self.confidence
        if self.box is not None:
            payload |= {
                "x": self.box.x,
                "y": self.box.y,
                "width": self.box.width,
                "height": self.box.height,
                "bbox": list(self.box.xywh),
            }
        if self.polygon is not None:
            payload |= {
                "segmentation": [list(self.polygon.points)],
                "points": self.polygon.as_pairs(),
                "closed": True,
            }
        if self.box3d is not None:
            payload["box3d"] = self.box3d.as_values()
        if self.attributes:
            payload["attributes"] = json.loads(self.attributes)
        if self.track_id is not None:
            payload["track_id"] = self.track_id
        if self.geometry:
            stored = json.loads(self.geometry)
            payload["geometry"] = stored
            if self.kind is AnnotationKind.KEYPOINTS and isinstance(stored, dict):
                payload["keypoints"] = stored.get("points", [])
            elif self.kind is AnnotationKind.POLYLINE and isinstance(stored, dict):
                payload["points"] = [{"x": x, "y": y} for x, y in stored.get("points", [])]
                payload["closed"] = False
            elif self.kind is AnnotationKind.POINT and isinstance(stored, dict):
                payload["points"] = [{"x": stored.get("x"), "y": stored.get("y")}]
        if self.text is not None:
            payload["text"] = self.text
        if self.reading_order is not None:
            payload["reading_order"] = self.reading_order
        if self.text_meta is not None:
            payload["text_meta"] = json.loads(self.text_meta)
        if self.run_id is not None:
            payload["run_id"] = self.run_id
        return payload


@dataclass(frozen=True, slots=True)
class ProjectTask:
    """One annotation task of a project: its own type, classes and exports.

    A preset ("Bounding Box", "Segmentation"...) is a project with one task;
    a multi-task project has several, each answered on the same items.
    ``config`` holds the type's per-task options, validated by the type.
    """

    task_id: int
    key: str
    name: str
    type_key: str
    type_version: int = 1
    config: str = "{}"
    position: int = 0
    archived: bool = False

    @property
    def type(self) -> AnnotationType:
        from visiofirm.annotypes import get_type

        return get_type(self.type_key)


@dataclass(frozen=True, slots=True)
class ImageRecord:
    image_id: int
    path: str
    width: int
    height: int

    @property
    def size(self) -> tuple[int, int]:
        return (self.width, self.height)


@dataclass(frozen=True, slots=True)
class VideoRecord:
    video_id: int
    path: str
    name: str
    duration: float
    fps: float
    frame_count: int
    width: int
    height: int

    def timestamp_of(self, frame_number: int) -> float:
        return frame_number / self.fps if self.fps > 0 else 0.0


@dataclass(frozen=True, slots=True)
class FrameRecord:
    frame_id: int
    video_id: int
    image_id: int
    frame_number: int
    subsampled: bool
    timestamp: float


@dataclass(frozen=True, slots=True)
class VideoTrack:
    """One object's identity across a video's frames.

    Per-track attribute values live here; per-frame ones live on each frame's
    annotation rows. ``attributes`` is canonical JSON, None when none are set.
    """

    track_id: int
    video_id: int
    label: str
    attributes: str | None = None
    created_by: int | None = None
    created_at: str = ""
