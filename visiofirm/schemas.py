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

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, JsonValue, model_validator

from visiofirm.config import DevicePreference
from visiofirm.domain import (
    Annotation,
    AnnotationKind,
    BBox,
    Box3D,
    Mask,
    Polygon,
    SceneUp,
    SetupType,
    SignupMode,
    UpAxis,
    UserActionName,
)
from visiofirm.errors import ValidationFailed

# --------------------------------------------------------------------- shared

Confidence = Annotated[float, Field(ge=0.0, le=1.0)]


class Schema(BaseModel):
    """Base: reject unknown fields on input so typos surface as 422s."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class RejectedFile(Schema):
    """A file the server refused, and why, in words an annotator can act on."""

    filename: str
    reason: str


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
    cz: float = Field(description="Metres in front of the camera; anywhere in a 3D scene.")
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


class MaskIn(Schema):
    """One class's pixels on one image, as COCO's uncompressed RLE."""

    size: tuple[int, int] = Field(description="[height, width] of the image.")
    counts: list[int] = Field(
        description="Alternating unlabelled and labelled run lengths, starting unlabelled, "
        "over the pixels in column-major order."
    )

    def to_domain(self) -> Mask:
        return Mask(self.size[0], self.size[1], tuple(self.counts))

    @classmethod
    def from_domain(cls, mask: Mask) -> Self:
        return cls(size=(mask.height, mask.width), counts=list(mask.counts))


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
    mask: MaskIn | None = Field(default=None, description="Semantic Segmentation: the class's pixels.")
    confidence: Confidence | None = None
    origin: str | None = Field(
        default=None,
        max_length=64,
        description="Provenance of a proposal sent with a confidence, e.g. 'tracker:csrt'.",
    )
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
            if setup_type is SetupType.BOUNDING_BOX_3D and self.box3d.cz <= 0:
                # Lifted from a photograph, a box behind the camera cannot be seen.
                raise ValidationFailed("3D box must be in front of the camera", cz=self.box3d.cz)
            # The 2D box rides along when the client sends one: it is the
            # footprint the editor drew on the image, and the exporters want it.
            return Annotation(
                label=self.label,
                kind=AnnotationKind.BOX3D,
                box=box,
                box3d=self.box3d.to_domain(),
                confidence=self.confidence,
            )

        if setup_type.is_semantic:
            if self.mask is None:
                raise ValidationFailed("A semantic segmentation project needs a mask", label=self.label)
            mask = self.mask.to_domain()
            # The bounds the editor sends ride along; a mask without them gets none.
            return Annotation(
                label=self.label,
                kind=AnnotationKind.MASK,
                box=box,
                mask=mask,
                confidence=self.confidence,
                origin=self.origin if self.confidence is not None else None,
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
            origin=self.origin if self.confidence is not None else None,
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
    mask: MaskIn | None = None
    confidence: Confidence | None = None
    user_id: int | None = None
    origin: str | None = None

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
            mask=MaskIn.from_domain(annotation.mask) if annotation.mask else None,
            confidence=annotation.confidence,
            user_id=annotation.user_id,
            origin=annotation.origin or ("human" if annotation.confidence is None else "model"),
        )


class PredictionsPut(Schema):
    predictions: list[AnnotationIn] = Field(default_factory=list)
    replace: bool = Field(default=True, description="Drop this image's earlier predictions first.")
    origin: str | None = Field(default=None, description="Provenance to record; defaults to the caller.")


class AnnotationPatch(BaseModel):
    """Fields to change on one annotation; anything omitted is kept."""

    model_config = ConfigDict(extra="forbid")

    label: str | None = None
    bbox: list[float] | None = Field(default=None, description="[x, y, width, height] in pixels.")
    rotation: float | None = None
    segmentation: list[float] | None = None
    box3d: Box3DIn | None = None
    confidence: Confidence | None = None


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
    etag: str | None = Field(default=None, description="Send as If-Match to refuse a write on stale data.")
    ref: str = "main"


# --------------------------------------------------------------------- project


class ProjectCreate(Schema):
    name: str | None = Field(default=None, max_length=120, description="Auto-generated when omitted.")
    description: str = ""
    setup_type: SetupType
    classes: list[str] = Field(min_length=1)
    upload_id: str | None = Field(default=None, description="Chunked-upload batch to import.")
    target_fps: float = Field(default=5.0, gt=0, le=120)
    up_axis: UpAxis = Field(
        default="auto",
        description="3D scenes: the file's up axis, which the view is levelled on. 'auto' reads it off the scan's floor, or without one "
        "follows the format: +z for PLY, PCD, LAS/LAZ and STL, +y for OBJ and glTF; '-y' is a camera frame.",
    )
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


Visibility = Literal["organisation", "private"]


class ProjectSummary(Schema):
    name: str
    setup_type: SetupType
    created_at: str
    image_count: int
    annotated_count: int
    org: str
    role: str
    visibility: Visibility = "organisation"
    archived: bool = False


class ProjectDetail(ProjectSummary):
    description: str
    classes: list[str]
    annotation_style: AnnotationStyleConfig | None = None
    rejected: list[RejectedFile] = Field(
        default_factory=list, description="On creation: uploaded files that were not imported, and why."
    )


class ProjectStatisticsOut(Schema):
    total_images: int
    annotated_images: int
    non_annotated_images: int
    reviewed_images: int
    class_distribution: dict[str, int]
    annotations_per_image: list[int]


class SizeBuckets(Schema):
    """Annotations by area, with COCO's thresholds: small < 32², medium < 96² pixels, large above."""

    small: int = 0
    medium: int = 0
    large: int = 0


class ClassBalanceRow(Schema):
    label: str
    instances: int = Field(description="Accepted annotations of this class.")
    images: int = Field(description="Images (frames, in a video project) carrying at least one.")
    predictions: int = Field(description="Proposals of this class still waiting for review.")
    share: float = Field(description="Fraction of all accepted annotations, 0 to 1.")
    under_represented: bool = Field(
        description="None at all, under half the mean per class, or the largest class has 3 times as many."
    )
    sizes: SizeBuckets | None = Field(default=None, description="None where annotations have no extent.")
    example_image: str | None = Field(
        default=None, description="An image carrying it, for similarity search."
    )
    frames: int | None = Field(default=None, description="Video: frames carrying it, keyframes or tracked.")
    tracks: int | None = Field(default=None, description="Video: unbroken runs of frames, per video.")


class ClassBalance(Schema):
    """How the labels are spread over classes, sizes and images, and what to do about it."""

    setup_type: SetupType
    unit: Literal["image", "frame"]
    total_images: int
    labelled_images: int
    unlabelled_images: int
    instances: int
    predictions: int
    objects_per_image: float = Field(description="Mean accepted annotations per labelled image.")
    max_objects_per_image: int
    imbalance_ratio: float | None = Field(
        description="Largest class over smallest non-empty class; None with fewer than two labelled classes."
    )
    classes: list[ClassBalanceRow]
    suggestions: list[str]


class ClassesAdd(Schema):
    classes: list[str] = Field(min_length=1)


class AnnotationStyle(Schema):
    style: AnnotationStyleConfig = Field(validation_alias=AliasChoices("style", "styleConfig"))


class ClassesOrder(Schema):
    classes: list[str] = Field(
        min_length=1, description="Every class of the project, in the new order (it numbers a YOLO export)."
    )


class PreannotationDefaults(Schema):
    """Where the pre-annotation dialog and the editor's prediction filter start, per project."""

    box_threshold: float = Field(
        default=0.2, ge=0.05, le=0.95, description="Confidence floor the pre-annotation dialog starts at."
    )
    review_threshold: float = Field(
        default=0.4, ge=0.0, le=1.0, description="Predictions below this start hidden in the editor."
    )


class ProjectSettings(Schema):
    """Everything the project settings page shows."""

    project: str = Field(description="The folder: the name in every URL. It never changes.")
    name: str = Field(description="The display name.")
    description: str
    labeling_guide: str
    setup_type: SetupType
    classes: list[str]
    annotation_style: AnnotationStyleConfig | None = None
    preannotation: PreannotationDefaults
    org: str
    org_name: str
    personal: bool = Field(
        description="Owned by a personal workspace, so visible to one person whatever its visibility."
    )
    role: str
    visibility: Visibility
    archived: bool


class ProjectSettingsUpdate(Schema):
    """Any subset of the editable settings; what is left out stays as it is."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    labeling_guide: str | None = Field(default=None, max_length=200_000)
    annotation_style: AnnotationStyleConfig | None = None
    preannotation: PreannotationDefaults | None = None


class VisibilityChange(Schema):
    visibility: Visibility = Field(
        description="organisation: every member of the owning organisation. "
        "private: only the project's creator and the organisation's owners."
    )


class ProjectTransfer(Schema):
    """Exactly one of the two: an organisation you own, or a person (their personal workspace)."""

    org: str | None = Field(default=None, description="Slug of an organisation you are an owner of.")
    user: str | None = Field(default=None, description="Username or email of the new owner.")

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        if (self.org is None) == (self.user is None):
            raise ValueError("Give either org or user")
        return self


class ProjectOwner(Schema):
    org: str
    org_name: str


# ---------------------------------------------------------------------- media


class ImageOut(Schema):
    id: int
    filename: str
    url: str
    thumbnail: str = Field(default="", description="A small cached WebP preview, for grids.")
    width: int
    height: int
    annotated: bool = False
    predicted: bool = False
    reviewed: bool = False
    annotator: str | None = None


class ImagePage(Schema):
    """One page of the image browser."""

    items: list[ImageOut]
    next_cursor: str | None = Field(
        default=None, description="Pass as ``after`` for the next page; null on the last page."
    )


class ImageCountsOut(Schema):
    total: int
    done: int = Field(description="Annotated or reviewed.")
    pre_annotated: int = Field(description="Predictions waiting for review, nothing else.")
    unannotated: int
    matching: int = Field(description="Images matching the filters of this request.")


class ImagePosition(Schema):
    index: int | None = Field(description="Zero-based position in the filtered, sorted list; null if absent.")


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
    model: str = Field(
        default="tiny",
        description="'tiny'/'base' for Grounding DINO, an RT-DETRv2 name ('rtdetr-v2-r18' …), on a Semantic "
        "Segmentation project a scene model ('upernet-convnext-tiny', 'segformer-b0-ade'), or with the "
        "ultralytics extra a YOLO weight name or path.",
    )
    device: DevicePreference = "auto"
    box_threshold: Confidence = 0.2
    segmenter: str = Field(
        default="auto", description="Segmentation backend; see GET /api/v1/models. 'auto' is SAM 2.1 tiny."
    )
    images: list[str] | None = Field(
        default=None,
        max_length=10_000,
        description="Only these files (annotated or not; their earlier predictions are replaced). "
        "Omit for every image with neither annotations nor predictions.",
    )
    classes: list[str] | None = Field(default=None, description="Only these project classes.")
    prompt_map: dict[str, str] | None = Field(
        default=None, description="Detector phrase per class, e.g. {'worker': 'person wearing a hard hat'}."
    )


class AcceptPredictionsRequest(Schema):
    min_confidence: Confidence = 0.5
    video_id: int | None = None
    images: list[str] | None = Field(default=None, description="Only predictions on these files.")
    annotation_ids: list[int] | None = Field(default=None, description="Only these predictions.")
    origin: str | None = Field(
        default=None, description="Only predictions from this origin; '*' is a wildcard."
    )
    classes: list[str] | None = Field(default=None, description="Only predictions of these classes.")
    dry_run: bool = Field(default=False, description="Report what would be accepted and change nothing.")


class AnnotationScope(Schema):
    """Which annotations a bulk change applies to. Filters combine with AND;
    with none, every annotation of ``kind`` in the project matches."""

    images: list[str] | None = Field(default=None, description="Only on these files.")
    annotation_ids: list[int] | None = Field(default=None, description="Only these ids.")
    classes: list[str] | None = Field(default=None, description="Only these classes.")
    origin: str | None = Field(default=None, description="Only this origin; '*' is a wildcard.")
    kind: Literal["predictions", "annotations", "all"] = Field(
        default="all",
        description="predictions (model proposals), annotations (accepted) or all.",
    )
    dry_run: bool = Field(default=False, description="Report what would change and change nothing.")


class RelabelRequest(AnnotationScope):
    to: str = Field(min_length=1, description="The class to give them; must exist in the project.")


class BulkChange(Schema):
    changed: int = 0
    dry_run: bool = False
    would_change: int | None = None
    by_class: dict[str, int] = Field(default_factory=dict, description="Matching annotations per class.")
    images: list[str] = Field(default_factory=list, description="Files they are on.")


class JobStatus(Schema):
    id: str
    kind: str
    state: Literal["pending", "running", "completed", "failed", "cancelled"]
    progress: float = Field(ge=0.0, le=100.0)
    detail: str | None = None
    result: dict[str, int | dict[str, int]] | None = Field(
        default=None,
        description="Counters the finished job reported, e.g. {'processed': 12, 'by_class': {'car': 30}}.",
    )


class BackendInfo(Schema):
    name: str
    available: bool
    description: str
    missing: list[str] = Field(default_factory=list)


class ModelCatalog(Schema):
    segmenters: list[BackendInfo]
    detectors: dict[str, list[str]] = Field(
        description="Published weights per task: detect, segment, obb, classify, semantic.",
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
    ref: str | None = Field(
        default=None, description="Export a tag, branch or commit instead of the live annotations."
    )


class DeleteImagesRequest(Schema):
    images: list[str] = Field(min_length=1)
    dry_run: bool = Field(default=False, description="Count what would be deleted; change nothing.")


class Deleted(Schema):
    deleted: int
    dry_run: bool = False
    would_delete: int | None = None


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


class BatchStored(Schema):
    """Outcome of sending several small files in one request."""

    stored: list[FileAssembled] = Field(default_factory=list)
    rejected: list[RejectedFile] = Field(default_factory=list)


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
    has_api_key: bool = Field(default=False, description="The key itself is shown once, when it is issued.")


class ApiKey(Schema):
    api_key: str


class Preferences(Schema):
    """How the annotation canvas looks and behaves for one person, on every project.

    The project's annotation layout decides each class's colour, line width,
    fill and render mode. These preferences are applied on top of it: opacity
    fades a whole shape, thickness multiplies the project's line width, and
    the outline style tells predictions apart. At the defaults you see the
    project's layout unchanged.
    """

    annotation_opacity: float = Field(default=1.0, ge=0.1, le=1.0, description="Opacity of annotations.")
    annotation_thickness: float = Field(
        default=1.0, ge=0.25, le=4.0, description="Multiplies the project's line width for annotations."
    )
    prediction_opacity: float = Field(default=1.0, ge=0.1, le=1.0, description="Opacity of predictions.")
    prediction_thickness: float = Field(
        default=1.0, ge=0.25, le=4.0, description="Multiplies the project's line width for predictions."
    )
    prediction_outline: Literal["dashed", "dotted", "solid"] = Field(
        default="dashed", description="How a prediction's outline is drawn."
    )
    show_labels: bool = Field(
        default=False, description="Write the class beside every shape, not only on hover."
    )
    show_confidence: bool = Field(default=True, description="Add a prediction's confidence to its label.")
    label_font_size: int = Field(default=12, ge=9, le=28, description="Label text size, in pixels.")
    handle_size: int = Field(
        default=4, ge=2, le=14, description="Radius of vertex and resize handles, in pixels."
    )
    crosshair: bool = Field(default=False, description="Guide lines across the image at the pointer.")
    dim_unselected: bool = Field(default=False, description="Fade every shape but the selected one.")
    initial_zoom: Literal["fit", "actual"] = Field(
        default="fit", description="Open each image fitted to the view, or at 100%."
    )
    autosave: bool = Field(
        default=False, description="Save your edits as a draft when you move to another image."
    )
    confirm_delete: bool = Field(default=False, description="Ask before the Delete key removes a shape.")
    browser_layout: Literal["grid", "list"] = Field(
        default="grid", description="How the image browser opens."
    )
    thumbnail_size: Literal["small", "medium", "large"] = Field(
        default="medium", description="Thumbnail size in the image browser's grid."
    )
    workspace: str | None = Field(
        default=None,
        max_length=120,
        description="The workspace (organisation slug) the dashboard shows and new projects go to; "
        "none for all of them.",
    )


class DeviceInfo(Schema):
    device: str = Field(description="Resolved device and precision for this host.")
    cuda_available: bool
    inference_installed: bool


# ----------------------------------------------------------------- tracking


class TrackingOptions(Schema):
    """What this host can track with, so a client offers only what will run."""

    methods: list[Literal["cv2", "interpolate", "sam2"]]
    opencv_trackers: list[str] = Field(description="OpenCV trackers in the installed cv2 build.")
    sam_models: list[str] = Field(description="SAM 2.1 checkpoints for method 'sam2'.")
    cuda_available: bool


class TrackRequest(Schema):
    method: Literal["cv2", "interpolate", "sam2"] = "cv2"
    tracker_type: Literal["csrt", "kcf", "mil", "boosting", "medianflow", "tld", "mosse"] = "csrt"
    start_frame: int = Field(ge=0)
    end_frame: int = Field(ge=0)
    annotations: list[AnnotationIn] = Field(min_length=1)
    use_keyframes: bool = False
    output_type: Literal["bbox", "mask"] = "bbox"
    sam_model: str = Field(
        default="facebook/sam2.1-hiera-tiny", description="A SAM 2 / 2.1 checkpoint VisioFirm knows."
    )
    device: DevicePreference = "auto"
    bbox_padding_px: int = Field(default=0, ge=0)


class ImportRequest(Schema):
    """Add an existing upload's contents to a project already created."""

    upload_id: str
    target_fps: float = Field(default=5.0, gt=0, le=120)
    up_axis: UpAxis = Field(
        default="auto",
        description="3D scenes: the file's up axis, which the view is levelled on. 'auto' reads it off the scan's floor, or without one "
        "follows the format: +z for PLY, PCD, LAS/LAZ and STL, +y for OBJ and glTF; '-y' is a camera frame.",
    )


class ImportResult(Schema):
    new_images: int
    new_videos: int
    annotated_images: int
    converting_scenes: int = Field(
        default=0, description="3D scenes queued for conversion; each opens once its job is done."
    )
    rejected: list[RejectedFile] = Field(
        default_factory=list, description="Uploaded files that were not imported, with the reason."
    )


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
    etag: str | None = None


class Accepted(Schema):
    accepted: int = Field(description="Predictions promoted to annotations.")
    dry_run: bool = False
    would_accept: int | None = None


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
    members: int = Field(default=1, description="How many accounts belong to it.")
    logo_url: str | None = Field(default=None, description="The logo an owner uploaded; none for the emblem.")


class OrganisationCreate(Schema):
    name: str = Field(min_length=1, max_length=120)


class MemberOut(Schema):
    username: str
    email: str
    role: str


class MemberUpsert(Schema):
    username: str = Field(min_length=1, max_length=120, description="Username or email.")
    role: Literal["owner", "editor", "viewer"] = "editor"


class InvitationIn(Schema):
    """Invite someone into an organisation.

    With ``email`` of an existing account, that account is added at once, as
    ``PUT /members`` does. Any other address gets an invitation for that
    address; without ``email`` the invitation is a link anyone holding it may use.
    """

    email: str | None = Field(default=None, max_length=255, description="Leave out for a link.")
    role: Literal["owner", "editor", "viewer"] = "editor"
    expires_in_days: int = Field(default=7, ge=1, le=90)


class InvitationOut(Schema):
    id: int
    org: str = Field(description="The organisation's slug.")
    email: str | None = Field(description="None for a link.")
    role: str
    created_at: datetime
    expires_at: datetime


class InvitationCreated(Schema):
    """What an invitation produced: a member added at once, or a link to pass on."""

    member: MemberOut | None = None
    invitation: InvitationOut | None = None
    link: str | None = Field(default=None, description="Shown once; the app sends no email.")


# --------------------------------------------------------------- agent assists
class DetectRequest(Schema):
    prompt: str | None = Field(
        default=None, description="Free text, comma-separated phrases; results are labelled with the phrase."
    )
    classes: list[str] | None = Field(default=None, description="Project classes to look for (default: all).")
    prompt_map: dict[str, str] | None = Field(
        default=None, description="Phrase per class, e.g. {'worker': 'person wearing a hard hat'}."
    )
    mode: Literal["zero-shot", "custom-model", "clip"] = "zero-shot"
    model: str = "tiny"
    box_threshold: Confidence = 0.25
    device: DevicePreference = "auto"
    save_as_predictions: bool = Field(
        default=False,
        description="Also store the results as predictions (replacing this image's earlier ones).",
    )


class DetectOut(Schema):
    image: str
    detections: list[AnnotationOut]
    saved: int = 0


class FlagIn(Schema):
    reason: str = Field(min_length=1, max_length=2000)
    annotation_id: int | None = None


class FlagOut(Schema):
    id: int
    image_id: int
    image: str | None = None
    annotation_id: int | None
    reason: str
    origin: str | None
    created_by: int | None
    created_at: str
    resolved_at: str | None = None
    resolved_by: int | None = None
    resolution: str | None = None


class FlagResolve(Schema):
    resolution: str = ""


class SimilarityQuery(Schema):
    image: str | None = Field(default=None, description="Find images like this file.")
    text: str | None = Field(default=None, description="Find images matching this description.")
    k: int = Field(default=10, ge=1, le=500)


class SimilarImage(Schema):
    image: str
    image_id: int
    score: float
    project: str | None = None


class LabelingGuide(Schema):
    guide: str = Field(default="", max_length=200_000)


class ClassRename(Schema):
    new_name: str = Field(min_length=1, max_length=255)
    dry_run: bool = False


class ClassMerge(Schema):
    sources: list[str] = Field(min_length=1)
    target: str = Field(min_length=1, max_length=255)
    dry_run: bool = False


class ClassChange(Schema):
    changed: int = Field(description="Annotations relabelled or removed.")
    dry_run: bool = False
    classes: list[str]


class UndoRequest(Schema):
    dry_run: bool = False
    force: bool = Field(default=False, description="Also restore images a person edited after the agent.")


class UndoResult(Schema):
    dry_run: bool
    restored: list[int]
    skipped_human_edited: list[int]


# ------------------------------------------------------------------ versioning
class CommitIn(Schema):
    message: str = Field(min_length=1, max_length=5000)
    branch: str = "main"
    allow_empty: bool = False


class CommitOut(Schema):
    sha: str
    parent: str | None
    merge_parent: str | None = None
    branch: str
    message: str
    author_id: int | None
    origin: str | None = None
    created_at: str
    stats: dict[str, object] = Field(default_factory=dict)


class RefOut(Schema):
    name: str
    kind: Literal["branch", "tag"]
    commit: str | None
    protected: bool = False
    created_by: int | None = None
    created_at: str = ""


class TagIn(Schema):
    name: str = Field(min_length=1, max_length=120)
    ref: str | None = Field(default=None, description="Branch, tag or commit to tag (default: main's head).")
    protected: bool = False


class VersionStatus(Schema):
    branch: str
    head: str | None
    uncommitted_images: int
    commits: int
    branches: int
    tags: int


# ------------------------------------------------------------ account security


class SessionOut(Schema):
    """A browser signed in to this account."""

    id: int
    method: str = Field(description="password, passkey or sso.")
    ip: str | None
    user_agent: str | None
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool = Field(description="This browser.")


class PasswordConfirm(Schema):
    """Re-entering the password guards changes to how the account signs in."""

    password: str = Field(min_length=1)


class PasswordChange(Schema):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=8, max_length=1024)


class TwoFactorStatus(Schema):
    enabled: bool
    recovery_codes_left: int


class TwoFactorEnrolment(Schema):
    """Scan ``qr_svg`` (or type ``secret``) into an authenticator app, then confirm with its code."""

    secret: str
    uri: str
    qr_svg: str


class TwoFactorCode(Schema):
    code: str = Field(min_length=6, max_length=16)


class RecoveryCodes(Schema):
    """Shown once; each code signs in once in place of an app code."""

    codes: list[str]


class PasskeyOut(Schema):
    id: int
    name: str
    created_at: datetime
    last_used_at: datetime | None


class PasskeyCreate(Schema):
    credential: str = Field(
        description="The JSON of the browser's PublicKeyCredential (credential.toJSON())."
    )
    name: str = Field(default="Passkey", max_length=120)


class PasskeyRename(Schema):
    name: str = Field(min_length=1, max_length=120)


TokenScope = Literal["read", "write", "review", "admin"]


class TokenIn(Schema):
    """A fine-grained personal access token, as GitHub and Hugging Face issue them."""

    name: str = Field(min_length=1, max_length=120)
    expires_in_days: int | None = Field(
        default=90,
        ge=1,
        le=3650,
        description="Days until it stops working; null for never (not recommended).",
    )
    scopes: list[TokenScope] = Field(
        default_factory=lambda: ["read", "write", "review", "admin"],
        description="read: see projects. write: change annotations and media. review: accept and reject. "
        "admin: manage projects and members.",
    )
    projects: list[str] | None = Field(default=None, description="Only these projects; null for all of them.")


class TokenOut(Schema):
    id: int
    kind: str
    name: str
    scopes: list[str]
    projects: list[str] | None
    client_id: str | None
    expires_at: datetime | None
    created_at: datetime
    last_used_at: datetime | None
    revoked: bool


class TokenCreated(TokenOut):
    token: str = Field(description="The secret. Shown only in this response.")


# ------------------------------------------------------------- administration
class Kpis(Schema):
    users: int
    active_users: int = Field(description="Signed in during the last seven days.")
    disabled_users: int
    organisations: int = Field(description="Shared organisations; personal workspaces are left out.")
    projects: int
    archived_projects: int
    images: int
    annotations: int
    pending_predictions: int
    storage_bytes: int
    free_bytes: int


class UsageDay(Schema):
    day: str = Field(description="YYYY-MM-DD, UTC.")
    people: int = Field(description="Images or frames a person finished (marked reviewed) that day.")
    accepted: int = Field(description="Model and agent predictions accepted that day.")


class OrgUsage(Schema):
    org: str
    name: str
    people: int
    accepted: int


class Usage(Schema):
    days: int
    series: list[UsageDay]
    by_org: list[OrgUsage]
    note: str = Field(
        description="What the numbers count. A frame counts on the day it was last reviewed; a "
        "prediction a person kept by saving the frame counts as that person's frame."
    )


class Count(Schema):
    key: str
    count: int


class StorageItem(Schema):
    name: str
    org: str | None = None
    bytes: int


class Storage(Schema):
    total_bytes: int = Field(description="Everything under the cache folder.")
    free_bytes: int
    projects_bytes: int
    weights_bytes: int
    database_bytes: int | None = Field(description="The SQLite file; None on PostgreSQL.")
    by_org: list[StorageItem]
    by_project: list[StorageItem]


class LiveJob(Schema):
    id: str
    kind: str
    state: str
    progress: float
    owner: str | None


class ConnectedAgent(Schema):
    name: str = Field(description="The MCP client the token was made for.")
    owner: str
    last_used_at: datetime | None


class Live(Schema):
    jobs: list[LiveJob]
    sessions: int = Field(description="Browser sessions signed in and not expired.")
    segmenter_loaded: bool
    weights: list[StorageItem] = Field(description="Model weights downloaded on this host.")
    agent_sessions: int = Field(description="Assistant and MCP sessions working right now.")
    agents: list[ConnectedAgent] = Field(description="MCP clients holding a live token, last used first.")


class AuditOut(Schema):
    id: int
    ts: datetime
    username: str | None
    actor: str
    channel: str = Field(description="web, api, mcp, agent, cli or system.")
    action: str
    target: str | None
    details: dict[str, JsonValue]


class Overview(Schema):
    kpis: Kpis
    usage: Usage
    storage_by_org: list[StorageItem]
    projects_by_type: list[Count]
    live: Live
    attention: list[str] = Field(description="Things an administrator may want to act on.")
    recent: list[AuditOut]


class AdminUser(Schema):
    id: int
    username: str
    email: str
    name: str
    created_at: datetime | None
    last_seen_at: datetime | None
    admin: bool
    disabled: bool
    two_factor: bool
    organisations: int
    projects: int = Field(description="Projects this account created.")


class AdminOrg(Schema):
    slug: str
    name: str
    personal: bool
    owners: list[str]
    members: int
    projects: int
    bytes: int
    created_at: datetime


class AdminProject(Schema):
    name: str = Field(description="The folder, as the API names projects.")
    title: str
    org: str
    setup_type: str
    images: int
    bytes: int
    created_by: str | None
    created_at: datetime
    archived: bool


class UserAction(Schema):
    action: UserActionName


class SignupIn(Schema):
    mode: SignupMode = Field(
        description="open: anyone may sign up; invite: only with an invitation; closed: nobody."
    )
    require_two_factor: bool = Field(
        default=False,
        description="Everyone must set up two-step sign-in before using the app, from a browser, "
        "an API key or a token; service accounts are exempt.",
    )


class AdminSettings(Schema):
    agents_enabled: bool
    agents_may_administer: bool = Field(
        description="Whether MCP agents and the assistant may use administrator tools."
    )
    install_admins: list[int]
    signup: SignupIn


class AdminTokenIn(Schema):
    name: str = Field(min_length=1, max_length=120)
    expires_in_days: int | None = Field(default=90, ge=1, le=365)


class AdminToken(TokenOut):
    owner: str
