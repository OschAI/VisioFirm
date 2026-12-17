"""Many images' annotations in one request, for scripts that label a dataset at a time."""

from __future__ import annotations

from fastapi import APIRouter

from visiofirm.api.deps import CurrentUser, TaskProject
from visiofirm.api.v1.annotations import image_id_of
from visiofirm.db import tables
from visiofirm.db.engine import atomic, connection, lock_rows
from visiofirm.errors import ValidationFailed
from visiofirm.schemas import AnnotationBatch, BatchSaved
from visiofirm.services import annotating, runs, versioning
from visiofirm.services.versioning_policy import require_branch_write

router = APIRouter(prefix="/projects/{name}", tags=["annotations"])


@router.post("/annotations/batch", response_model=BatchSaved, summary="Write several images' annotations")
def save_batch(name: str, body: AnnotationBatch, user: CurrentUser, repo: TaskProject) -> BatchSaved:
    """Each image named under ``annotations`` has its annotations replaced, as
    ``PUT .../annotations`` would; each under ``predictions`` its predictions,
    as ``PUT .../predictions`` would, ``?task=`` included. All of it is stored
    in one transaction: a refusal or a failure anywhere leaves every image as it was.
    ``draft``, ``if_match`` and ``ref`` are that endpoint's, for every image."""
    branch = body.ref if body.ref != versioning.MAIN else None
    if branch is not None:
        if body.predictions or body.if_match:
            raise ValidationFailed(
                "A branch takes annotations alone: no predictions, no if_match", ref=branch
            )
        require_branch_write(repo, branch)
    approved = body.mark_reviewed and not body.draft and branch is None
    # ``def``: settling a semantic image's masks is numpy work, kept off the event loop.
    # It is also done before the transaction opens: SQLite has one writer at a time.
    annotations = {
        (image_id := image_id_of(repo, name, image)): annotating.prepared(
            repo, image_id, annotating.parse(repo, items), reviewed=approved
        )
        for image, items in body.annotations.items()
    }
    predictions = {
        (image_id := image_id_of(repo, name, image)): annotating.prepared(
            repo, image_id, annotating.as_proposals(annotating.parse(repo, items))
        )
        for image, items in body.predictions.items()
    }
    images = annotations.keys() | predictions.keys()
    saved = BatchSaved(images=len(images), annotations=0, predictions=0)
    with atomic(), repo.columns_once():
        with connection() as conn:
            lock_rows(conn, tables.image.c.id, images)
        for image, tag in body.if_match.items():
            annotating.check_etag(repo, image_id_of(repo, name, image), tag)
        if branch is not None:
            for image_id, items in annotations.items():
                versioning.write_branch(repo, branch, image_id, items)
                saved.annotations += len(items)
            return saved
        with annotating.journalled(repo, images):
            for image_id, items in annotations.items():
                saved.annotations += annotating.store_annotations(
                    repo, image_id, items, mark_reviewed=approved, keep_predictions=body.draft
                )
            if predictions:
                run = runs.record_write(
                    repo,
                    [a for items in predictions.values() for a in items],
                    origin=body.origin,
                    parameters={"batch": True, "images": len(predictions)},
                )
                for image_id, items in predictions.items():
                    saved.predictions += annotating.store_predictions(
                        repo, image_id, items, origin=body.origin, run_id=run.id
                    )
    return saved
