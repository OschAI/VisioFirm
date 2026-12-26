"""Wire contracts for annotations: the shapes a client sends and the API returns, and bulk changes to them.

:class:`AnnotationIn` is deliberately permissive.  The existing front-end sends
a label under three different keys and geometry in four different shapes
depending on the tool in use; accepting all of them here keeps the browser code
working unchanged while everything behind this layer deals in one normalised
:class:`~visiofirm.domain.Annotation`.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Annotated, Literal, Self

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, JsonValue, model_validator

from visiofirm.annotypes import ProjectTask
from visiofirm.core.fields import dump_values, load_values
from visiofirm.domain import Annotation, Box3D, Mask, Media, Polygon, Stage
from visiofirm.schemas.base import Confidence, Kept, Schema
from visiofirm.schemas.names import ClassLabel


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

    model_config = ConfigDict(extra="ignore", populate_by_name=True, str_min_length=0)

    label: ClassLabel = Field(validation_alias=AliasChoices("label", "category_name", "class_name"))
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
        description="Provenance of a suggestion sent with a confidence, e.g. 'tracker:csrt'.",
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
        description="Model run this suggestion belongs to, when keeping its provenance.",
    )

    @model_validator(mode="after")
    def _coalesce_box(self) -> Self:
        x, y, width, height = self.x, self.y, self.width, self.height
        if self.bbox is None and x is not None and y is not None and width is not None and height is not None:
            self.bbox = [x, y, width, height]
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
        description="Model run that wrote this suggestion (and kept on accepted annotations).",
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


class AnnotationPatch(BaseModel):
    """Fields to change on one annotation; anything omitted is kept."""

    model_config = ConfigDict(extra="forbid", str_min_length=0)

    label: Kept[ClassLabel] = None
    bbox: list[float] | None = Field(default=None, description="[x, y, width, height] in pixels.")
    rotation: Kept[float] = None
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


class SaveOptions(Schema):
    mark_reviewed: bool = True
    draft: bool = Field(
        default=False,
        description="Keep work in progress without accepting anything: items sent with a "
        "confidence stay suggestions, and the image is not marked reviewed. "
        "Without it, a save is an approval and every item becomes the annotator's.",
    )


class AnnotationSave(SaveOptions):
    annotations: list[AnnotationIn] = Field(default_factory=list)


class ImageAnnotationSave(AnnotationSave):
    stage: Stage | None = Field(
        default=None,
        description="With an approval, the stage the image was at when the person approved it. One that "
        "was submitted since stays waiting for review; without this, a reviewer's approval accepts it.",
    )


class AnnotationPage(Schema):
    annotations: list[AnnotationOut]
    predictions: list[AnnotationOut]
    reviewed: bool
    etag: str | None = Field(default=None, description="Send as If-Match to refuse a write on stale data.")
    ref: str = "main"


class AnnotationScope(Schema):
    """Which annotations a bulk change applies to. Filters combine with AND;
    with none, every annotation of ``kind`` in the project matches."""

    images: list[str] | None = Field(default=None, description="Only on these files.")
    annotation_ids: list[int] | None = Field(default=None, description="Only these ids.")
    classes: list[str] | None = Field(default=None, description="Only these classes.")
    origin: str | None = Field(default=None, description="Only this origin; '*' is a wildcard.")
    run_id: str | None = Field(default=None, description="Only suggestions of this run.")
    kind: Literal["predictions", "annotations", "all"] = Field(
        default="all",
        description="predictions (suggestions nobody accepted yet), annotations (accepted) or all.",
    )
    dry_run: bool = Field(default=False, description="Report what would change and change nothing.")


class RelabelRequest(AnnotationScope):
    to: ClassLabel = Field(min_length=1, description="The class to give them; must exist in the project.")


class BulkChange(Schema):
    changed: int = 0
    dry_run: bool = False
    would_change: int | None = None
    by_class: dict[str, int] = Field(default_factory=dict, description="Matching annotations per class.")
    images: list[str] = Field(default_factory=list, description="Files they are on.")


class SaveResult(Schema):
    saved: int = Field(description="Annotations written.")
    etag: str | None = None


class FrameAnnotations(Schema):
    """One frame's annotations, split by who made them."""

    annotations: list[AnnotationOut] = Field(default_factory=list)
    predictions: list[AnnotationOut] = Field(default_factory=list)
    etag: str | None = Field(
        default=None, description="Send as If-Match to refuse a save of the frame on stale data."
    )
