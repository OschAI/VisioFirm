"""Image OCR: synchronous reads, reading order and full-text search."""

from __future__ import annotations

from fastapi import APIRouter, Query

from visiofirm.api.deps import CurrentUser, Projects, ReadableProject
from visiofirm.schemas import OcrRequest, OcrResult, ReadingOrderRequest, ReadingOrderResult, TextSearch
from visiofirm.services import ocr

router = APIRouter(prefix="/projects/{name}", tags=["ocr"])


@router.post(
    "/images/{filename}/ocr",
    response_model=OcrResult,
    summary="Read text on an image, or in one region of it",
)
def read_ocr(
    name: str, filename: str, body: OcrRequest, user: CurrentUser, repo: ReadableProject
) -> OcrResult:
    """Runs a local OCR engine (RapidOCR by default, docTR or Tesseract) and returns the
    transcription and its regions in image pixels. Nothing is stored: write annotations or
    predictions to keep it. With ``region`` only that part of the image is read."""
    record = repo.require_image(repo.image_path(filename))
    return ocr.read_image(repo, record, body)


@router.post(
    "/images/{filename}/reading-order",
    response_model=ReadingOrderResult,
    summary="Set the reading order of an image's text regions",
)
def set_reading_order(
    name: str, filename: str, body: ReadingOrderRequest, user: CurrentUser, repo: Projects
) -> ReadingOrderResult:
    """Numbers the named annotations 1..n, in the order given."""
    record = repo.require_image(repo.image_path(filename))
    return ocr.set_reading_order(repo, record.image_id, body.annotation_ids, task=body.task)


@router.get("/text", response_model=TextSearch, summary="Search the project's transcriptions")
def search_text(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    q: str = Query(..., min_length=1, max_length=200, description="Text to look for, case-insensitive."),
    limit: int = Query(default=200, ge=1, le=1000),
    task: str | None = Query(default=None, max_length=64, description="Only this task's text regions."),
) -> TextSearch:
    """Every annotation and prediction whose transcription contains ``q``, across the project."""
    return ocr.search_text(repo, q, limit=limit, task=task)
