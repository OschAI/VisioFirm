"""Suggestions: written, made by a model, accepted and rejected."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Response, status

from visiofirm.accounts.access import authorise_project
from visiofirm.api.deps import CurrentUser, Jobs, Projects, TaskProject
from visiofirm.api.errors import refusals
from visiofirm.api.filters import check_filters
from visiofirm.api.v1.annotations import image_id_of, image_ids_of
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.errors import PreconditionFailed
from visiofirm.schemas.annotations import SaveResult
from visiofirm.schemas.base import Deleted, JobStatus
from visiofirm.schemas.predictions import (
    Accepted,
    AcceptPredictionsRequest,
    PreannotateRequest,
    PredictionsPut,
)
from visiofirm.services.annotating import parsing, proposals

router = APIRouter(prefix="/projects/{name}", tags=["annotations"], dependencies=[Depends(check_filters)])


@router.put(
    "/images/{filename}/predictions",
    response_model=SaveResult,
    summary="Write suggestions for one image, for a person to review",
    responses=refusals(PreconditionFailed),
)
def put_predictions(
    name: str,
    filename: str,
    body: PredictionsPut,
    user: CurrentUser,
    repo: TaskProject,
    response: Response,
    if_match: str | None = Header(default=None),
) -> SaveResult:
    """Human annotations are never touched. Items without a confidence are
    stored at 1.0. By default the image's earlier suggestions are replaced."""
    image_id = image_id_of(repo, name, filename)
    saved, tag = proposals.put_predictions(
        repo,
        image_id,
        parsing.parse(repo, body.predictions),
        replace_existing=body.replace,
        if_match=if_match,
        origin=body.origin,
        run_id=body.run_id,
    )
    response.headers["ETag"] = tag
    return SaveResult(saved=saved, etag=tag)


@router.post(
    "/predictions",
    response_model=JobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start AI pre-annotation",
)
def start_preannotation(
    name: str, body: PreannotateRequest, user: CurrentUser, repo: Projects, jobs: Jobs
) -> JobStatus:
    from visiofirm.services.preannotate.running import start_preannotation as start

    return start(jobs, repo, body, user.id).status()


@router.post("/predictions/accept", response_model=Accepted, summary="Accept suggestions as annotations")
def accept_predictions(
    name: str, body: AcceptPredictionsRequest, user: CurrentUser, repo: TaskProject
) -> Accepted:
    """Everything above ``min_confidence``, optionally limited to some images,
    some ids or one origin. One id accepts one suggestion and leaves the others. ``dry_run`` reports and
    changes nothing."""
    authorise_project(repo.folder, user.id, write=True, action="review")
    result = proposals.accept(
        repo,
        AnnotationScope(
            min_confidence=proposals.least_sure(body.min_confidence, body.annotation_ids),
            video_id=body.video_id,
            image_ids=image_ids_of(repo, name, body.images),
            annotation_ids=body.annotation_ids,
            origin=body.origin,
            labels=body.classes,
            run_id=body.run_id,
        ),
        dry_run=body.dry_run,
    )
    if body.dry_run:
        return Accepted(accepted=0, dry_run=True, would_accept=result["would_accept"])
    return Accepted(accepted=result["accepted"])


@router.delete("/predictions", response_model=Deleted, summary="Reject suggestions")
def delete_predictions(
    name: str,
    user: CurrentUser,
    repo: TaskProject,
    image: list[str] | None = Query(default=None, description="Only suggestions on these files."),
    annotation_id: list[int] | None = Query(default=None, description="Only these suggestions."),
    origin: str | None = Query(default=None, description="Only this origin; '*' is a wildcard."),
    class_: list[str] | None = Query(default=None, alias="class", description="Only these classes."),
    run_id: str | None = Query(default=None, description="Only suggestions from this run."),
    max_confidence: float | None = Query(default=None, ge=0, le=1),
    dry_run: bool = Query(default=False),
) -> Deleted:
    """On one image this is part of annotating; where suggestions on several would go, it needs the review
    permission. The frames of one video count as one image."""
    wanted = AnnotationScope(
        image_ids=image_ids_of(repo, name, image),
        annotation_ids=annotation_id,
        origin=origin,
        labels=class_,
        run_id=run_id,
        max_confidence=max_confidence,
    )
    result = proposals.discard(repo, wanted, dry_run=dry_run)
    if dry_run:
        return Deleted(deleted=0, dry_run=True, would_delete=result["would_delete"])
    return Deleted(deleted=result["deleted"])
