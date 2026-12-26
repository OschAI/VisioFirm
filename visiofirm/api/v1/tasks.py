"""Annotation types, and the tasks a project asks of its annotators."""

from __future__ import annotations

from fastapi import APIRouter, Query, Response, status

from visiofirm.accounts.access import authorise_project
from visiofirm.api.deps import CurrentUser, ProjectSetup, ReadableProject
from visiofirm.schemas.classes import AnnotationTypeOut, TaskCreate, TaskOut, TaskUpdate
from visiofirm.services import annotation_tasks

router = APIRouter(tags=["tasks"])


@router.get("/annotation-types", response_model=list[AnnotationTypeOut], summary="The annotation types")
def list_annotation_types(user: CurrentUser) -> list[AnnotationTypeOut]:
    """Every type a task can have: its media, scope, geometry and options (as JSON Schema),
    export formats and pre-annotators. Types from plugins are listed too (provisional API)."""
    return annotation_tasks.annotation_types()


@router.get("/projects/{name}/tasks", response_model=list[TaskOut], summary="A project's tasks")
def list_tasks(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    archived: bool = Query(default=False, description="Include archived tasks."),
) -> list[TaskOut]:
    """In their order, each with its type, options and classes. A preset has one."""
    return annotation_tasks.list_tasks(repo, archived=archived)


@router.post(
    "/projects/{name}/tasks",
    response_model=TaskOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a task",
)
def add_task(name: str, body: TaskCreate, user: CurrentUser, repo: ProjectSetup) -> TaskOut:
    """Boxes, rotated boxes, polygons and image classification can share an image project;
    semantic masks and 3D boxes keep a project of their own for now."""
    authorise_project(repo.folder, user.id, write=True, action="admin")
    return annotation_tasks.add_task(repo, body)


@router.patch("/projects/{name}/tasks/{key}", response_model=TaskOut, summary="Change a task")
def update_task(name: str, key: str, body: TaskUpdate, user: CurrentUser, repo: ProjectSetup) -> TaskOut:
    """Rename it, change its options, move it, or archive it and bring it back."""
    authorise_project(repo.folder, user.id, write=True, action="admin")
    return annotation_tasks.update_task(repo, key, body)


@router.delete(
    "/projects/{name}/tasks/{key}",
    response_model=TaskOut,
    responses={204: {"description": "Deleted: it held no annotations."}},
    summary="Delete or archive a task",
)
def delete_task(
    name: str,
    key: str,
    user: CurrentUser,
    repo: ProjectSetup,
    archive: bool = Query(
        default=False, description="When it holds annotations, archive it instead of answering 409."
    ),
) -> TaskOut | Response:
    """A task with no annotations is deleted, with its classes. One holding annotations
    answers 409 with what it holds; send ``archive=true`` to archive it, keeping its work."""
    authorise_project(repo.folder, user.id, write=True, action="admin")
    archived = annotation_tasks.remove_task(repo, key, archive=archive)
    return archived if archived is not None else Response(status_code=status.HTTP_204_NO_CONTENT)
