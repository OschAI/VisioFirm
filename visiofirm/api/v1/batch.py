"""Many images' annotations in one request, for scripts that label a dataset at a time."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from visiofirm.api.deps import TASK, CurrentUser, open_ref_to_write
from visiofirm.api.errors import refusals
from visiofirm.api.filters import check_filters
from visiofirm.errors import PreconditionFailed
from visiofirm.schemas.batch import AnnotationBatch, BatchSaved
from visiofirm.services.annotating import batch

router = APIRouter(prefix="/projects/{name}", tags=["annotations"], dependencies=[Depends(check_filters)])


@router.post(
    "/annotations/batch",
    response_model=BatchSaved,
    summary="Write several images' annotations",
    responses=refusals(PreconditionFailed),
)
def save_batch(name: str, body: AnnotationBatch, user: CurrentUser, task: str | None = TASK) -> BatchSaved:
    """Each image named under ``annotations`` has its annotations replaced, as
    ``PUT .../annotations`` would; each under ``predictions`` its suggestions,
    as ``PUT .../predictions`` would, ``?task=`` included. All of it is stored
    in one transaction: a refusal or a failure anywhere leaves every image as it was.
    ``draft``, ``if_match``, ``stage`` and ``ref`` are that endpoint's, for every image."""
    return batch.save_batch(open_ref_to_write(name, user, body.ref, task), body)
