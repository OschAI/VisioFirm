"""The endpoints of language models that people and organisations saved, their keys as they were given: encrypted."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import ColumnElement, delete, insert, select, update

from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import llm_provider
from visiofirm.errors import NotFound


@dataclass(frozen=True, slots=True)
class Endpoint:
    id: int
    user_id: int | None
    name: str
    base_url: str
    model: str
    api_key: str | None
    vision: bool
    inside: bool | None


def _stored(of: ColumnElement[bool]) -> list[Endpoint]:
    with connection() as conn:
        rows = conn.execute(select(llm_provider).where(of).order_by(llm_provider.c.id)).all()
    return [
        Endpoint(
            id=row.id,
            user_id=row.user_id,
            name=row.name,
            base_url=row.base_url,
            model=row.model,
            api_key=row.api_key,
            vision=bool(row.vision),
            inside=row.inside,
        )
        for row in rows
    ]


def of_user(user_id: int) -> list[Endpoint]:
    return _stored(llm_provider.c.user_id == user_id)


def of_organisations(org_ids: Collection[int]) -> list[Endpoint]:
    return _stored(llm_provider.c.org_id.in_(org_ids)) if org_ids else []


def add(**values: str | int | bool | None) -> int:
    with transaction() as conn:
        made = conn.execute(insert(llm_provider).values(**values)).inserted_primary_key
    if made is None:
        raise RuntimeError("The database gave the new endpoint no id")
    return int(made[0])


def _owned(endpoint_id: int, owner: dict[str, int]) -> list[ColumnElement[bool]]:
    """The endpoint, if ``owner`` (``{"user_id": ...}`` or ``{"org_id": ...}``) holds it."""
    return [llm_provider.c.id == endpoint_id, *(llm_provider.c[k] == v for k, v in owner.items())]


def change(endpoint_id: int, owner: dict[str, int], values: dict[str, str | bool | None]) -> None:
    with transaction() as conn:
        # The id is set to itself, as an update needs a column and the caller may change nothing.
        changed = update(llm_provider).where(*_owned(endpoint_id, owner)).values(id=endpoint_id, **values)
        if conn.execute(changed).rowcount == 0:
            raise NotFound("No such LLM endpoint", provider_id=endpoint_id)


def remove(endpoint_id: int, owner: dict[str, int]) -> None:
    with transaction() as conn:
        if conn.execute(delete(llm_provider).where(*_owned(endpoint_id, owner))).rowcount == 0:
            raise NotFound("No such LLM endpoint", provider_id=endpoint_id)
