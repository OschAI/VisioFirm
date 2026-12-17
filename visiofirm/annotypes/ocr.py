"""The ``text_region`` annotation type: a box, rotated box or polygon carrying a transcription.

Text regions use the built-in geometry columns and kinds (``rect``, ``obbox``,
``polygon``) so the canvas draws and edits them like any other shape; what
makes them text is the dedicated ``text``, ``reading_order`` and ``text_meta``
columns. A task's options hold the project's default language, script,
legibility and granularity.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from io import BytesIO
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from visiofirm.annotypes.base import Agreement, ExportJob, TaskExporter
from visiofirm.domain import Annotation, AnnotationKind, BBox, Media, Polygon
from visiofirm.errors import ValidationFailed

if TYPE_CHECKING:  # pragma: no cover
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.schemas import AnnotationIn
    from visiofirm.utils.export_utils import Splits

_IMAGE: frozenset[Media] = frozenset({"image"})

LANGUAGE_PATTERN = r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$"
Script = Literal["printed", "handwritten"]
Legibility = Literal["legible", "partly", "illegible"]
Granularity = Literal["word", "line", "block"]


class TextRegionGeometry(BaseModel):
    """A text region's shape on the image: a box (optionally rotated) or a polygon."""

    bbox: tuple[float, float, float, float] | None = Field(
        default=None, description="[x, y, width, height] in pixels."
    )
    rotation: float = Field(default=0.0, description="Degrees, clockwise about the box's centre.")
    points: list[float] | None = Field(
        default=None, description="Flat [x0, y0, x1, y1, ...] polygon in pixels."
    )

    @model_validator(mode="after")
    def _shape(self) -> TextRegionGeometry:
        if self.bbox is None and (self.points is None or len(self.points) < 6):
            raise ValueError("A text region needs a bbox or a polygon")
        return self


class TextRegionConfig(BaseModel):
    """Per-task options: the defaults a new text region takes."""

    model_config = ConfigDict(extra="forbid")

    language: str = Field(
        default="en", pattern=LANGUAGE_PATTERN, description="Default language of the task's text, BCP-47."
    )
    script: Script = Field(default="printed", description="Default script: printed or handwritten.")
    legibility: Legibility = Field(default="legible", description="Default legibility.")
    granularity: Granularity = Field(default="line", description="Default granularity: word, line or block.")


def default_meta(config: str | Mapping[str, object] | None = None) -> dict[str, object]:
    """A text region's metadata, with the task's defaults filled in."""
    try:
        parsed = json.loads(config) if isinstance(config, str) else dict(config or {})
        options = TextRegionConfig.model_validate(parsed)
    except Exception:  # noqa: BLE001 - a broken config falls back to the defaults
        options = TextRegionConfig()
    return options.model_dump()


def _shape_of(
    item: AnnotationIn,
) -> tuple[AnnotationKind, BBox | None, Polygon | None, float]:
    box = BBox.from_sequence(item.bbox) if item.bbox else None
    polygon = item.polygon()
    rotation = float(item.rotation or 0.0)
    if item.geometry is not None:
        raw_bbox = item.geometry.get("bbox")
        if isinstance(raw_bbox, list) and len(raw_bbox) == 4:
            box = BBox.from_sequence([float(v) for v in raw_bbox])
        raw_points = item.geometry.get("points")
        if polygon is None and isinstance(raw_points, list) and len(raw_points) >= 6:
            polygon = Polygon.from_flat([float(v) for v in raw_points])
        raw_rotation = item.geometry.get("rotation")
        if raw_rotation is not None:
            rotation = float(raw_rotation)
    if polygon is not None:
        return AnnotationKind.POLYGON, None, polygon, 0.0
    if box is None:
        raise ValidationFailed("A text region needs a box or a polygon", label=item.label)
    kind = AnnotationKind.OBBOX if abs(rotation) > 1e-9 else AnnotationKind.RECT
    return kind, box, None, rotation


class TextRegionType:
    """Text regions transcribed in reading order; optional classes are entity types."""

    key = "text_region"
    version = 1
    label = "Text region"
    icon = "font"
    media: frozenset[Media] = _IMAGE
    shares: frozenset[Media] = _IMAGE
    scope = "object"
    # Boxes, rotated boxes and polygons are kept in their built-in columns.
    kind = AnnotationKind.RECT
    geometry: type[BaseModel] = TextRegionGeometry
    config: type[BaseModel] = TextRegionConfig
    builtin = True
    interpolates = False
    preannotators: Sequence[str] = ("ocr",)
    importers: frozenset[str] = frozenset({"COCO_TEXT", "ICDAR", "PAGE_XML", "PADDLEOCR"})

    def __init__(self) -> None:
        self.agreement = Agreement("ocr", self._agreement)
        self.exporters: Mapping[str, TaskExporter] = self._exporters()

    @staticmethod
    def _agreement(a: Annotation, b: Annotation) -> float:
        from visiofirm.services.agreement import cer, iou

        overlap = iou(a, b)
        if overlap <= 0:
            return 0.0
        return overlap * (1.0 - min(1.0, cer(a.text or "", b.text or "")))

    @staticmethod
    def _exporters() -> Mapping[str, TaskExporter]:
        module = "visiofirm.utils.ocr_formats"

        def lazy(name: str) -> Callable[[ExportJob], BytesIO]:
            def write(job: ExportJob) -> BytesIO:
                from importlib import import_module

                found: Callable[[ProjectRepository, Splits], BytesIO] = getattr(import_module(module), name)
                return found(job.repo, dict(job.splits or {}))

            return write

        names = {
            "COCO_TEXT": "generate_coco_text_export",
            "ICDAR_2013": "generate_icdar_2013_export",
            "ICDAR_2015": "generate_icdar_2015_export",
            "PAGE_XML": "generate_page_xml_export",
            "PADDLEOCR": "generate_paddleocr_export",
            "TXT": "generate_txt_export",
            "CSV": "generate_ocr_csv_export",
            "JSONL": "generate_ocr_jsonl_export",
        }
        return {name: TaskExporter(media=_IMAGE, write=lazy(fn)) for name, fn in names.items()}

    def from_payload(self, item: AnnotationIn, media: Media) -> Annotation:
        kind, box, polygon, rotation = _shape_of(item)
        label = item.label.strip() or "text"
        if item.text_meta is not None:
            meta = item.text_meta.model_dump(mode="json")
        else:
            meta = default_meta()
        return Annotation(
            label=label,
            kind=kind,
            box=box,
            polygon=polygon,
            rotation=rotation,
            text=item.text,
            reading_order=item.reading_order,
            text_meta=json.dumps(meta, sort_keys=True),
            confidence=item.confidence,
            origin=item.origin if item.confidence is not None else None,
        )

    def from_import(
        self, label: str, *, box: BBox | None, polygon: Sequence[float] | None, rotation: float
    ) -> Annotation | None:
        return None

    def geometry_of(self, annotation: Annotation) -> BaseModel:
        if annotation.polygon is not None:
            return TextRegionGeometry(points=list(annotation.polygon.points))
        if annotation.box is not None:
            return TextRegionGeometry(bbox=annotation.box.xywh, rotation=annotation.rotation)
        return TextRegionGeometry(bbox=(0.0, 0.0, 1.0, 1.0))

    def extent(self, annotation: Annotation) -> BBox | None:
        return annotation.bounds


TEXT_REGION = TextRegionType()
OCR_TYPES = (TEXT_REGION,)
