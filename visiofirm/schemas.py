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

import json
from dataclasses import replace
from datetime import datetime
from typing import Annotated, Literal, Self, TypeVar

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, JsonValue, model_validator

from visiofirm.config import DevicePreference
from visiofirm.domain import (
    Annotation,
    Box3D,
    Mask,
    Media,
    Polygon,
    ProjectTask,
    QueueKind,
    RejectRouting,
    SceneUp,
    SetupType,
    SignupMode,
    SkipRouting,
    Stage,
    UpAxis,
    UserActionName,
)
from visiofirm.fields import AttributeDef, dump_values, load_values
from visiofirm.skeletons import Skeleton

# --------------------------------------------------------------------- shared

Confidence = Annotated[float, Field(ge=0.0, le=1.0)]


class Schema(BaseModel):
    """Base: reject unknown fields on input so typos surface as 422s."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


M = TypeVar("M", bound=BaseModel)


def changed(current: M, changes: M) -> M:
    """``current`` with the fields ``changes`` was given; one left out keeps its value, None is a value."""
    return current.model_copy(update={name: getattr(changes, name) for name in changes.model_fields_set})


class RejectedFile(Schema):
    """A file the server refused, and why, in words an annotator can act on."""

    filename: str
    reason: str


class ErrorResponse(Schema):
    error: str = Field(description="Stable machine-readable code.")
    detail: str
    context: dict[str, object] | None = None
    request_id: str = Field(
        description="The request's id, also in the X-Request-ID header; the server's log has it on every line."
    )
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


LanguageCode = Annotated[
    str,
    Field(pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$", description="A BCP-47 code, e.g. 'en' or 'fr-FR'."),
]
TextScript = Literal["printed", "handwritten"]
Legibility = Literal["legible", "partly", "illegible"]
Granularity = Literal["word", "line", "block"]


class TextMeta(Schema):
    """What a text region says about its text, beyond the transcription itself."""

    language: LanguageCode = Field(default="en", description="The text's language, as a BCP-47 code.")
    script: TextScript = Field(default="printed", description="Printed or handwritten text.")
    legibility: Legibility = Field(
        default="legible", description="legible, partly legible, or illegible (which exports as ###)."
    )
    granularity: Granularity = Field(default="line", description="A word, a line or a block of text.")
    confidence: Confidence | None = Field(
        default=None,
        description="The OCR model's confidence in the transcription; kept once a person accepts the region.",
    )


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
    points: list[dict[str, float]] | list[list[float]] | None = None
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
    task: str | None = Field(
        default=None,
        max_length=64,
        description="Key of the task it answers; omit for the request's task, else the project's first.",
    )
    geometry: dict[str, JsonValue] | None = Field(
        default=None,
        description="Geometry of an annotation type beyond the built-in ones, as its geometry_schema describes.",
    )
    keypoints: list[list[float]] | list[dict[str, float]] | None = Field(
        default=None,
        description="Keypoints: [[x, y, v], ...] (or {x, y, v} objects) in the class skeleton's "
        "template order; v is 0 (not labelled), 1 (occluded) or 2 (visible).",
    )
    attributes: dict[str, JsonValue] | None = Field(
        default=None, description="Values for the class's attributes (see PUT .../classes/{name}/schema)."
    )
    text: str | None = Field(default=None, max_length=100_000, description="OCR: the transcription.")
    reading_order: int | None = Field(
        default=None, ge=1, description="OCR: its place in the image's reading order, from 1."
    )
    text_meta: TextMeta | None = Field(
        default=None, description="OCR: language, script, legibility, granularity."
    )
    track_id: int | None = Field(
        default=None, ge=1, description="Video: the persistent track this object belongs to."
    )
    run_id: str | None = Field(
        default=None,
        max_length=32,
        description="Prediction run this proposal belongs to, when keeping its provenance.",
    )

    @model_validator(mode="after")
    def _coalesce_box(self) -> Self:
        if self.bbox is None and None not in (self.x, self.y, self.width, self.height):
            self.bbox = [self.x, self.y, self.width, self.height]
        return self

    def polygon(self) -> Polygon | None:
        """The outline it carries, from ``points`` or a (nested) flat ``segmentation``."""
        if self.points:
            pairs = []
            for point in self.points:
                if isinstance(point, dict):
                    if "x" in point and "y" in point:
                        pairs.append((point["x"], point["y"]))
                elif len(point) >= 2:
                    pairs.append((point[0], point[1]))
            return Polygon.from_pairs(pairs)
        seg = self.segmentation
        if not seg:
            return None
        # A single nested ring is the COCO shape; anything deeper is not a polygon.
        flat = seg[0] if isinstance(seg[0], list) else seg
        return Polygon.from_flat(flat) if len(flat) >= 6 else None

    def to_domain(self, task: ProjectTask, media: Media) -> Annotation:
        """Checked against the task's annotation type, raising ValidationFailed if impossible."""
        made = replace(task.type.from_payload(self, media), task_id=task.task_id)
        attributes = dump_values(self.attributes) if self.attributes else None
        return replace(made, attributes=attributes, track_id=self.track_id, run_id=self.run_id)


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
    task_id: int | None = Field(default=None, description="The task it answers; see the project's tasks.")
    geometry: dict[str, JsonValue] | None = Field(
        default=None, description="Geometry of an annotation type beyond the built-in ones."
    )
    keypoints: list[list[float]] | None = Field(
        default=None, description="Keypoints: [[x, y, v], ...] in template order."
    )
    attributes: dict[str, JsonValue] | None = Field(
        default=None, description="Values for the class's attributes."
    )
    text: str | None = Field(default=None, description="OCR: the transcription.")
    reading_order: int | None = Field(default=None, description="OCR: its place in reading order, from 1.")
    text_meta: TextMeta | None = Field(
        default=None, description="OCR: language, script, legibility, granularity."
    )
    track_id: int | None = Field(
        default=None, description="Video: the persistent track this object belongs to."
    )
    run_id: str | None = Field(
        default=None,
        description="Prediction run that wrote this proposal (and kept on accepted annotations).",
    )

    @classmethod
    def from_domain(cls, annotation: Annotation) -> Self:
        geometry = json.loads(annotation.geometry) if annotation.geometry else None
        keypoints = None
        if annotation.kind is not None and str(annotation.kind) == "keypoints" and isinstance(geometry, dict):
            raw = geometry.get("points")
            if isinstance(raw, list):
                keypoints = [list(point) for point in raw if isinstance(point, (list, tuple))]
        attributes = load_values(annotation.attributes) if annotation.attributes else None
        meta = annotation.meta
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
            task_id=annotation.task_id,
            geometry=geometry,
            keypoints=keypoints,
            attributes=attributes or None,
            text=annotation.text,
            reading_order=annotation.reading_order,
            text_meta=TextMeta.model_validate(meta) if meta else None,
            track_id=annotation.track_id,
            run_id=annotation.run_id,
        )


class PredictionsPut(Schema):
    predictions: list[AnnotationIn] = Field(default_factory=list)
    replace: bool = Field(default=True, description="Drop this image's earlier predictions first.")
    origin: str | None = Field(default=None, description="Provenance to record; defaults to the caller.")
    run_id: str | None = Field(
        default=None,
        max_length=32,
        description="Attach these predictions to an existing run; omitted, a new run is recorded for this write.",
    )


class AnnotationPatch(BaseModel):
    """Fields to change on one annotation; anything omitted is kept."""

    model_config = ConfigDict(extra="forbid")

    label: str | None = None
    bbox: list[float] | None = Field(default=None, description="[x, y, width, height] in pixels.")
    rotation: float | None = None
    segmentation: list[float] | None = None
    box3d: Box3DIn | None = None
    confidence: Confidence | None = None
    points: list[dict[str, float]] | list[list[float]] | None = None
    keypoints: list[list[float]] | list[dict[str, float]] | None = None
    attributes: dict[str, JsonValue] | None = None
    text: str | None = Field(default=None, max_length=100_000)
    reading_order: int | None = Field(default=None, ge=1)
    text_meta: TextMeta | None = None
    track_id: int | None = Field(default=None, ge=1)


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


TaskKey = Annotated[
    str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$", description="Lower-case letters, digits, - and _.")
]


class TaskCreate(Schema):
    """A task to add to a project: what it is called, which annotation type, and its classes."""

    key: TaskKey
    type: str = Field(max_length=64, description="An annotation type's key, from GET /annotation-types.")
    name: str | None = Field(
        default=None, max_length=255, description="Shown in the editor; the type's label when omitted."
    )
    classes: list[str] = Field(default_factory=list)
    config: dict[str, JsonValue] = Field(
        default_factory=dict, description="The type's per-task options; see its config_schema."
    )


class TaskUpdate(Schema):
    """What to change on a task; anything omitted is kept."""

    name: str | None = Field(default=None, max_length=255)
    config: dict[str, JsonValue] | None = None
    position: int | None = Field(default=None, ge=0, description="Its place among the tasks, from 0.")
    archived: bool | None = Field(
        default=None, description="Hide it and its work from the editor and exports."
    )


class ClassSchemaOut(Schema):
    """A class's attribute schema, its skeleton template and its own key."""

    name: str
    attributes: list[AttributeDef] = Field(default_factory=list)
    skeleton: Skeleton | None = None
    hotkey: str | None = Field(default=None, description="The key that picks it, besides 1-9 by position.")


class ClassSchemaIn(Schema):
    """What to change on a class's schema; an omitted field keeps its value."""

    attributes: list[AttributeDef] | None = Field(
        default=None, description="The class's attributes, replacing its list; [] clears it."
    )
    skeleton: Skeleton | str | None = Field(
        default=None,
        description="A skeleton template, a preset name ('coco17'), or null to clear it.",
    )
    hotkey: str | None = Field(
        default=None,
        description="A letter or a digit from 1 to 9, alone or with Shift ('c', 'shift+3'), or null for none.",
    )


class TaskOut(Schema):
    id: int
    key: str
    name: str
    type: str
    type_version: int
    config: dict[str, JsonValue]
    position: int
    archived: bool
    classes: list[str]
    class_schemas: dict[str, ClassSchemaOut] = Field(
        default_factory=dict, description="Each class's attributes and skeleton, keyed by class name."
    )


class AnnotationTypeOut(Schema):
    """One annotation type of the registry: what a task of it holds and how it travels."""

    key: str
    version: int
    label: str
    icon: str
    media: list[Media]
    scope: Literal["object", "item", "timeline"]
    geometry_schema: dict[str, JsonValue] = Field(description="JSON Schema of one annotation's geometry.")
    config_schema: dict[str, JsonValue] = Field(description="JSON Schema of a task's options.")
    agreement: str | None = Field(
        description="How two passes are compared; none keeps one annotation per item."
    )
    export_formats: dict[str, list[Media]] = Field(description="Each export format, and the media it serves.")
    import_formats: list[str]
    preannotators: list[str]
    interpolates: bool
    shares: list[Media] = Field(
        description="Media on which its tasks may share a project with other tasks; empty: a project of its own."
    )
    builtin: bool = Field(description="Shipped with VisioFirm; others come from a plugin (provisional API).")


class ProjectCreate(Schema):
    name: str | None = Field(default=None, max_length=120, description="Auto-generated when omitted.")
    description: str = ""
    setup_type: SetupType | None = Field(
        default=None,
        description="A preset -- a project with one task of its type -- or 'Multi-task' with ``tasks``. "
        "Derived from ``template`` when omitted.",
    )
    classes: list[str] = Field(
        default_factory=list,
        description="A preset's classes; at least one, except on an OCR project where they are optional entity types.",
    )
    tasks: list[TaskCreate] | None = Field(
        default=None, description="A Multi-task project's tasks, at least one; each with its own classes."
    )
    template: str | None = Field(
        default=None,
        max_length=64,
        description="Create the project from a template key (GET /templates): its tasks, fields and columns.",
    )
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

    ocr_language: str | None = Field(
        default=None,
        max_length=35,
        description="An OCR project's default language, as a BCP-47 code (e.g. 'en', 'fr'); 'en' when omitted.",
    )

    @model_validator(mode="after")
    def _preset_or_tasks(self) -> Self:
        if self.template is not None:
            return self
        if self.setup_type is None:
            raise ValueError("Name a setup_type, or a template")
        if self.setup_type is SetupType.MULTI_TASK:
            if not self.tasks or self.classes:
                raise ValueError("A Multi-task project takes tasks, each with its own classes")
        elif self.tasks is not None:
            raise ValueError("A preset takes no tasks")
        elif not self.classes and self.setup_type is not SetupType.OCR:
            # An OCR project's classes are optional entity types: phone number, address...
            raise ValueError("A preset takes classes, at least one, and no tasks")
        return self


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
    classes: list[str] = Field(description="The first task's classes: all of a preset's.")
    tasks: list[TaskOut] = Field(default_factory=list)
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
    reveal: Literal["always", "on_demand"] = Field(
        default="always",
        description="always: predictions show on open. on_demand: they stay hidden until the annotator "
        "draws a first region or asks to reveal them.",
    )


class ProjectSettings(Schema):
    """Everything the project settings page shows."""

    project: str = Field(description="The folder: the name in every URL. It never changes.")
    name: str = Field(description="The display name.")
    description: str
    labeling_guide: str
    setup_type: SetupType
    media: Media = Field(description="What it annotates: images, videos or 3D scenes.")
    classes: list[str] = Field(
        description="The first task's classes; GET /projects/{name}/tasks has each task's."
    )
    annotation_style: AnnotationStyleConfig | None = None
    preannotation: PreannotationDefaults
    annotators: AnnotatorSettings
    workflow: WorkflowSettings
    org: str
    org_name: str
    personal: bool = Field(
        description="Owned by a personal workspace, so visible to one person whatever its visibility."
    )
    role: str
    visibility: Visibility
    archived: bool


class ProjectSettingsUpdate(Schema):
    """Any subset of the editable settings, and of the fields in each; what is left out stays as it is."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    labeling_guide: str | None = Field(default=None, max_length=200_000)
    annotation_style: AnnotationStyleConfig | None = None
    preannotation: PreannotationDefaults | None = None
    annotators: AnnotatorSettings | None = None
    workflow: WorkflowSettings | None = None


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


class SetAnnotator(Schema):
    """Who annotated an image on their own, as the browser's Annotators column shows them."""

    user_id: int
    initials: str | None
    status: Literal["draft", "submitted"]


class TaskHolder(Schema):
    """Someone on an image: assigned to it, or with it open."""

    user_id: int
    name: str
    initials: str | None
    kind: QueueKind | None = Field(default=None, description="An assignment's task: annotate or review.")
    since: str | None = Field(default=None, description="A claim's last heartbeat.")


class ColumnValueOut(Schema):
    """One custom column's materialised value on an item."""

    num: float | None = Field(
        default=None, description="Sortable/filterable number; null for text-only values."
    )
    text: str | None = Field(default=None, description="Display text.")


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
    annotator: str | None = Field(default=None, description="Initials of whoever approved the image.")
    objects: int = Field(default=0, description="Human annotations.")
    predictions: int = Field(default=0, description="Predictions waiting for review.")
    max_confidence: float | None = None
    min_confidence: float | None = Field(
        default=None, description="Lowest confidence among the image's predictions."
    )
    uncertainty: float | None = Field(
        default=None,
        description="How unsure the predictions are on average, 0..1 (highest at confidence 0.5); null when none.",
    )
    pre_annotator: str | None = Field(
        default=None, description="Origin of the model or agent output on the image, e.g. 'model:yolo11n'."
    )
    classes: list[str] = Field(default_factory=list, description="Labels present, sorted.")
    updated_at: str | None = None
    open_flags: int = 0
    annotators: list[SetAnnotator] = Field(
        default_factory=list, description="People who annotated the image on their own, oldest first."
    )
    open_comments: int = Field(default=0, description="Comment threads not resolved yet.")
    agreement: float | None = Field(
        default=None, description="How far the annotators agree, 0..1; null until two of them submitted."
    )
    agreement_ai: float | None = Field(
        default=None, description="The same with the predictions counted as one more annotator."
    )
    stage: Stage = Field(
        default="new",
        description="Where the image stands: new, in_progress, submitted, in_review, rework, done.",
    )
    assignees: list[TaskHolder] = Field(default_factory=list, description="Open tasks on the image.")
    claims: list[TaskHolder] = Field(
        default_factory=list, description="Who has the image open now (a soft claim, never a lock)."
    )
    open_issues: int = Field(default=0, description="Open issues, the agents' review flags included.")
    transcription: str | None = Field(
        default=None, description="OCR: the image's transcription in reading order, joined by newlines."
    )
    columns: dict[str, ColumnValueOut] = Field(
        default_factory=dict,
        description="Values of the project's custom columns, keyed by column key.",
    )
    split: str | None = Field(
        default=None,
        description="Dataset split assigned in bulk (train, val, test...); null when unassigned.",
    )


class AnnotationSetOut(Schema):
    """One person's own annotation of one image."""

    id: int
    owner_id: int
    owner: str = Field(description="The annotator's full name.")
    initials: str | None
    status: Literal["draft", "submitted"] = Field(
        description="draft: still being worked on. submitted: done, and counted in the agreement."
    )
    objects: int
    updated_at: str
    submitted_at: str | None
    mine: bool = Field(description="The set belongs to the caller.")
    hidden: bool = Field(
        description="Blind mode keeps its objects from the caller until they submit their own set."
    )


class AnnotationSets(Schema):
    """An image's annotation sets, and what the caller may do with them."""

    sets: list[AnnotationSetOut]
    blind: bool = Field(description="Annotators see no one else's set before submitting their own.")
    can_review: bool = Field(description="The caller may merge the sets into the final annotation.")


SaveAction = Literal[
    "started",
    "draft",
    "submitted",
    "approved",
    "returned",
    "accepted",
    "edited",
    "imported",
    "merged",
    "restored",
]


class SavedAnnotation(Schema):
    """One change of an image: of its final annotation, or of a person's own set."""

    id: int
    action: SaveAction = Field(
        description="started: a set was begun. draft: saved to go on later. submitted: done, waiting or "
        "counted. approved: the image is annotated. returned: a reviewer sent it back. accepted: predictions "
        "became annotations. edited: objects were changed or deleted one by one, or many at once. imported: they "
        "came with a file. merged: a branch was merged. restored: an assistant's changes were undone."
    )
    set_id: int | None = Field(description="The annotation set saved; null for the final annotation.")
    owner: str | None = Field(description="Whose set it is; null for the final annotation.")
    user: str | None = Field(description="Who saved it; null when the account is gone.")
    initials: str | None
    agent: bool = Field(description="An assistant or a service saved it for them.")
    mine: bool
    hidden: bool = Field(description="Blind mode keeps that set from the caller.")
    objects: int
    saved_at: str


class ImageHistory(Schema):
    saves: list[SavedAnnotation] = Field(description="Newest first.")


SetStart = Literal["blank", "predictions", "final"]


class AnnotationSetCreate(Schema):
    start: SetStart = Field(
        default="blank",
        description="blank: an empty set. predictions: the image's predictions, to correct. "
        "final: a copy of the final annotation.",
    )


class AnnotationSetSave(Schema):
    annotations: list[AnnotationIn] = Field(default_factory=list)
    submit: bool = Field(
        default=False, description="Mark the set done, so it counts in the agreement; false keeps it a draft."
    )


class AnnotationSetPage(Schema):
    set: AnnotationSetOut
    annotations: list[AnnotationOut]


class CompareParticipant(Schema):
    key: str = Field(description="'set:<id>' for a person's set, 'final' or 'ai'.")
    name: str
    initials: str | None = None


class CompareObject(Schema):
    """One object as the participants drew it, matched by overlap."""

    state: Literal["agreed", "conflict", "missing"] = Field(
        description="agreed: everyone drew it with one label. conflict: the labels differ. "
        "missing: someone did not draw it."
    )
    label: str = Field(description="The label most participants gave it.")
    iou: float = Field(description="The smallest overlap between a member and the first one drawn.")
    cer: float | None = Field(
        default=None,
        description="OCR: the largest pairwise character error rate between the members' transcriptions.",
    )
    members: dict[str, AnnotationOut] = Field(description="Each participant's shape, by participant key.")
    merged: AnnotationOut = Field(description="What to keep: boxes averaged over the winning label's voters.")


class PairAgreement(Schema):
    a: str
    b: str
    f1: float


class FieldComparison(Schema):
    """How the participants' values for one field agree."""

    field: str
    type: str
    weight: float = 1.0
    values: dict[str, JsonValue] = Field(
        default_factory=dict, description="Each participant's value, by key."
    )
    agreement: float | None = Field(default=None, description="Mean pairwise score, 0..1.")


class TaskAgreement(Schema):
    task: str
    metric: str | None = None
    weight: float = 1.0
    agreement: float | None = None


class TimelineComparison(Schema):
    task: str
    kind: Literal["event", "segment"]
    values: dict[str, JsonValue] = Field(default_factory=dict)
    agreement: float | None = None
    weight: float = 1.0


class Comparison(Schema):
    """An image's annotations side by side, object by object."""

    participants: list[CompareParticipant]
    objects: list[CompareObject]
    pairwise: list[PairAgreement]
    agreement: float | None = Field(description="Mean pairwise F1 between the people; null under two.")
    agreement_ai: float | None = Field(description="The same with the predictions as one more participant.")
    fields: list[FieldComparison] = Field(
        default_factory=list, description="Field-by-field values and agreement for the item's fields."
    )
    tasks: list[TaskAgreement] = Field(
        default_factory=list, description="Per-task agreement, with each task's agreement weight."
    )


CommentKind = Literal["comment", "issue"]
# What an issue says is wrong; a reviewer's rejection files one too.
IssueCategory = Literal["wrong_class", "missing_object", "extra_object", "inaccurate_shape", "other"]


class CommentOut(Schema):
    """One remark on an image; replies carry the id of the comment that opened their thread."""

    id: int
    kind: CommentKind = Field(default="comment", description="issue: something is wrong, under a category.")
    category: IssueCategory | None = None
    image: str = Field(description="The image's filename.")
    parent_id: int | None
    author_id: int
    author: str = Field(description="The author's full name.")
    initials: str | None
    body: str
    x: float | None = Field(
        description="Where on the image it is pinned, in pixels; null for the whole image."
    )
    y: float | None
    mentions: list[str] = Field(description="Usernames the comment names with @username.")
    created_at: str
    updated_at: str | None
    resolved: bool
    mine: bool


class CommentCreate(Schema):
    body: str = Field(min_length=1, max_length=10_000, description="Plain text; @username names a member.")
    parent_id: int | None = Field(default=None, description="Reply in this comment's thread.")
    x: float | None = None
    y: float | None = None
    kind: CommentKind = "comment"
    category: IssueCategory | None = Field(
        default=None, description="An issue's category; 'other' if left out."
    )


class CommentPatch(Schema):
    body: str | None = Field(default=None, min_length=1, max_length=10_000)
    resolved: bool | None = Field(default=None, description="Resolve or reopen the thread.")


class AnnotatorSettings(Schema):
    """How several people annotating the same image work together, per project."""

    blind: bool = Field(
        default=True, description="Annotators see no one else's set of an image before submitting their own."
    )


class WorkflowSettings(Schema):
    """How a shared project's work is handed out, reviewed and sent back, per project."""

    overlap: int = Field(
        default=1,
        ge=1,
        le=10,
        description="People who annotate each image, each on their own pass; more than one needs a "
        "project type that compares passes.",
    )
    review: Literal["off", "all", "sample"] = Field(
        default="off",
        description="off: a submitted image is done. all: every one waits for a reviewer. sample: "
        "review_sample percent of them do. Several passes always wait for a reviewer to merge them.",
    )
    review_sample: int = Field(
        default=20, ge=1, le=100, description="Percent of images reviewed, with 'sample'."
    )
    self_review: bool = Field(default=False, description="A reviewer may review their own work.")
    skip: SkipRouting = Field(
        default="requeue",
        description="requeue: a skipped image comes back at the end of the person's queue. others: it "
        "goes to someone else. ignore: it leaves every queue.",
    )
    skip_comment: bool = Field(default=False, description="Skipping needs a reason.")
    reject: RejectRouting = Field(
        default="same",
        description="Where a rejected image goes: back to whoever submitted it (same), to someone "
        "else (others), or to no queue, for the reviewer to fix (none).",
    )
    task_limit: int | None = Field(
        default=None, ge=1, le=1_000_000, description="Images one person may submit in the project."
    )


class GridView(Schema):
    """How one person lays out one project's image browser. Saving one keeps the fields left out."""

    columns: list[str] = Field(
        default_factory=list, max_length=40, description="Shown columns, in order; empty means the default."
    )
    per_row: int | None = Field(
        default=None, ge=2, le=12, description="Cards per row; null follows the thumbnail-size preference."
    )
    filter: JsonValue | None = Field(
        default=None, description="The saved structured filter tree (same shape as the filter= parameter)."
    )
    sort: str | None = Field(
        default=None, description="The saved sort order (updated, -confidence, col:<key>...)"
    )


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


class AssignmentCreate(Schema):
    """Hand images to people, or back to the pool."""

    images: list[str] = Field(min_length=1, max_length=10_000, description="Filenames.")
    to: list[str] = Field(
        default_factory=list,
        max_length=200,
        description="Usernames. Empty: back to the pool, where anyone may take them.",
    )
    kind: QueueKind = Field(default="annotate", description="To annotate, or to review.")
    split: bool = Field(
        default=False,
        description="Share the images evenly among the people, instead of giving each all of them.",
    )


class AssignmentResult(Schema):
    images: int = Field(description="Images assigned, or returned to the pool.")
    tasks: int = Field(description="Tasks opened: one per image and person.")


class QueueOut(Schema):
    """Your queue in a project."""

    kind: QueueKind
    remaining: int = Field(description="Images the queue would hand you, the one you have open included.")
    assigned: int = Field(description="Of those, assigned to you by name.")
    submitted: int = Field(description="Images you submitted in this project.")
    task_limit: int | None
    limit_reached: bool


class ImageTask(Schema):
    """One image in the team's workflow, as the caller sees it."""

    image: str
    stage: Stage
    submitted_by: str | None = Field(description="Who submitted it last.")
    assignees: list[TaskHolder]
    claims: list[TaskHolder] = Field(description="Who has it open now, the caller included.")
    can_review: bool = Field(description="The caller may accept or reject it now.")


class NextTask(Schema):
    """The next image of your queue, claimed for you; null when the queue is empty or you reached the limit."""

    image: ImageTask | None
    queue: QueueOut


class SkipRequest(Schema):
    reason: str = Field(default="", max_length=2000, description="Why: posted as a comment on the image.")
    kind: QueueKind = Field(default="annotate", description="The queue to skip it in.")


class ReviewDecision(Schema):
    decision: Literal["accept", "reject"]
    comment: str = Field(
        default="", max_length=10_000, description="Required to reject: filed as an issue on the image."
    )
    category: IssueCategory | None = Field(default=None, description="The rejection's issue category.")
    assignee: str | None = Field(
        default=None, description="Rejecting: give the rework to this username instead of the project's rule."
    )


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
    mode: Literal["zero-shot", "custom-model", "clip", "ocr"] = "zero-shot"
    engine: str = Field(
        default="auto",
        description="OCR mode only: 'auto' (RapidOCR when installed), 'rapidocr', 'doctr' or 'tesseract'.",
    )
    languages: list[str] | None = Field(
        default=None, description="OCR mode only: BCP-47 language codes; the task's default when omitted."
    )
    granularity: Granularity = Field(default="line", description="OCR mode only: word, line or block.")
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
    task: str | None = Field(
        default=None,
        max_length=64,
        description="The task to fill (its key); the project's first when omitted.",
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
    run_id: str | None = Field(default=None, description="Only predictions from this run.")
    dry_run: bool = Field(default=False, description="Report what would be accepted and change nothing.")


class AnnotationScope(Schema):
    """Which annotations a bulk change applies to. Filters combine with AND;
    with none, every annotation of ``kind`` in the project matches."""

    images: list[str] | None = Field(default=None, description="Only on these files.")
    annotation_ids: list[int] | None = Field(default=None, description="Only these ids.")
    classes: list[str] | None = Field(default=None, description="Only these classes.")
    origin: str | None = Field(default=None, description="Only this origin; '*' is a wildcard.")
    run_id: str | None = Field(default=None, description="Only predictions of this run.")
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


class JobCounts(Schema):
    done: int = Field(ge=0)
    total: int = Field(ge=0)
    items: str | None = Field(default=None, description="What is counted: 'images', 'frames'.")


class JobStatus(Schema):
    id: str
    kind: str
    target: str | None = Field(
        default=None,
        description="What the job works on, e.g. 'preannotate:<project>'; one live job per target.",
    )
    state: Literal["pending", "running", "completed", "failed", "cancelled"]
    progress: float = Field(ge=0.0, le=100.0)
    detail: str | None = Field(
        default=None, description="What it is doing, or why it failed, in words to show."
    )
    result: dict[str, JsonValue] | None = Field(
        default=None,
        description="What the finished job reported: counters and identifiers, e.g. "
        "{'processed': 12, 'by_class': {'car': 30}} or a bulk action's counts and export link.",
    )
    request_id: str | None = Field(default=None, description="The request that started the job.")
    started_at: float | None = Field(default=None, description="When a worker started it, in Unix seconds.")
    eta_s: float | None = Field(default=None, description="Seconds left at the pace so far, while it runs.")
    counts: JobCounts | None = None
    error_code: str | None = Field(
        default=None, description="Why it failed: an error code such as 'cuda_oom' or 'internal_error'."
    )
    incident: str | None = Field(
        default=None,
        description="The incident an unexpected failure was filed under, for the administrator.",
    )


class BackendInfo(Schema):
    name: str
    available: bool
    description: str
    missing: list[str] = Field(default_factory=list)


class OcrEngineInfo(Schema):
    """One local OCR engine: its licence, runtime and whether it can run here."""

    name: str
    label: str
    licence: str
    runtime: str
    description: str
    available: bool
    missing: list[str] = Field(default_factory=list)
    default: bool = False


class ModelCatalog(Schema):
    segmenters: list[BackendInfo]
    detectors: dict[str, list[str]] = Field(
        description="Published weights per task: detect, segment, obb, classify, semantic.",
    )
    open_vocabulary: list[str] = Field(
        default_factory=list,
        description="Zero-shot detectors addressed by name rather than a weight file.",
    )
    ocr: list[OcrEngineInfo] = Field(
        default_factory=list, description="Local OCR engines, default first: RapidOCR, docTR, Tesseract."
    )
    device: str = Field(description="Resolved device and precision for this host.")


class OcrRegionIn(Schema):
    """The part of an image to read: a box, a rotated box or a polygon in pixels."""

    bbox: list[float] | None = Field(default=None, description="[x, y, width, height] in pixels.")
    rotation: float = 0.0
    polygon: list[float] | None = Field(default=None, description="Flat [x0, y0, x1, y1, ...] in pixels.")


class OcrRequest(Schema):
    region: OcrRegionIn | None = Field(
        default=None, description="Read only this region; omit to find and read every region on the image."
    )
    engine: str = Field(default="auto", description="'auto', 'rapidocr', 'doctr' or 'tesseract'.")
    languages: list[str] | None = Field(
        default=None, description="BCP-47 codes; the task's default when omitted."
    )
    granularity: Granularity = "line"
    task: str | None = Field(default=None, max_length=64)


class OcrRegionOut(Schema):
    """One region the OCR engine read."""

    bbox: list[float] = Field(description="[x, y, width, height] in pixels.")
    polygon: list[float] = Field(description="Flat [x0, y0, x1, y1, ...] corners in pixels.")
    rotation: float = 0.0
    text: str
    confidence: Confidence | None = None
    text_meta: TextMeta


class OcrResult(Schema):
    """What one synchronous OCR read found."""

    image: str
    engine: str
    text: str = Field(description="All regions joined in reading order.")
    regions: list[OcrRegionOut]


class ReadingOrderRequest(Schema):
    annotation_ids: list[int] = Field(
        min_length=1, description="Annotation ids in reading order: the first is read first."
    )
    task: str | None = Field(default=None, max_length=64)


class ReadingOrderResult(Schema):
    image: str
    order: list[int] = Field(description="Annotation ids in their new reading order.")
    updated: int


class TextMatch(Schema):
    """One text region matched by a search."""

    image: str
    image_id: int
    annotation_id: int
    text: str
    label: str
    reading_order: int | None = None
    confidence: float | None = None
    origin: str | None = None
    task_id: int | None = None
    is_prediction: bool = False


class TextSearch(Schema):
    """Full-text search across a project's transcriptions."""

    q: str
    total: int
    matches: list[TextMatch]


# ----------------------------------------------------------------- operations


class ExportRequest(Schema):
    format: str | None = Field(
        default=None,
        description="Every task's format; or 'VISIOFIRM_JSONL' / 'VISIOFIRM_PARQUET' for every task in one file.",
    )
    tasks: dict[str, str] | None = Field(
        default=None,
        description="Task key to format, for the tasks to export; omit for every task, in ``format``.",
    )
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

    @model_validator(mode="after")
    def _some_format(self) -> Self:
        if self.format is None and not self.tasks:
            raise ValueError("Name a format, or a format per task")
        return self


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
    pending_names: dict[str, str] = Field(
        default_factory=dict, description="file_id to filename, for the files whose sender gave it."
    )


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


class IgnoredAnnotationFile(Schema):
    """An annotation file that was skipped, wholly or in part, and why."""

    filename: str
    reason: str = Field(description="Why the file or its entries were skipped, in words a person can read.")
    skipped: int = Field(
        default=0, ge=0, description="Annotation entries skipped; 0 when the whole file was ignored."
    )
    total: int = Field(
        default=0, ge=0, description="Annotation entries the file held; 0 when it could not be read."
    )


class AnnotationSummary(Schema):
    """What an upload's annotation files contain, before committing to import."""

    coco_files: list[str] = Field(default_factory=list)
    yolo_files: list[str] = Field(default_factory=list)
    annotated_images: int = 0
    class_mapping: dict[str, str | None] = Field(default_factory=dict)
    ignored_files: list[IgnoredAnnotationFile] = Field(
        default_factory=list,
        description="Annotation files ignored or partly skipped, with the reason and entry count per file.",
    )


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
    shortcuts: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Your own keys for the editors' actions, by action id: the ones you changed, replacing "
        "that set. GET /me/shortcuts lists every action, its keys and its default.",
    )


class ShortcutAction(Schema):
    """One action of the editors, and the keys that run it for you."""

    id: str
    label: str
    group: str
    editors: list[Literal["image", "video"]]
    types: list[str] = Field(description="The annotation types whose tasks have it; empty for all.")
    not_types: list[str] = Field(description="The annotation types that do not.")
    keys: list[str] = Field(description="What runs it for you, e.g. ['ctrl+shift+z']; empty for no key.")
    default_keys: list[str]
    edits: bool = Field(description="It changes annotations, so it is off on a read-only image.")
    needs: str = Field(description="What has to be there first, when it cannot run.")
    help: str = Field(description="Actions with the same text share a row of the shortcuts card.")
    gesture: str = Field(description="A mouse gesture or a family of keys, which cannot be changed.")


class ShortcutWarning(Schema):
    """One of your keys that a class of a project also has: there, the class wins."""

    action: str
    key: str
    project: str
    class_name: str
    message: str


class Shortcuts(Schema):
    groups: list[str] = Field(description="The order the groups are shown in.")
    actions: list[ShortcutAction]
    custom: dict[str, list[str]] = Field(description="Only the actions you gave other keys.")
    warnings: list[ShortcutWarning] = Field(default_factory=list)


class ShortcutsReplace(Schema):
    shortcuts: dict[str, list[str]] = Field(
        description="Every key of your own, by action id; an action left out has its default. {} resets them all."
    )


class ShortcutsPatch(Schema):
    shortcuts: dict[str, list[str] | None] = Field(
        description="The actions to change, by id: their keys, [] for none, or null for the default."
    )


class DeviceInfo(Schema):
    device: str = Field(description="Resolved device and precision for this host.")
    cuda_available: bool
    inference_installed: bool


# ----------------------------------------------------------------- tracking


class TrackingOptions(Schema):
    """What this host can track with, so a client offers only what will run."""

    methods: list[Literal["cv2", "interpolate", "sam2", "flow", "pose"]]
    opencv_trackers: list[str] = Field(description="OpenCV trackers in the installed cv2 build.")
    sam_models: list[str] = Field(description="SAM 2.1 checkpoints for method 'sam2'.")
    cuda_available: bool


class TrackRequest(Schema):
    method: Literal["cv2", "interpolate", "sam2", "flow", "pose"] = "cv2"
    kind: Literal["shape", "keypoints"] = Field(
        default="shape", description="keypoints: track skeleton joints instead of boxes."
    )
    tracker_type: Literal["csrt", "kcf", "mil", "boosting", "medianflow", "tld", "mosse"] = "csrt"
    start_frame: int = Field(ge=0)
    end_frame: int = Field(ge=0)
    annotations: list[AnnotationIn] = Field(min_length=1)
    use_keyframes: bool = False
    output_type: Literal["bbox", "mask"] = "bbox"
    sam_model: str = Field(
        default="facebook/sam2.1-hiera-tiny", description="A SAM 2 / 2.1 checkpoint VisioFirm knows."
    )
    pose_model: str = Field(
        default="yolo26n-pose.pt", description="A YOLO-pose weight for method 'pose' (needs [ultralytics])."
    )
    device: DevicePreference = "auto"
    bbox_padding_px: int = Field(default=0, ge=0)


# ------------------------------------------------------------------ video tracks


class TrackCreate(Schema):
    """A new persistent track on a video."""

    label: str = Field(min_length=1, max_length=255)
    attributes: dict[str, JsonValue] | None = Field(
        default=None, description="Per-track attribute values (scope: track)."
    )


class TrackUpdate(Schema):
    """What to change on a track; anything omitted is kept."""

    label: str | None = Field(default=None, min_length=1, max_length=255)
    attributes: dict[str, JsonValue] | None = None


class TrackOut(Schema):
    id: int
    video_id: int
    label: str
    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    created_by: int | None = None
    created_at: str | None = None


class TrackAttributeSet(Schema):
    """Set one attribute on a track: the whole track, this frame, until the next change, or to the end."""

    key: str
    value: JsonValue = None
    from_frame: int | None = Field(default=None, ge=0)
    until: Literal["next", "end", "frame"] = "next"


class TrackAttributeOut(Schema):
    track_id: int
    key: str
    value: JsonValue = None
    scope: Literal["track", "frame"]
    from_frame: int | None = None
    until: Literal["next", "end", "frame"] | None = None
    frames: list[int] = Field(default_factory=list)
    updated: int = 0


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
        default_factory=list,
        description="Uploaded files that were not imported, or not whole, with the reason.",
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
    role: Literal["owner", "editor", "viewer"] | None = Field(
        default=None, description="Left out, a member keeps their role and someone new joins as an editor."
    )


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
    guide: str = Field(max_length=200_000)


class GuideOut(Schema):
    """The labelling guide, and whether you have read this version of it."""

    guide: str
    version: int | None = Field(
        default=None, description="Counts the guide's changes; null before the first."
    )
    updated_at: str | None = None
    updated_by: str | None = None
    acknowledged: bool = False
    acknowledged_at: str | None = None
    acknowledged_version: int | None = Field(
        default=None, description="The latest version you read; older than `version` when it changed since."
    )


class GuideAck(Schema):
    version: int | None = Field(
        default=None,
        description="The version you read; refused (409) when the guide changed since. Omit for the latest.",
    )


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
    open_incidents: int = Field(description="Unexpected errors waiting for an administrator (Incidents).")


class UsageDay(Schema):
    day: str = Field(description="YYYY-MM-DD, in the report's time zone.")
    people: int = Field(description="Images or frames a person finished (marked reviewed) that day.")
    accepted: int = Field(description="Model and agent predictions accepted that day.")
    rejected: int = Field(default=0, description="Model and agent predictions discarded that day.")
    seconds: float = Field(default=0.0, description="Active annotation seconds reported that day.")
    accuracy: float | None = Field(
        default=None, description="Accepted / (accepted + rejected) that day; null without decisions."
    )


class OrgUsage(Schema):
    org: str
    name: str
    people: int
    accepted: int
    rejected: int = 0
    seconds: float = 0.0
    accuracy: float | None = None


class Usage(Schema):
    days: int
    tz: str = Field(default="UTC", description="The time zone the days are in.")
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


class SignupSettings(Schema):
    mode: SignupMode = Field(
        description="open: anyone may sign up; invite: only with an invitation; closed: nobody."
    )
    require_two_factor: bool = Field(
        description="Everyone must set up two-step sign-in before using the app, from a browser, "
        "an API key or a token; service accounts are exempt.",
    )


class SignupIn(Schema):
    mode: SignupMode
    require_two_factor: bool | None = Field(
        default=None, description="Whether two-step sign-in is required; left out, that stays as it is."
    )


class AdminSettings(Schema):
    agents_enabled: bool
    agents_may_administer: bool = Field(
        description="Whether MCP agents and the assistant may use administrator tools."
    )
    install_admins: list[int]
    signup: SignupSettings


class AdminTokenIn(Schema):
    name: str = Field(min_length=1, max_length=120)
    expires_in_days: int | None = Field(default=90, ge=1, le=365)


class AdminToken(TokenOut):
    owner: str


# Each workstream's models live in their own module; re-exported here.
from visiofirm.schemas_agent import *  # noqa: E402,F403
from visiofirm.schemas_analytics import *  # noqa: E402,F403
from visiofirm.schemas_batch import *  # noqa: E402,F403
from visiofirm.schemas_incidents import *  # noqa: E402,F403
from visiofirm.schemas_runs import *  # noqa: E402,F403
from visiofirm.schemas_schema import *  # noqa: E402,F403
from visiofirm.schemas_webhooks import *  # noqa: E402,F403
