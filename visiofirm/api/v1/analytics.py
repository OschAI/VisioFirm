"""Bulk actions over matching images, active-time reporting and project analytics."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Query, Response, status

from visiofirm.actor import current as current_actor
from visiofirm.api.deps import CurrentUser, Jobs, Projects, ReadableProject, authorise_project
from visiofirm.days import TZ_HELP
from visiofirm.schemas import (
    BulkRequest,
    JobStatus,
    ProjectAnalytics,
    TimeRecorded,
    TimeReport,
)
from visiofirm.services import analytics as analytics_service
from visiofirm.services import bulk

router = APIRouter(prefix="/projects/{name}", tags=["analytics"])


@router.post(
    "/images/bulk",
    response_model=JobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Act on selected or matching images",
)
def bulk_images(name: str, body: BulkRequest, user: CurrentUser, repo: Projects, jobs: Jobs) -> JobStatus:
    """Start a background job over ``images`` (selected filenames) or every image the ``filter``
    tree matches: assign, set status, accept or discard predictions, set split, tag, flag, export
    or delete. The job reports progress and counts in ``GET /jobs`` and the activity tray."""
    if body.action in ("assign", "accept_predictions", "discard_predictions"):
        authorise_project(repo.folder, user.id, write=True, action="review")
    actor = current_actor()
    payload = {
        "project": repo.folder,
        "request": body.model_dump(mode="json", exclude_none=True),
        "user_id": user.id,
        "channel": actor.channel,
        "actor_kind": actor.kind,
        "session_id": actor.session_id,
    }
    job = jobs.submit(
        "bulk",
        f"bulk:{repo.folder}:{body.action}",
        lambda handle: bulk.run_bulk(repo, body, user_id=user.id, actor=actor, handle=handle),
        payload=payload,
        project=repo.folder,
    )
    return JobStatus(**job.snapshot())


@router.post("/images/{filename}/time", response_model=TimeRecorded, summary="Report active time on an image")
def log_image_time(
    name: str, filename: str, body: TimeReport, user: CurrentUser, repo: Projects
) -> TimeRecorded:
    """The editor reports active seconds for one image visit; idle gaps above a minute are left out."""
    return analytics_service.log_time(repo, filename, user.id, body.seconds)


@router.get(
    "/analytics",
    response_model=ProjectAnalytics,
    summary="Project analytics: per person and per day",
    responses={200: {"content": {"text/csv": {}}}},
)
def project_analytics(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    from_date: date | None = Query(default=None, alias="from", description="First day (YYYY-MM-DD)."),
    to_date: date | None = Query(default=None, alias="to", description="Last day (YYYY-MM-DD), inclusive."),
    days: int = Query(
        default=30, ge=1, le=3660, description="Period ending today, when from/to are omitted."
    ),
    tz: str | None = Query(default=None, max_length=64, description=TZ_HELP),
    format: Literal["json", "csv"] = Query(
        default="json", description="json, or csv to download the tables."
    ),
) -> ProjectAnalytics | Response:
    """Per person: images, objects, time per image, accept/reject rates, agreement and accuracy.
    Per day: throughput, active time and prediction decisions."""
    data = analytics_service.project_analytics(repo, from_date=from_date, to_date=to_date, days=days, tz=tz)
    if format == "csv":
        return Response(
            content=analytics_service.analytics_csv(data),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{repo.folder}_analytics.csv"'},
        )
    return data
