"""The template gallery: project.json templates, built in or saved from a project."""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from visiofirm.accounts.access import open_project
from visiofirm.api.deps import CurrentUser, WritingUser
from visiofirm.schemas.labels import TemplateCreate, TemplateOut
from visiofirm.services import templates as templates_service

router = APIRouter(prefix="/templates", tags=["templates"])


@router.get("", response_model=list[TemplateOut], summary="List templates")
def list_templates(user: CurrentUser) -> list[TemplateOut]:
    """The five built-in templates (Driving scenes, Retail shelf audit, Medical study,
    Street multimodal, Count events in a video) and every saved custom template."""
    return templates_service.list_templates(user.id)


@router.get("/{key}", response_model=TemplateOut, summary="One template")
def get_template(key: str, user: CurrentUser) -> TemplateOut:
    return templates_service.get_template(key, user_id=user.id)


@router.post(
    "",
    response_model=TemplateOut,
    status_code=status.HTTP_201_CREATED,
    summary="Save a template",
)
def create_template(body: TemplateCreate, user: WritingUser) -> TemplateOut:
    """Save a ``project.json`` as a template: copy it from a project (``project``) or give a document."""
    source = open_project(body.project, user, write=True, annotates=False) if body.project else None
    return templates_service.create_template(body, user_id=user.id, source_repo=source)


@router.delete("/{key}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a saved template")
def delete_template(key: str, user: WritingUser) -> Response:
    """Built-in templates cannot be deleted."""
    templates_service.delete_template(key, user_id=user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
