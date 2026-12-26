"""The six annotation types VisioFirm has always had, as registry types.

Each is an adapter over code that already existed: the checks a project's
setup type used to make when an annotation arrived, the overlap that compares
two passes. Nothing here changes what any of them does; it only lets a project
ask its task's type instead of its preset.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from visiofirm.annotypes.agreement import iou
from visiofirm.annotypes.base import Agreement, NoOptions, Scope, TaskExporter
from visiofirm.annotypes.formats import exporters_of
from visiofirm.annotypes.keypoints import KEYPOINTS_TYPE
from visiofirm.annotypes.point import POINT_TYPE
from visiofirm.annotypes.polyline import POLYLINE_TYPE
from visiofirm.domain import Annotation, AnnotationKind, BBox, Media, Polygon
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.annotations import Box3DIn, MaskIn

if TYPE_CHECKING:
    from visiofirm.schemas.annotations import AnnotationIn

_IMAGE: frozenset[Media] = frozenset({"image"})
_IMAGE_VIDEO: frozenset[Media] = frozenset({"image", "video"})


# ------------------------------------------------------------------ geometry
class BoxGeometry(BaseModel):
    bbox: tuple[float, float, float, float] = Field(description="[x, y, width, height] in pixels.")


class RotatedBoxGeometry(BoxGeometry):
    rotation: float = Field(description="Degrees, clockwise about the box's centre.")


class PolygonGeometry(BaseModel):
    points: list[float] = Field(description="Flat [x0, y0, x1, y1, ...] in pixels, at least three points.")


class ClassGeometry(BaseModel):
    """An image's class has no geometry: the label is the answer."""


class MaskGeometry(MaskIn):
    bbox: tuple[float, float, float, float] | None = Field(default=None, description="The pixels' bounds.")


class Box3DGeometry(BaseModel):
    box3d: Box3DIn
    bbox: tuple[float, float, float, float] | None = Field(
        default=None, description="Its footprint on the photograph, when it was drawn on one."
    )


def _xywh(box: BBox | None) -> tuple[float, float, float, float] | None:
    return box.xywh if box is not None else None


def builtin_geometry(annotation: Annotation) -> BaseModel:
    """A built-in annotation's geometry, by the kind it was stored as.

    By kind rather than by task: a polygon task also keeps the plain boxes a
    client sent it, as it always has, and those read back as boxes.
    """
    if annotation.kind is AnnotationKind.POLYGON and annotation.polygon is not None:
        return PolygonGeometry(points=list(annotation.polygon.points))
    if annotation.kind is AnnotationKind.OBBOX and annotation.box is not None:
        return RotatedBoxGeometry(bbox=annotation.box.xywh, rotation=annotation.rotation)
    if annotation.kind is AnnotationKind.RECT and annotation.box is not None:
        return BoxGeometry(bbox=annotation.box.xywh)
    if annotation.kind is AnnotationKind.MASK and annotation.mask is not None:
        return MaskGeometry(**MaskIn.from_domain(annotation.mask).model_dump(), bbox=_xywh(annotation.box))
    if annotation.kind is AnnotationKind.BOX3D and annotation.box3d is not None:
        return Box3DGeometry(box3d=Box3DIn.from_domain(annotation.box3d), bbox=_xywh(annotation.box))
    return ClassGeometry()


_OVERLAP = Agreement("iou", iou)


# ------------------------------------------------------------------ types
class _BuiltinType:
    """What the built-in types share: no per-task options, storage in the old columns."""

    version = 1
    config: type[BaseModel] = NoOptions
    scope: Scope = "object"
    importers: frozenset[str] = frozenset()
    preannotators: Sequence[str] = ()
    interpolates = False
    # Beside other tasks on the same images. Semantic masks join
    # once the mask editor is task-aware; 3D boxes after them.
    shares: frozenset[Media] = _IMAGE
    agreement: Agreement | None = None
    exporters: Mapping[str, TaskExporter] = {}

    def geometry_of(self, annotation: Annotation) -> BaseModel:
        return builtin_geometry(annotation)

    def extent(self, annotation: Annotation) -> BBox | None:
        return annotation.bounds

    def from_import(
        self, label: str, *, box: BBox | None, polygon: Sequence[float] | None, rotation: float
    ) -> Annotation | None:
        return None


class _Shape(_BuiltinType):
    """Boxes, rotated boxes and polygons: each keeps the other's shape when that is all a client sends."""

    kind: AnnotationKind
    rotated = False

    def from_payload(self, item: AnnotationIn, media: Media) -> Annotation:
        polygon = item.polygon()
        box = BBox.from_sequence(item.bbox) if item.bbox else None
        if self.kind is AnnotationKind.POLYGON and polygon is not None:
            kind = AnnotationKind.POLYGON
        elif box is not None:
            kind = self.kind if self.kind is not AnnotationKind.POLYGON else AnnotationKind.RECT
        elif polygon is not None:
            kind, box = AnnotationKind.POLYGON, None
        else:
            kind = self.kind
        return Annotation(
            label=item.label,
            kind=kind,
            box=box if kind in (AnnotationKind.RECT, AnnotationKind.OBBOX) else None,
            polygon=polygon if kind is AnnotationKind.POLYGON else None,
            rotation=item.rotation if self.rotated else 0.0,
            confidence=item.confidence,
            origin=item.origin if item.confidence is not None else None,
        )


class BoxType(_Shape):
    key = "box"
    exporters: Mapping[str, TaskExporter] = exporters_of("box")
    label = "Box"
    icon = "square"
    media: frozenset[Media] = _IMAGE_VIDEO
    # Video projects may mix one shape task with timeline events and segments.
    shares: frozenset[Media] = frozenset({"image", "video"})
    kind = AnnotationKind.RECT
    geometry: type[BaseModel] = BoxGeometry
    agreement: Agreement | None = _OVERLAP
    importers = frozenset({"COCO", "YOLO", "CVAT_XML", "LABEL_STUDIO", "LABELME"})
    preannotators: Sequence[str] = ("detector", "segmenter")
    interpolates = True

    def from_import(
        self, label: str, *, box: BBox | None, polygon: Sequence[float] | None, rotation: float
    ) -> Annotation | None:
        return Annotation(label=label, kind=self.kind, box=box) if box is not None else None


class RotatedBoxType(BoxType):
    key = "obb"
    exporters: Mapping[str, TaskExporter] = exporters_of("obb")
    label = "Rotated box"
    icon = "square-rotated"
    media: frozenset[Media] = _IMAGE_VIDEO
    shares: frozenset[Media] = _IMAGE
    kind = AnnotationKind.OBBOX
    geometry: type[BaseModel] = RotatedBoxGeometry
    rotated = True
    importers = frozenset({"YOLO", "DOTA", "CVAT_XML", "LABEL_STUDIO"})
    preannotators: Sequence[str] = ("detector",)
    interpolates = False

    def from_import(
        self, label: str, *, box: BBox | None, polygon: Sequence[float] | None, rotation: float
    ) -> Annotation | None:
        return (
            Annotation(label=label, kind=self.kind, box=box, rotation=rotation) if box is not None else None
        )


class PolygonType(_Shape):
    key = "polygon"
    exporters: Mapping[str, TaskExporter] = exporters_of("polygon")
    label = "Polygon"
    icon = "polygon"
    media: frozenset[Media] = _IMAGE_VIDEO
    shares: frozenset[Media] = frozenset({"image", "video"})
    kind = AnnotationKind.POLYGON
    geometry: type[BaseModel] = PolygonGeometry
    agreement: Agreement | None = _OVERLAP
    importers = frozenset({"COCO", "YOLO", "CVAT_XML", "LABEL_STUDIO", "LABELME"})
    preannotators: Sequence[str] = ("segmenter",)
    interpolates = True

    def from_import(
        self, label: str, *, box: BBox | None, polygon: Sequence[float] | None, rotation: float
    ) -> Annotation | None:
        if polygon is None:
            return None
        return Annotation(label=label, kind=self.kind, polygon=Polygon.from_flat(polygon).enclosing(label))


class ClassificationType(_BuiltinType):
    key = "classification"
    exporters: Mapping[str, TaskExporter] = exporters_of("classification")
    label = "Image classification"
    icon = "tag"
    media: frozenset[Media] = _IMAGE
    scope: Scope = "item"
    kind = AnnotationKind.CLASSIFICATION
    geometry: type[BaseModel] = ClassGeometry
    # An image's class always "overlaps" itself: passes agree when the labels do.
    agreement: Agreement | None = _OVERLAP
    importers = frozenset({"LABEL_STUDIO"})
    preannotators: Sequence[str] = ("classifier",)

    def from_payload(self, item: AnnotationIn, media: Media) -> Annotation:
        return Annotation(
            label=item.label,
            kind=self.kind,
            confidence=item.confidence,
            origin=item.origin if item.confidence is not None else None,
        )


class MaskType(_BuiltinType):
    """A class for every pixel. Its own project in 2.0: the mask editor is not task-aware yet."""

    shares: frozenset[Media] = frozenset()
    key = "mask"
    exporters: Mapping[str, TaskExporter] = exporters_of("mask")
    label = "Semantic mask"
    icon = "brush"
    media: frozenset[Media] = _IMAGE
    kind = AnnotationKind.MASK
    geometry: type[BaseModel] = MaskGeometry
    importers = frozenset({"COCO", "MASK"})
    preannotators: Sequence[str] = ("semantic",)

    def from_payload(self, item: AnnotationIn, media: Media) -> Annotation:
        if item.mask is None:
            raise ValidationFailed("A semantic segmentation project needs a mask", label=item.label)
        # The bounds the editor sends ride along; without them they are worked out.
        mask = item.mask.to_domain()
        return Annotation(
            label=item.label,
            kind=self.kind,
            box=BBox.from_sequence(item.bbox) if item.bbox else mask.bbox,
            mask=mask,
            confidence=item.confidence,
            origin=item.origin if item.confidence is not None else None,
        )


class Box3DType(_BuiltinType):
    """An oriented 3D box: lifted from a photograph, or drawn in a 3D scene."""

    shares: frozenset[Media] = frozenset()
    key = "box3d"
    exporters: Mapping[str, TaskExporter] = exporters_of("box3d")
    label = "3D box"
    icon = "cube"
    media: frozenset[Media] = frozenset({"image", "scene"})
    kind = AnnotationKind.BOX3D
    geometry: type[BaseModel] = Box3DGeometry
    preannotators: Sequence[str] = ("segmenter",)

    def from_payload(self, item: AnnotationIn, media: Media) -> Annotation:
        if item.box3d is None:
            raise ValidationFailed("A 3D project needs a 3D box", label=item.label)
        if media == "image" and item.box3d.cz <= 0:
            # Lifted from a photograph, a box behind the camera cannot be seen.
            raise ValidationFailed("3D box must be in front of the camera", cz=item.box3d.cz)
        # The 2D box rides along when the client sends one: it is the
        # footprint the editor drew on the image, and the exporters want it.
        return Annotation(
            label=item.label,
            kind=self.kind,
            box=BBox.from_sequence(item.bbox) if item.bbox else None,
            box3d=item.box3d.to_domain(),
            confidence=item.confidence,
        )


BUILTIN_TYPES = (
    BoxType(),
    RotatedBoxType(),
    PolygonType(),
    ClassificationType(),
    MaskType(),
    Box3DType(),
    KEYPOINTS_TYPE,
    POLYLINE_TYPE,
    POINT_TYPE,
)
