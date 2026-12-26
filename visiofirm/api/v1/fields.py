"""A class's attribute schema and skeleton template."""

from __future__ import annotations

from fastapi import APIRouter, Header, Response

from visiofirm.accounts.access import authorise_project
from visiofirm.api.deps import CurrentUser, ReadableTaskProject, TaskSetup
from visiofirm.api.errors import refusals
from visiofirm.errors import PreconditionFailed
from visiofirm.schemas.classes import ClassSchemaIn, ClassSchemaOut
from visiofirm.services import class_schema
from visiofirm.services.etags import schema_etag
from visiofirm.services.project_schema.reading import schema_version

router = APIRouter(prefix="/projects/{name}", tags=["classes"])


@router.get(
    "/classes/{class_name}/schema",
    response_model=ClassSchemaOut,
    summary="A class's attribute schema and skeleton",
)
def get_class_schema(
    name: str, class_name: str, user: CurrentUser, repo: ReadableTaskProject, response: Response
) -> ClassSchemaOut:
    """The class's attributes and its keypoint skeleton, in the task ``?task=`` names (else the first). The ``ETag`` header
    is that of the project's schema: send it back as ``If-Match`` when you change the class."""
    response.headers["ETag"] = schema_etag(schema_version(repo))  # first: what is read is no older
    return class_schema.read_class_schema(repo, class_name)


@router.put(
    "/classes/{class_name}/schema",
    response_model=ClassSchemaOut,
    summary="Change a class's attribute schema and skeleton",
    responses=refusals(PreconditionFailed),
)
def set_class_schema(
    name: str,
    class_name: str,
    body: ClassSchemaIn,
    user: CurrentUser,
    repo: TaskSetup,
    response: Response,
    if_match: str | None = Header(default=None),
) -> ClassSchemaOut:
    """Replace the class's attributes and/or skeleton. Omit a field to keep it; send
    ``attributes: []`` or ``skeleton: null`` to clear it. Attributes are checked against
    the field engine; ``skeleton`` takes a template object or the preset ``coco17``. ``If-Match``
    with the ``ETag`` you read refuses the change (412) if someone changed the project's schema since."""
    authorise_project(repo.folder, user.id, write=True, action="admin")
    stored, version = class_schema.set_class_schema(repo, class_name, body, if_match=if_match)
    response.headers["ETag"] = schema_etag(version)
    return stored
