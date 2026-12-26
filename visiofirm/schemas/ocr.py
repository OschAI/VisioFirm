"""Wire contracts for reading text, its order, and searching it."""

from __future__ import annotations

from pydantic import Field

from visiofirm.schemas.annotations import Granularity, TextMeta
from visiofirm.schemas.base import Confidence, Schema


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
