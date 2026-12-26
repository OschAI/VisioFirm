"""A project's settings, who sees it, whose it is, and whether it is archived."""

from __future__ import annotations

from fastapi import APIRouter

from visiofirm.accounts.access import open_project
from visiofirm.accounts.user import User
from visiofirm.api.deps import CurrentUser, ProjectToConfigure, ReadableProject
from visiofirm.schemas.base import Saved
from visiofirm.schemas.projects import (
    AnnotationStyle,
    ProjectOwner,
    ProjectSettings,
    ProjectSettingsUpdate,
    ProjectTransfer,
    VisibilityChange,
)
from visiofirm.services import project_settings

router = APIRouter(prefix="/projects", tags=["projects"])


# ------------------------------------------------------------------ settings
def _settings(name: str, user: User) -> ProjectSettings:
    return project_settings.read(open_project(name, user, write=False), user.id)


@router.get("/{name}/settings", response_model=ProjectSettings, summary="Project settings")
def get_project_settings(name: str, user: CurrentUser, repo: ReadableProject) -> ProjectSettings:
    return project_settings.read(repo, user.id)


@router.patch("/{name}/settings", response_model=ProjectSettings, summary="Change project settings")
def patch_project_settings(
    name: str, body: ProjectSettingsUpdate, user: CurrentUser, repo: ProjectToConfigure
) -> ProjectSettings:
    """Display name, description, labelling guide, annotation layout, pre-annotation defaults.

    Only the fields sent change. The folder -- the name in every URL -- never does.
    """
    project_settings.update(repo, user.id, body)
    return project_settings.read(repo, user.id)


@router.post("/{name}/archive", response_model=ProjectSettings, summary="Archive a project (read-only)")
def archive_project(name: str, user: CurrentUser) -> ProjectSettings:
    """Hidden from the dashboard by default; it can still be read and exported, never changed."""
    project_settings.set_archived(name, user.id, True)
    return _settings(name, user)


@router.post("/{name}/unarchive", response_model=ProjectSettings, summary="Make an archived project writable")
def unarchive_project(name: str, user: CurrentUser) -> ProjectSettings:
    project_settings.set_archived(name, user.id, False)
    return _settings(name, user)


@router.put("/{name}/visibility", response_model=ProjectSettings, summary="Change who can see a project")
def set_visibility(name: str, body: VisibilityChange, user: CurrentUser) -> ProjectSettings:
    project_settings.set_visibility(name, user.id, body.visibility)
    return _settings(name, user)


@router.post("/{name}/transfer", response_model=ProjectOwner, summary="Transfer a project")
def transfer_project(name: str, body: ProjectTransfer, user: CurrentUser) -> ProjectOwner:
    """To a workspace you own, or to a person's personal workspace. Their members' roles apply from then on."""
    org = project_settings.transfer(name, user.id, body)
    return ProjectOwner(org=org.slug, org_name=org.name)


@router.put("/{name}/style", response_model=Saved, summary="Save annotation display style")
def set_style(name: str, body: AnnotationStyle, user: CurrentUser, repo: ProjectToConfigure) -> Saved:
    project_settings.set_style(repo, body.style)
    return Saved()
