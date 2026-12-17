"""The template gallery: five built-in ``project.json`` templates plus saved custom ones."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import delete, insert, select

from visiofirm.actor import current
from visiofirm.db.engine import connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import _now, template
from visiofirm.errors import AuthorizationFailed, Conflict, NotFound, ValidationFailed
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schema.service import build_document, validate_template_document
from visiofirm.schema.templates import BUILTIN_BY_KEY
from visiofirm.schemas import TemplateCreate, TemplateOut
from visiofirm.services.columns import slug_key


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


def _out_row(row: Any) -> TemplateOut:
    return TemplateOut(
        key=row["key"],
        name=row["name"],
        description=row["description"],
        media=row["media"],
        builtin=bool(row["builtin"]),
        document=ProjectSchemaDocument.model_validate(json.loads(row["document"])),
        created_at=row["created_at"].isoformat() if isinstance(row["created_at"], datetime) else None,
    )


def _same_workspace(user_id: int | None, created_by: int | None) -> bool:
    """Whether a caller may see a custom template: its creator or a shared organisation.

    Not through a token limited to some projects: a template holds the classes
    and fields of whichever project it was saved from.
    """
    if user_id is None:
        return True
    if current().projects is not None:
        return False
    if created_by is None:
        return False
    if created_by == user_id:
        return True
    try:
        from visiofirm.db.accounts import get_account_store

        store = get_account_store()
        theirs = {org.org_id for org, _role in store.organisations_for(user_id)}
        mine = {org.org_id for org, _role in store.organisations_for(created_by)}
    except Exception:  # noqa: BLE001 - no account store in a bare repository
        return False
    return bool(theirs & mine)


def list_templates(user_id: int | None = None) -> list[TemplateOut]:
    out = [_out_builtin(key) for key in BUILTIN_BY_KEY]
    with connection() as conn:
        rows = conn.execute(select(template).order_by(template.c.name, template.c.id)).mappings().all()
    out.extend(_out_row(row) for row in rows if _same_workspace(user_id, row["created_by"]))
    return out


def get_template(key: str, *, user_id: int | None = None) -> TemplateOut:
    if key in BUILTIN_BY_KEY:
        return _out_builtin(key)
    with connection() as conn:
        row = conn.execute(select(template).where(template.c.key == key)).mappings().first()
    if row is None or not _same_workspace(user_id, row["created_by"]):
        raise NotFound("Template not found", template=key)
    return _out_row(row)


def create_template(
    body: TemplateCreate,
    *,
    user_id: int | None = None,
    source_repo: ProjectRepository | None = None,
) -> TemplateOut:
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
        document = build_document(source_repo)
        media = source_repo.setup_type.media
    validate_template_document(document, media)
    document = document.model_copy(update={"version": 1, "media": media, "setup_type": None})

    with transaction() as conn:
        existing_keys = {row for row in conn.execute(select(template.c.key)).scalars()} | set(BUILTIN_BY_KEY)
        if body.key:
            key = body.key
            if key in existing_keys:
                raise Conflict("A template with this key already exists", template=key)
        else:
            base = slug_key(body.name)
            key = base
            counter = 2
            while key in existing_keys:
                key = f"{base[:58]}-{counter}"
                counter += 1
        document = document.model_copy(update={"version": 1})
        row_id = conn.execute(
            insert(template).values(
                key=key,
                name=body.name,
                description=body.description,
                media=media,
                document=json.dumps(
                    document.model_dump(mode="json", exclude_none=True), separators=(",", ":")
                ),
                builtin=False,
                created_by=user_id,
                created_at=_now(),
            )
        ).inserted_primary_key[0]
        row = conn.execute(select(template).where(template.c.id == row_id)).mappings().one()
    return _out_row(row)


def delete_template(key: str, *, user_id: int | None = None) -> None:
    if key in BUILTIN_BY_KEY:
        raise Conflict("Built-in templates cannot be deleted", template=key)
    with transaction() as conn:
        found = (
            conn.execute(select(template.c.id, template.c.created_by).where(template.c.key == key))
            .mappings()
            .first()
        )
        if found is None or (user_id is not None and not _same_workspace(user_id, found["created_by"])):
            raise NotFound("Template not found", template=key)
        if user_id is not None and found["created_by"] is not None and found["created_by"] != user_id:
            raise AuthorizationFailed("Only the template's creator can delete it", template=key)
        conn.execute(delete(template).where(template.c.key == key))


__all__ = ["create_template", "delete_template", "get_template", "list_templates"]
