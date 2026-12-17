"""Custom grid columns: definitions and their recompute job."""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from visiofirm.api.deps import CurrentUser, Jobs, Projects, ReadableProject, authorise_project
from visiofirm.schema.service import record_change
from visiofirm.schemas import ColumnCreate, ColumnUpdate, ProjectColumnOut
from visiofirm.services import columns as columns_service

router = APIRouter(prefix="/projects/{name}", tags=["columns"])


@router.get("/columns", response_model=list[ProjectColumnOut], summary="A project's custom columns")
def list_columns(name: str, user: CurrentUser, repo: ReadableProject) -> list[ProjectColumnOut]:
    """Up to 10 custom grid columns, in order, each with its source, format and flags."""
    return columns_service.list_columns(repo)


@router.post(
    "/columns",
    response_model=ProjectColumnOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a custom column",
)
def create_column(
    name: str,
    body: ColumnCreate,
    user: CurrentUser,
    repo: Projects,
    jobs: Jobs,
    response: Response,
) -> ProjectColumnOut:
    """At most 10 columns per project (a further one answers 422). Values for existing items are
    computed by a background job (``X-Job-ID`` header), shown in the activity tray."""
    authorise_project(repo.folder, user.id, write=True, action="admin")
    created = columns_service.create_column(repo, body)
    record_change(repo, note=f"column added: {created.key}", created_by=user.id)
    job_id = columns_service.schedule_recompute(jobs, repo, [created.key])
    if job_id:
        response.headers["X-Job-ID"] = job_id
    return created


@router.patch("/columns/{key}", response_model=ProjectColumnOut, summary="Change a custom column")
def update_column(
    name: str,
    key: str,
    body: ColumnUpdate,
    user: CurrentUser,
    repo: Projects,
    jobs: Jobs,
    response: Response,
) -> ProjectColumnOut:
    """Rename, reorder or change its source/format/flags. A source or format change recomputes its
    values in a background job (``X-Job-ID``)."""
    authorise_project(repo.folder, user.id, write=True, action="admin")
    updated, changed = columns_service.update_column(repo, key, body)
    record_change(repo, note=f"column updated: {key}", created_by=user.id)
    if changed:
        job_id = columns_service.schedule_recompute(jobs, repo, [key])
        if job_id:
            response.headers["X-Job-ID"] = job_id
    return updated


@router.delete("/columns/{key}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a custom column")
def delete_column(name: str, key: str, user: CurrentUser, repo: Projects) -> Response:
    authorise_project(repo.folder, user.id, write=True, action="admin")
    columns_service.delete_column(repo, key)
    record_change(repo, note=f"column deleted: {key}", created_by=user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
