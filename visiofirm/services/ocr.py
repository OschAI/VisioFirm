"""OCR services: reading one image, reading order and text search.

The REST routes, the SDK, the CLI and the agent tools all go through here; a
whole project is read by :mod:`visiofirm.services.preannotate.text`.
Recognition runs on local engines only (:mod:`visiofirm.inference.ocr`).
"""

from __future__ import annotations

import math
from pathlib import Path

from visiofirm.core.pictures import read_rgb
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import ImageRecord
from visiofirm.errors import ValidationFailed
from visiofirm.inference.loaded import KEEP_FOR
from visiofirm.inference.ocr.engines import borrow_engine
from visiofirm.inference.ocr.reading import Bounds, TextBox, read_text
from visiofirm.schemas.ocr import (
    OcrRegionIn,
    OcrRegionOut,
    OcrRequest,
    OcrResult,
    ReadingOrderResult,
    TextMatch,
    TextSearch,
)
from visiofirm.services.preannotate.text import Reading
from visiofirm.services.scores import usable_texts
from visiofirm.storage import local_path


def _rotated_bounds(x: float, y: float, w: float, h: float, rotation: float) -> Bounds:
    """Axis-aligned bounds of a box turned ``rotation`` degrees about its centre."""
    if abs(rotation) < 1e-9:
        return (x, y, w, h)
    cx, cy = x + w / 2, y + h / 2
    angle = math.radians(rotation)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    half_w, half_h = w / 2, h / 2
    points = [
        (dx * cos_a - dy * sin_a + cx, dx * sin_a + dy * cos_a + cy)
        for dx, dy in ((-half_w, -half_h), (half_w, -half_h), (half_w, half_h), (-half_w, half_h))
    ]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs), min(ys), max(1e-3, max(xs) - min(xs)), max(1e-3, max(ys) - min(ys)))


def _region_bounds(region: OcrRegionIn | None) -> Bounds | None:
    """The axis-aligned bounds of an ``OcrRegionIn``; None for the whole image."""
    if region is None:
        return None
    if region.bbox is not None:
        values = [float(v) for v in region.bbox]
        if len(values) != 4:
            raise ValidationFailed("A region bbox needs [x, y, width, height]")
        x, y, w, h = values
        if w <= 0 or h <= 0:
            raise ValidationFailed("A region bbox needs a positive size")
        return _rotated_bounds(x, y, w, h, float(region.rotation or 0.0))
    if region.polygon is not None:
        values = [float(v) for v in region.polygon]
        if len(values) < 6 or len(values) % 2:
            raise ValidationFailed("A region polygon needs at least three points")
        xs, ys = values[0::2], values[1::2]
        return (min(xs), min(ys), max(1e-3, max(xs) - min(xs)), max(1e-3, max(ys) - min(ys)))
    return None


def _region_out(box: TextBox, reading: Reading) -> OcrRegionOut:
    return OcrRegionOut(
        bbox=list(box.box),
        polygon=list(box.polygon),
        rotation=round(box.rotation, 3),
        text=box.text,
        confidence=round(box.confidence, 4),
        text_meta=reading.meta(box),
    )


def read_image(repo: ProjectRepository, record: ImageRecord, body: OcrRequest) -> OcrResult:
    """Read an image (or one region of it) synchronously with the chosen engine."""
    if body.task:
        repo = repo.for_task(body.task)
    reading = Reading.of(repo, body.languages, body.granularity)
    region = _region_bounds(body.region)
    image = read_rgb(local_path(record.path))
    with borrow_engine(body.engine, keep=KEEP_FOR) as engine:
        read = read_text(
            engine, image, region=region, languages=reading.languages, granularity=reading.granularity
        )
        name = engine.name
    regions = [_region_out(box, reading) for box in usable_texts(read)[0]]
    return OcrResult(
        image=Path(record.path).name,
        engine=name,
        text="\n".join(region.text for region in regions),
        regions=regions,
    )


def set_reading_order(
    repo: ProjectRepository, image_id: int, annotation_ids: list[int], *, task: str | None = None
) -> ReadingOrderResult:
    """Number the named annotations 1..n as the image's reading order."""
    scoped = repo.for_task(task) if task else repo
    known = {a.annotation_id: a for a in scoped.annotations.of_image(image_id)}
    missing = [annotation_id for annotation_id in annotation_ids if annotation_id not in known]
    if missing:
        raise ValidationFailed("Some annotations are not on this image's task", annotation_ids=missing)
    if len(set(annotation_ids)) != len(annotation_ids):
        raise ValidationFailed("An annotation appears twice in the reading order")
    # Annotations left out of the list keep their relative order after those named.
    given = set(annotation_ids)
    rest = sorted(
        (a for a in known.values() if a.annotation_id not in given),
        key=lambda a: (a.reading_order is None, a.reading_order or 0, a.annotation_id or 0),
    )
    order = [*annotation_ids, *(a.annotation_id for a in rest if a.annotation_id is not None)]
    record = repo.images.get(image_id)
    updated = scoped.text.set_order(image_id, order)
    if any(not a.is_prediction for a in known.values()):
        repo.saves.record_many([image_id], "edited")
    return ReadingOrderResult(image=Path(record.path).name, order=order, updated=updated)


def search_text(
    repo: ProjectRepository, query: str, *, limit: int = 200, task: str | None = None
) -> TextSearch:
    """Full-text search over the project's transcriptions (annotations and predictions)."""
    text = query.strip()
    if not text:
        raise ValidationFailed("Give some text to search for", field="q")
    scoped = repo.for_task(task) if task else repo
    rows = scoped.text.search(text, limit=limit)
    matches = [
        TextMatch(
            image=Path(row.image_path).name,
            image_id=row.image_id,
            annotation_id=row.annotation_id,
            text=row.text,
            label=row.label,
            reading_order=row.reading_order,
            confidence=row.confidence,
            origin=row.origin,
            task_id=row.task_id,
            is_prediction=row.confidence is not None,
        )
        for row in rows
    ]
    return TextSearch(q=text, total=scoped.text.count(text), matches=matches)
