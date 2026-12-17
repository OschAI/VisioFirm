"""A class's attribute schema and skeleton template."""

from __future__ import annotations

from fastapi import APIRouter

from visiofirm.api.deps import CurrentUser, ReadableTaskProject, TaskProject, authorise_project
from visiofirm.schemas import ClassSchemaIn, ClassSchemaOut
from visiofirm.services import class_schema

router = APIRouter(prefix="/projects/{name}", tags=["classes"])


@router.get(
    "/classes/{class_name}/schema",
    response_model=ClassSchemaOut,
    summary="A class's attribute schema and skeleton",
)
async def get_class_schema(
    name: str, class_name: str, user: CurrentUser, repo: ReadableTaskProject
) -> ClassSchemaOut:
    """The class's attributes and its keypoint skeleton, in the task ``?task=`` names (else the first)."""
    return class_schema.read_class_schema(repo, class_name)


@router.put(
    "/classes/{class_name}/schema",
    response_model=ClassSchemaOut,
    summary="Change a class's attribute schema and skeleton",
)
async def set_class_schema(
    name: str, class_name: str, body: ClassSchemaIn, user: CurrentUser, repo: TaskProject
) -> ClassSchemaOut:
    """Replace the class's attributes and/or skeleton. Omit a field to keep it; send
    ``attributes: []`` or ``skeleton: null`` to clear it. Attributes are checked against
    the field engine; ``skeleton`` takes a template object or the preset ``coco17``."""
    authorise_project(repo.folder, user.id, write=True, action="admin")
    return class_schema.set_class_schema(repo, class_name, body)
