"""The template gallery: five built-in ``project.json`` templates plus saved custom ones."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection
from functools import cache

from visiofirm.core.actor import current
from visiofirm.db import templates as saved
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.templates import SavedTemplate
from visiofirm.domain import Media
from visiofirm.errors import AuthorizationFailed, Conflict, NotFound, ValidationFailed
from visiofirm.schema.column_builders import column_key
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schema.templates import BUILTIN_BY_KEY
from visiofirm.schemas.labels import TemplateCreate, TemplateOut
from visiofirm.services.project_schema.checking import validate_document
from visiofirm.services.project_schema.reading import read_schema


def _out_builtin(key: str) -> TemplateOut:
    found = BUILTIN_BY_KEY[key]
    return TemplateOut(
        key=found.key,
        name=found.name,
        description=found.description,
        media=found.media,
        builtin=True,
        document=found.document,
    )


def _out_saved(found: SavedTemplate) -> TemplateOut:
    return TemplateOut(
        key=found.key,
        name=found.name,
        description=found.description,
        media=found.media,
        builtin=False,
        document=ProjectSchemaDocument.model_validate_json(found.document),
        created_at=found.created_at.isoformat(),
    )


def _visible_to(user_id: int | None) -> Callable[[int | None], bool]:
    """Whether a caller may see a custom template, by who made it: themselves, or someone of a shared organisation.

    Not through a token limited to some projects: a template holds the classes
    and fields of whichever project it was saved from.
    """

    @cache
    def workspaces(account_id: int) -> set[int]:
        return {org.org_id for org, _role in get_organisation_store().organisations_for(account_id)}

    def visible(created_by: int | None) -> bool:
        if user_id is None:
            return True
        if current().projects is not None or created_by is None:
            return False
        return created_by == user_id or not workspaces(user_id).isdisjoint(workspaces(created_by))

    return visible


def list_templates(user_id: int | None = None) -> list[TemplateOut]:
    visible = _visible_to(user_id)
    out = [_out_builtin(key) for key in BUILTIN_BY_KEY]
    out.extend(_out_saved(one) for one in saved.all_saved() if visible(one.created_by))
    return out


def get_template(key: str, *, user_id: int | None = None) -> TemplateOut:
    if key in BUILTIN_BY_KEY:
        return _out_builtin(key)
    found = saved.find(key)
    if found is None or not _visible_to(user_id)(found.created_by):
        raise NotFound("Template not found", template=key)
    return _out_saved(found)


def create_template(
    body: TemplateCreate,
    *,
    user_id: int | None = None,
    source_repo: ProjectRepository | None = None,
) -> TemplateOut:
    media: Media
    if body.document is not None:
        document = body.document.model_copy(deep=True)
        if document.media is None:
            kinds = {task.type for task in document.tasks}
            inferred = "video" if kinds and kinds <= {"event", "segment"} else "image"
            document = document.model_copy(update={"media": inferred})
        media = document.media or "image"
    else:
        if source_repo is None:
            raise ValidationFailed("Name a project to copy or give a document")
        document = read_schema(source_repo)
        media = source_repo.setup_type.media
    validate_document(document, media)
    document = document.model_copy(update={"version": 1, "media": media, "setup_type": None})

    made = saved.add(
        lambda taken: _key(body, {*taken, *BUILTIN_BY_KEY}),
        name=body.name,
        description=body.description,
        media=media,
        document=json.dumps(document.model_dump(mode="json", exclude_none=True), separators=(",", ":")),
        created_by=user_id,
    )
    return _out_saved(made)


def _key(body: TemplateCreate, taken: Collection[str]) -> str:
    """The key asked for, or one made of the name that is still free."""
    if body.key:
        if body.key in taken:
            raise Conflict("A template with this key already exists", template=body.key)
        return body.key
    base = key = column_key(body.name)
    counter = 2
    while key in taken:
        key = f"{base[:58]}-{counter}"
        counter += 1
    return key


def delete_template(key: str, *, user_id: int | None = None) -> None:
    if key in BUILTIN_BY_KEY:
        raise Conflict("Built-in templates cannot be deleted", template=key)

    def check(created_by: int | None) -> None:
        if user_id is not None and not _visible_to(user_id)(created_by):
            raise NotFound("Template not found", template=key)
        if user_id is not None and created_by is not None and created_by != user_id:
            raise AuthorizationFailed("Only the template's creator can delete it", template=key)

    if not saved.remove(key, check):
        raise NotFound("Template not found", template=key)


__all__ = ["create_template", "delete_template", "get_template", "list_templates"]
