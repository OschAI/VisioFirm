"""Wire contracts.

Pydantic models for everything crossing the HTTP boundary.  Internal values
stay as the dataclasses in :mod:`visiofirm.domain`; these exist to validate
what clients send, to document the API in OpenAPI, and to pin the JSON shape
the annotation UI depends on.

:class:`AnnotationIn` is deliberately permissive.  The existing front-end sends
a label under three different keys and geometry in four different shapes
depending on the tool in use; accepting all of them here keeps the browser code
working unchanged while everything behind this layer deals in one normalised
:class:`~visiofirm.domain.Annotation`.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D, Polygon, SetupType
from visiofirm.errors import ValidationFailed

# --------------------------------------------------------------------- shared

Confidence = Annotated[float, Field(ge=0.0, le=1.0)]


class Schema(BaseModel):
    """Base: reject unknown fields on input so typos surface as 422s."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ErrorResponse(Schema):
    error: str = Field(description="Stable machine-readable code.")
    detail: str
    context: dict[str, object] | None = None
    incident: str | None = Field(
        default=None, description="Set for unexpected failures; quote it in bug reports."
    )


# ------------------------------------------------------------------ annotations


class Box3DIn(Schema):
    """An oriented 3D box in metres, in the camera frame."""

    cx: float
    cy: float
    cz: float = Field(gt=0, description="Metres in front of the camera.")
    length: float = Field(gt=0, description="Extent along the view direction.")
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    yaw: float = Field(default=0.0, description="Radians about the camera's down axis.")
    pitch: float = Field(default=0.0, description="Radians about the box's width axis, after yaw.")
    roll: float = Field(default=0.0, description="Radians about the box's length axis, after pitch.")

    def to_domain(self) -> Box3D:
        return Box3D(
            cx=self.cx,
            cy=self.cy,
            cz=self.cz,
            length=self.length,
            width=self.width,
            height=self.height,
            yaw=self.yaw,
            pitch=self.pitch,
            roll=self.roll,
        )

    @classmethod
    def from_domain(cls, box: Box3D) -> Self:
        return cls(**box.as_values())


class AnnotationIn(BaseModel):
    """One annotation as a client sends it."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    label: str = Field(validation_alias=AliasChoices("label", "category_name", "class_name"))
    type: str | None = None
    bbox: list[float] | None = Field(default=None, description="[x, y, width, height] in pixels.")
    x: float | None = None
    y: float | None = None
    width: float | None = None
    height: float | None = None
    rotation: float = 0.0
    segmentation: list[float] | list[list[float]] | None = Field(
        default=None, description="Flat [x,y,...] or nested [[x,y,...]]."
    )
    points: list[dict[str, float]] | None = None
    box3d: Box3DIn | None = None
    confidence: Confidence | None = None
    keyframe_frame: int | None = Field(
        default=None,
        ge=0,
        description="Frame this was drawn on. Interpolation and keyframe tracking need it.",
    )

    @model_validator(mode="after")
    def _coalesce_box(self) -> Self:
        if self.bbox is None and None not in (self.x, self.y, self.width, self.height):
            self.bbox = [self.x, self.y, self.width, self.height]
        return self

    def _polygon(self) -> Polygon | None:
        if self.points:
            return Polygon.from_pairs([(p["x"], p["y"]) for p in self.points if "x" in p and "y" in p])
        seg = self.segmentation
        if not seg:
            return None
        # A single nested ring is the COCO shape; anything deeper is not a polygon.
        flat = seg[0] if isinstance(seg[0], list) else seg
        return Polygon.from_flat(flat) if len(flat) >= 6 else None

    def to_domain(self, setup_type: SetupType) -> Annotation:
        """Normalise onto the project's geometry, raising ValidationFailed if impossible."""
        polygon = self._polygon()
        box = BBox.from_sequence(self.bbox) if self.bbox else None

        if setup_type.is_3d:
            if self.box3d is None:
                raise ValidationFailed("A 3D project needs a 3D box", label=self.label)
            # The 2D box rides along when the client sends one: it is the
            # footprint the editor drew on the image, and the exporters want it.
            return Annotation(
                label=self.label,
                kind=AnnotationKind.BOX3D,
                box=box,
                box3d=self.box3d.to_domain(),
                confidence=self.confidence,
            )

        if setup_type is SetupType.CLASSIFICATION:
            kind = AnnotationKind.CLASSIFICATION
            box = polygon = None
        elif setup_type.kind is AnnotationKind.POLYGON and polygon is not None:
            kind = AnnotationKind.POLYGON
        elif box is not None:
            kind = AnnotationKind.OBBOX if setup_type.is_rotated else AnnotationKind.RECT
        elif polygon is not None:
            kind, box = AnnotationKind.POLYGON, None
        else:
            kind = setup_type.kind

        return Annotation(
            label=self.label,
            kind=kind,
            box=box if kind in (AnnotationKind.RECT, AnnotationKind.OBBOX) else None,
            polygon=polygon if kind is AnnotationKind.POLYGON else None,
            rotation=self.rotation if setup_type.is_rotated else 0.0,
            confidence=self.confidence,
        )


class AnnotationOut(Schema):
    """One annotation as the API returns it."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    id: int | None = None
    image_id: int | None = None
    label: str
    type: str
    bbox: list[float] | None = None
    rotation: float = 0.0
    segmentation: list[list[float]] | None = None
    box3d: Box3DIn | None = None
    confidence: Confidence | None = None
    user_id: int | None = None

    @classmethod
    def from_domain(cls, annotation: Annotation) -> Self:
        return cls(
            id=annotation.annotation_id,
            image_id=annotation.image_id,
            label=annotation.label,
            type=str(annotation.kind),
            bbox=list(annotation.box.xywh) if annotation.box else None,
            rotation=annotation.rotation,
            segmentation=[list(annotation.polygon.points)] if annotation.polygon else None,
            box3d=Box3DIn.from_domain(annotation.box3d) if annotation.box3d else None,
            confidence=annotation.confidence,
            user_id=annotation.user_id,
        )


class AnnotationSave(Schema):
    annotations: list[AnnotationIn] = Field(default_factory=list)
    mark_reviewed: bool = True
    draft: bool = Field(
        default=False,
        description="Keep work in progress without accepting anything: items sent with a "
        "confidence stay model proposals, and the image is not marked reviewed. "
        "Without it, a save is an approval and every item becomes the annotator's.",
    )


class AnnotationPage(Schema):
    annotations: list[AnnotationOut]
    predictions: list[AnnotationOut]
    reviewed: bool


# --------------------------------------------------------------------- project


class ProjectCreate(Schema):
    name: str | None = Field(default=None, max_length=120, description="Auto-generated when omitted.")
    description: str = ""
    setup_type: SetupType
    classes: list[str] = Field(min_length=1)
    upload_id: str | None = Field(default=None, description="Chunked-upload batch to import.")
    target_fps: float = Field(default=5.0, gt=0, le=120)
    org: str | None = Field(
        default=None,
        description="Slug of the owning organisation. Defaults to your personal workspace.",
    )


class ClassStyle(BaseModel):
    """How one class is drawn. Every field falls back to ``defaults``.

    Open to extra keys, unlike the rest of the schema: this is presentation
    state the canvas owns, and a browser running yesterday's bundle must not
    have its settings silently dropped by today's server.
    """

    model_config = ConfigDict(extra="allow")

    stroke_color: str | None = None
    fill_color: str | None = None
    stroke_width: float | None = Field(default=None, ge=0)
    fill_opacity: float | None = Field(default=None, ge=0, le=1)
    render_mode: Literal["outline", "fill", "outline_fill"] | None = None
    dash: list[float] | None = None


class AnnotationStyleConfig(BaseModel):
    """The canvas's display settings, saved per project."""

    model_config = ConfigDict(extra="allow")

    version: int = 1
    defaults: ClassStyle = Field(default_factory=ClassStyle)
    selected: ClassStyle = Field(default_factory=ClassStyle)
    preannotation: ClassStyle = Field(default_factory=ClassStyle)
    classes: dict[str, ClassStyle] = Field(default_factory=dict)


class ProjectSummary(Schema):
    name: str
    setup_type: SetupType
    created_at: str
    image_count: int
    annotated_count: int
    org: str
    role: str


class ProjectDetail(ProjectSummary):
    description: str
    classes: list[str]
    annotation_style: AnnotationStyleConfig | None = None


class ProjectStatisticsOut(Schema):
    total_images: int
    annotated_images: int
    non_annotated_images: int
    reviewed_images: int
    class_distribution: dict[str, int]
    annotations_per_image: list[int]


class ClassesAdd(Schema):
    classes: list[str] = Field(min_length=1)


class AnnotationStyle(Schema):
    style: AnnotationStyleConfig = Field(validation_alias=AliasChoices("style", "styleConfig"))


# ---------------------------------------------------------------------- media


class ImageOut(Schema):
    id: int
    filename: str
    url: str
    width: int
    height: int
    annotated: bool = False
    predicted: bool = False
    reviewed: bool = False
    annotator: str | None = None


class VideoOut(Schema):
    id: int
    name: str
    url: str
    duration: float
    fps: float
    frame_count: int
    width: int
    height: int


class FrameOut(Schema):
    frame_number: int
    timestamp: float
    subsampled: bool


# ------------------------------------------------------------------ inference


class PreannotateRequest(Schema):
    mode: Literal["zero-shot", "custom-model", "clip"] = "zero-shot"
    model: str = Field(default="tiny", description="'tiny'/'base' for DINO, else a YOLO weight name or path.")
    device: Literal["auto", "cpu", "cuda", "mps"] = "auto"
    box_threshold: Confidence = 0.2
    segmenter: str = Field(
        default="auto", description="Segmentation backend; see GET /api/v1/models. 'auto' is SAM 2.1 tiny."
    )


class AcceptPredictionsRequest(Schema):
    min_confidence: Confidence = 0.5
    video_id: int | None = None


class JobStatus(Schema):
    id: str
    kind: str
    state: Literal["pending", "running", "completed", "failed", "cancelled"]
    progress: float = Field(ge=0.0, le=100.0)
    detail: str | None = None
    result: dict[str, int] | None = Field(
        default=None, description="Counters the finished job reported, e.g. {'processed': 12}."
    )


class BackendInfo(Schema):
    name: str
    available: bool
    description: str
    missing: list[str] = Field(default_factory=list)


class ModelCatalog(Schema):
    segmenters: list[BackendInfo]
    detectors: dict[str, list[str]] = Field(
        description="Published weights per task: detect, segment, obb, classify.",
    )
    open_vocabulary: list[str] = Field(
        default_factory=list,
        description="Zero-shot detectors addressed by name rather than a weight file.",
    )
    device: str = Field(description="Resolved device and precision for this host.")


# ----------------------------------------------------------------- operations


class ExportRequest(Schema):
    format: str
    images: list[str] | None = None
    videos: list[str] | None = Field(
        default=None, description="Video filenames (or server paths) to export; all when omitted."
    )
    split_choices: list[str] = Field(default_factory=lambda: ["train"])
    split_ratios: dict[str, float] = Field(default_factory=lambda: {"train": 100})
    extract_frames: bool = False
    semantic: bool = False


class DeleteImagesRequest(Schema):
    images: list[str] = Field(min_length=1)


class Deleted(Schema):
    deleted: int


# ------------------------------------------------------------------ uploads


class UploadCreated(Schema):
    upload_id: str


class UploadStatus(Schema):
    upload_id: str
    files: dict[str, int] = Field(description="Assembled filename to byte size.")
    pending_chunks: dict[str, int] = Field(default_factory=dict, description="file_id to chunks received.")


class ChunkAccepted(Schema):
    file_id: str
    chunk_index: int
    received: int


class FileAssembled(Schema):
    filename: str
    size: int


class AnnotationSummary(Schema):
    """What an upload's annotation files contain, before committing to import."""

    coco_files: list[str] = Field(default_factory=list)
    yolo_files: list[str] = Field(default_factory=list)
    annotated_images: int = 0
    class_mapping: dict[str, str | None] = Field(default_factory=dict)


# ------------------------------------------------------------------ account


class Account(Schema):
    id: int
    username: str
    email: str
    first_name: str
    last_name: str
    company: str = ""
    avatar: str
    api_key: str | None = None


class ApiKey(Schema):
    api_key: str


class DeviceInfo(Schema):
    device: str = Field(description="Resolved device and precision for this host.")
    cuda_available: bool
    inference_installed: bool


# ----------------------------------------------------------------- tracking


class TrackRequest(Schema):
    method: Literal["cv2", "interpolate", "sam2"] = "cv2"
    tracker_type: Literal["csrt", "kcf", "mil", "boosting", "medianflow", "tld", "mosse"] = "csrt"
    start_frame: int = Field(ge=0)
    end_frame: int = Field(ge=0)
    annotations: list[AnnotationIn] = Field(min_length=1)
    use_keyframes: bool = False
    output_type: Literal["bbox", "mask"] = "bbox"
    sam_model: str = "sam2.1_t.pt"
    device: Literal["auto", "cpu", "cuda", "mps"] = "auto"
    bbox_padding_px: int = Field(default=0, ge=0)


class ImportRequest(Schema):
    """Add an existing upload's contents to a project already created."""

    upload_id: str
    target_fps: float = Field(default=5.0, gt=0, le=120)


class ImportResult(Schema):
    new_images: int
    new_videos: int
    annotated_images: int


class DepthRequest(Schema):
    """Ask for one image's depth map."""

    model: str = Field(default="moge-2-vitl", description="A name from GET /depth/models.")
    device: Literal["auto", "cpu", "cuda", "mps"] = "auto"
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
    device: Literal["auto", "cpu", "cuda", "mps"] = "auto"


class SegmentClient(Schema):
    """Which open editor is asking; the click model stays loaded while any is."""

    client: str = Field(min_length=8, max_length=64, description="A random id the editor makes once per tab.")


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


class SegmentOut(Schema):
    polygon: list[tuple[float, float]]
    x: float
    y: float
    width: float
    height: float
    score: float
    backend: str = Field(description="The segmentation model that answered.")
    box3d: Box3DIn | None = None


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


class Health(Schema):
    status: str
    version: str


class SuggestedName(Schema):
    name: str


class ClassesResult(Schema):
    added: int
    classes: list[str]


class Saved(Schema):
    """Acknowledgement for a write with nothing else to report."""

    saved: bool = True


class SaveResult(Schema):
    saved: int = Field(description="Annotations written.")


class Accepted(Schema):
    accepted: int = Field(description="Predictions promoted to annotations.")


class UploadResult(Schema):
    added: int
    received: int
    rejected: list[str] = Field(default_factory=list)


class FrameAnnotations(Schema):
    """One frame's annotations, split by who made them."""

    annotations: list[AnnotationOut] = Field(default_factory=list)
    predictions: list[AnnotationOut] = Field(default_factory=list)


class OrganisationOut(Schema):
    """A workspace the signed-in account belongs to."""

    slug: str
    name: str
    personal: bool
    role: str


class OrganisationCreate(Schema):
    name: str = Field(min_length=1, max_length=120)


class MemberOut(Schema):
    username: str
    email: str
    role: str


class MemberUpsert(Schema):
    username: str = Field(min_length=1, max_length=120, description="Username or email.")
    role: Literal["owner", "editor", "viewer"] = "editor"
