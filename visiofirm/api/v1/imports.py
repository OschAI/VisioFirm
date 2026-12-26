"""An upload imported into a project that is there."""

from __future__ import annotations

from fastapi import APIRouter

from visiofirm.api.deps import CurrentUser, Jobs, MediaProject
from visiofirm.schemas.projects import ImportRequest, ImportResult
from visiofirm.services.imports.upload import ingest

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("/{name}/imports", response_model=ImportResult, summary="Import an upload")
def import_upload(
    name: str, body: ImportRequest, user: CurrentUser, repo: MediaProject, jobs: Jobs
) -> ImportResult:
    """Add an upload's images, videos, 3D scenes and annotations to an existing project.

    Declared ``def`` for the same reason as project creation.
    """
    return ingest(repo, body.upload_id, user.id, body.target_fps, up_axis=body.up_axis, jobs=jobs)
