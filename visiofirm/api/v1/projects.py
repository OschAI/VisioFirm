"""Projects: listed, made, shown and deleted."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, status

from visiofirm.accounts.access import project_root
from visiofirm.api.deps import CurrentUser, Jobs, Organisations, Projects
from visiofirm.api.filters import refuse_body
from visiofirm.config import get_settings
from visiofirm.db import DatabaseError
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NotFound, VisioFirmError
from visiofirm.schemas.projects import (
    ProjectCreate,
    ProjectDetail,
    ProjectStatisticsOut,
    ProjectSummary,
    SuggestedName,
)
from visiofirm.services import project_creation, project_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=list[ProjectSummary], summary="List projects")
def list_projects(user: CurrentUser, orgs: Organisations) -> list[ProjectSummary]:
    """Every project in a workspace the signed-in account belongs to."""
    projects_dir = get_settings().projects_dir
    joined = {org.org_id: (org, role) for org, role in orgs.organisations_for(user.id)}
    summaries = []
    for record in orgs.projects_visible_to(user.id):
        try:
            repo = ProjectRepository.open(projects_dir / record.name)
            info, totals = repo.project.info(), repo.statistics.totals()
        except (VisioFirmError, DatabaseError, ValueError):  # one broken project must not hide the rest
            logger.exception("Skipping unreadable project %s", record.name)
            continue
        org, role = joined[record.org_id]
        summaries.append(
            ProjectSummary(
                name=info.name,
                setup_type=info.setup_type,
                created_at=info.created_at,
                image_count=totals.images,
                annotated_count=totals.annotated,
                org=org.slug,
                role=str(role),
                visibility=record.visibility,
                archived=record.archived,
            )
        )
    return summaries


@router.get("/suggest-name", response_model=SuggestedName, summary="A project name that is still free")
def suggest_name(user: CurrentUser) -> SuggestedName:
    return SuggestedName(name=project_creation.unique_name())


@router.post(
    "", response_model=ProjectDetail, status_code=status.HTTP_201_CREATED, summary="Create a project"
)
def create_project(body: ProjectCreate, user: CurrentUser, jobs: Jobs) -> ProjectDetail:
    """Create a project, importing an upload into it when one is given.

    Declared ``def``: importing reads every image, which must not stall the
    event loop for everyone else.
    """
    return project_creation.create_project(body, user, jobs)


@router.get("/{name}", response_model=ProjectDetail, summary="Project detail")
def get_project_detail(name: str, user: CurrentUser, repo: Projects, orgs: Organisations) -> ProjectDetail:
    record = orgs.authorise(project_root(name).name, user.id)
    org = orgs.organisation(record.org_id)
    role = orgs.role_in(record.org_id, user.id)
    if role is None:  # they left it a moment ago
        raise NotFound("Project not found", project=name)
    return project_creation.detail(repo, org.slug, role)


@router.delete(
    "/{name}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project",
    dependencies=[Depends(refuse_body)],
)
def delete_project(name: str, user: CurrentUser) -> None:
    """Images, videos, annotations and versions, for good. Owners only; works on an archived project."""
    project_settings.delete(name, user.id)


@router.get(
    "/{name}/statistics", response_model=ProjectStatisticsOut, summary="Annotation progress and class balance"
)
def project_statistics(name: str, user: CurrentUser, repo: Projects) -> ProjectStatisticsOut:
    stats = repo.statistics.summary()
    return ProjectStatisticsOut(
        total_images=stats.total_images,
        annotated_images=stats.annotated_images,
        non_annotated_images=stats.non_annotated_images,
        reviewed_images=stats.reviewed_images,
        class_distribution=stats.class_distribution,
        annotations_per_image=stats.annotations_per_image,
    )
