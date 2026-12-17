"""OCR services: synchronous reads, bulk pre-annotation, reading order and text search.

The REST routes, the SDK, the CLI and the agent tools all go through here.
Recognition runs on local engines only (``visiofirm.inference.ocr``): RapidOCR
with PP-OCRv5 ONNX by default, docTR through ``[inference]`` and Tesseract when
the binary is installed.
"""

from __future__ import annotations

import collections
import json
import logging
import math
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image

from visiofirm import events
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon
from visiofirm.errors import InferenceFailed, ValidationFailed
from visiofirm.inference.ocr import TextBox, load_engine, reading_order
from visiofirm.schemas import (
    OcrRegionIn,
    OcrRegionOut,
    OcrRequest,
    OcrResult,
    PreannotateRequest,
    ReadingOrderResult,
    TextMatch,
    TextMeta,
    TextSearch,
)
from visiofirm.services import history
from visiofirm.storage import local_path

if TYPE_CHECKING:  # pragma: no cover
    from visiofirm.domain import ImageRecord
    from visiofirm.services.jobs import JobHandle

logger = logging.getLogger(__name__)


def task_defaults(repo: ProjectRepository) -> dict[str, object]:
    """The task's default text metadata (language, script, legibility, granularity)."""
    from visiofirm.annotypes.ocr import default_meta

    return default_meta(repo.task.config)


def _rotated_bounds(
    x: float, y: float, w: float, h: float, rotation: float
) -> tuple[float, float, float, float]:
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


def _region_bounds(region: OcrRegionIn | None) -> tuple[float, float, float, float] | None:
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


def _meta(
    language: str,
    granularity: str,
    *,
    confidence: float | None = None,
    script: object = "printed",
    legibility: object = "legible",
) -> TextMeta:
    values: dict[str, object] = {
        "language": language,
        "granularity": granularity,
        "script": script,
        "legibility": legibility,
    }
    if confidence is not None:
        values["confidence"] = confidence
    return TextMeta.model_validate(values)


def _region_out(box: TextBox, language: str, granularity: str, defaults: dict[str, object]) -> OcrRegionOut:
    return OcrRegionOut(
        bbox=list(box.box),
        polygon=list(box.polygon),
        rotation=round(box.rotation, 3),
        text=box.text,
        confidence=round(box.confidence, 4),
        text_meta=_meta(
            language,
            granularity,
            confidence=round(box.confidence, 4),
            script=defaults.get("script", "printed"),
            legibility=defaults.get("legibility", "legible"),
        ),
    )


def read_image(repo: ProjectRepository, record: ImageRecord, body: OcrRequest) -> OcrResult:
    """Read an image (or one region of it) synchronously with the chosen engine."""
    task = repo.for_task(body.task).task if body.task else repo.task
    repo = repo.for_task(task)
    defaults = task_defaults(repo)
    language = body.languages[0] if body.languages else str(defaults.get("language", "en"))
    try:
        TextMeta(language=language)
    except Exception as exc:  # noqa: BLE001 - surfaced as a validation error
        raise ValidationFailed("Not a valid BCP-47 language code", language=language) from exc
    engine = load_engine(body.engine)
    engine_name = engine.name
    region = _region_bounds(body.region)
    try:
        with Image.open(local_path(record.path)) as opened:
            image = opened.convert("RGB")
        found = engine.read(
            image, region=region, languages=body.languages or [language], granularity=body.granularity
        )
    except ValidationFailed:
        raise
    filename = Path(record.path).name
    regions = [_region_out(box, language, body.granularity, defaults) for box in found]
    return OcrResult(
        image=filename,
        engine=engine_name,
        text="\n".join(region.text for region in regions),
        regions=regions,
    )


def _box_annotation(
    box: TextBox,
    label: str,
    *,
    order: int,
    language: str,
    granularity: str,
    origin: str,
    defaults: dict[str, object],
) -> Annotation | None:
    try:
        bbox = BBox(*box.box)
    except ValidationFailed:
        return None
    meta = _meta(
        language,
        granularity,
        confidence=round(box.confidence, 4),
        script=defaults.get("script", "printed"),
        legibility=defaults.get("legibility", "legible"),
    )
    common = {
        "label": label,
        "text": box.text,
        "reading_order": order,
        "text_meta": json.dumps(meta.model_dump(mode="json"), sort_keys=True),
        "confidence": max(0.0, min(1.0, box.confidence)),
        "origin": origin,
    }
    # A turned engine box keeps its four corners as a polygon; an axis-aligned
    # one stays a plain box.
    if abs(box.rotation) >= 0.5 and len(box.polygon) >= 6 and len(box.polygon) % 2 == 0:
        try:
            return Annotation(kind=AnnotationKind.POLYGON, polygon=Polygon.from_flat(box.polygon), **common)
        except ValidationFailed:
            pass
    return Annotation(kind=AnnotationKind.RECT, box=bbox, rotation=0.0, **common)


def run_ocr_preannotation(
    repo: ProjectRepository, request: PreannotateRequest, handle: JobHandle
) -> dict[str, int]:
    """Recognise every pending (or named) image and store text regions as predictions."""
    from visiofirm.services.preannotate import pending_images, scoped_images
    from visiofirm.services.scenes import require_photographs

    require_photographs(repo)
    defaults = task_defaults(repo)
    language = request.languages[0] if request.languages else str(defaults.get("language", "en"))
    try:
        TextMeta(language=language)
    except Exception as exc:  # noqa: BLE001
        raise ValidationFailed("Not a valid BCP-47 language code", language=language) from exc
    targets = scoped_images(repo, request.images) if request.images else pending_images(repo)
    if not targets:
        return {"processed": 0, "skipped": 0, "predictions": 0, "by_class": {}}

    engine = load_engine(request.engine)
    origin = f"model:{engine.name}"
    # An engine reads text; entity classes are a person's call, so proposals are labelled "text".
    label = "text"
    from visiofirm.actor import current as current_actor
    from visiofirm.services import preannotate, runs

    run = runs.create_run(
        repo,
        kind="preannotate",
        model=engine.name,
        parameters=preannotate.run_parameters(request),
        origin=origin,
        task_id=repo.task.task_id,
        user_id=current_actor().user_id,
    )
    processed = skipped = stored = 0
    by_class: collections.Counter[str] = collections.Counter()
    for index, (image_id, path) in enumerate(targets, start=1):
        handle.raise_if_cancelled()
        try:
            with Image.open(local_path(path)) as opened:
                image = opened.convert("RGB")
            found = reading_order(
                engine.read(
                    image,
                    languages=request.languages or [language],
                    granularity=request.granularity,
                )
            )
            annotations = [
                built
                for order, box in enumerate(found, start=1)
                if (
                    built := _box_annotation(
                        box,
                        label,
                        order=order,
                        language=language,
                        granularity=request.granularity,
                        origin=origin,
                        defaults=defaults,
                    )
                )
                is not None
            ]
            if request.images:
                repo.discard_predictions(image_ids=[image_id])
            stored += repo.add_predictions(image_id, annotations, origin=origin, run_id=run.id)
            by_class.update(a.label for a in annotations)
            processed += 1
        except InferenceFailed:
            raise
        except Exception:  # noqa: BLE001 - one bad image must not end the run
            logger.exception("OCR pre-annotation failed for %s", path)
            skipped += 1
        handle.progress(
            index / len(targets) * 100,
            f"{index}/{len(targets)} images",
            done=index,
            total=len(targets),
            items="images",
        )
    events.emit(
        "ocr.completed",
        project_id=repo.project_id,
        engine=engine.name,
        processed=processed,
        skipped=skipped,
        predictions=stored,
    )
    return {
        "processed": processed,
        "skipped": skipped,
        "predictions": stored,
        "by_class": dict(by_class.most_common()),
    }


def set_reading_order(
    repo: ProjectRepository, image_id: int, annotation_ids: list[int], *, task: str | None = None
) -> ReadingOrderResult:
    """Number the named annotations 1..n as the image's reading order."""
    scoped = repo.for_task(task) if task else repo
    known = {a.annotation_id: a for a in scoped.annotations(image_id)}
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
    record = repo.require_image_by_id(image_id)
    updated = scoped.set_reading_order(image_id, order)
    if any(not a.is_prediction for a in known.values()):
        history.record_many(repo, [image_id], "edited")
    return ReadingOrderResult(image=Path(record.path).name, order=order, updated=updated)


def search_text(
    repo: ProjectRepository, query: str, *, limit: int = 200, task: str | None = None
) -> TextSearch:
    """Full-text search over the project's transcriptions (annotations and predictions)."""
    text = query.strip()
    if not text:
        raise ValidationFailed("Give some text to search for", field="q")
    scoped = repo.for_task(task) if task else repo
    rows = scoped.search_text(text, limit=limit)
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
    return TextSearch(q=text, total=scoped.count_text(text), matches=matches)
