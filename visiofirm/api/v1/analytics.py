"""Bulk actions over matching images, active-time reporting and project analytics."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Query, Response, status
from pydantic import JsonValue

from visiofirm.api.deps import CurrentUser, Jobs, Projects, ReadableProject
from visiofirm.core.actor import current as current_actor
from visiofirm.core.days import TZ_HELP
from visiofirm.schemas.analytics import ProjectAnalytics, TimeRecorded, TimeReport
from visiofirm.schemas.base import JobStatus
from visiofirm.schemas.bulk import BulkRequest
from visiofirm.services import bulk
from visiofirm.services.analytics import report, table, time_spent

router = APIRouter(prefix="/projects/{name}", tags=["analytics"])


@router.post(
    "/images/bulk",
    response_model=JobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Act on selected or matching images",
)
def bulk_images(name: str, body: BulkRequest, user: CurrentUser, repo: Projects, jobs: Jobs) -> JobStatus:
    """Start a background job over ``images`` (selected filenames) or every image the ``filter``
    tree matches: assign, set status, accept or reject suggestions, set split, tag, flag, export
    or delete. The job reports progress and counts in ``GET /jobs`` and the activity tray."""
    right = bulk.require_rights(repo, body, user.id)
    actor = current_actor()
    payload: dict[str, JsonValue] = {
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
        right=right,
    )
    return job.status()


@router.post("/images/{filename}/time", response_model=TimeRecorded, summary="Report active time on an image")
def log_image_time(
    name: str, filename: str, body: TimeReport, user: CurrentUser, repo: Projects
) -> TimeRecorded:
    """The editor reports active seconds for one image visit; idle gaps above a minute are left out."""
    return time_spent.log_time(repo, filename, user.id, body.seconds)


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
    Per day: throughput, active time and suggestion decisions."""
    data = report.project_analytics(repo, from_date=from_date, to_date=to_date, days=days, tz=tz)
    if format == "csv":
        return Response(
            content=table.analytics_csv(data),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{repo.folder}_analytics.csv"'},
        )
    return data
