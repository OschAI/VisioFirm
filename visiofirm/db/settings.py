"""Small JSON settings stored in the database, by scope.

Policies an administrator edits at runtime -- an organisation's LLM gateway
rules, a project's class lock, the install's retention window -- rather than
deployment settings, which stay in :mod:`visiofirm.config`.
"""

from __future__ import annotations

import json

from pydantic import JsonValue
from sqlalchemy import (
    Connection,
    Integer,
    ScalarSelect,
    Select,
    and_,
    cast,
    delete,
    func,
    or_,
    select,
    update,
)

from visiofirm.db.engine import connection, insert_ignore, is_sqlite, transaction
from visiofirm.db.tables import _now, platform_setting, project

INSTALL = ("install", 0)
LAST_PROJECT_ID = "last_project_id"


def get(scope: str, scope_id: int, key: str, default: JsonValue = None) -> JsonValue:
    with connection() as conn:
        raw = conn.execute(
            select(platform_setting.c.value).where(
                platform_setting.c.scope == scope,
                platform_setting.c.scope_id == scope_id,
                platform_setting.c.key == key,
            )
        ).scalar_one_or_none()
    return default if raw is None else json.loads(raw)


def put(scope: str, scope_id: int, key: str, value: JsonValue) -> None:
    with transaction() as conn:
        _put_conn(conn, scope, scope_id, key, value)


def _put_conn(conn: Connection, scope: str, scope_id: int, key: str, value: JsonValue) -> None:
    """The last of several at once stays."""
    named = {"scope": scope, "scope_id": scope_id, "key": key}
    this = [platform_setting.c[column] == said for column, said in named.items()]
    if value is None:
        conn.execute(delete(platform_setting).where(*this))
        return
    given = {"value": json.dumps(value), "updated_at": _now()}
    change = update(platform_setting).where(*this).values(given)
    if conn.execute(change).rowcount:
        return
    if not conn.execute(insert_ignore(conn, platform_setting).values(named | given)).rowcount:
        conn.execute(change)  # somebody else was first this very moment


def drop(scope: str, scope_id: int, key: str, value: JsonValue) -> None:
    """Forget a setting, unless it has another value by now."""
    with transaction() as conn:
        conn.execute(
            delete(platform_setting).where(
                platform_setting.c.scope == scope,
                platform_setting.c.scope_id == scope_id,
                platform_setting.c.key == key,
                platform_setting.c.value == json.dumps(value),
            )
        )


def install_get(key: str, default: JsonValue = None) -> JsonValue:
    return get(*INSTALL, key, default)


def install_put(key: str, value: JsonValue) -> None:
    put(*INSTALL, key, value)


def grid_view_key(project_id: int) -> str:
    """The key of a person's own layout of one project's image browser."""
    return f"grid:{project_id}"


def forget_project_conn(conn: Connection, project_id: int) -> None:
    """Delete a project's settings and everyone's views of it, which no foreign key does."""
    conn.execute(
        delete(platform_setting).where(
            or_(
                and_(platform_setting.c.scope == "project", platform_setting.c.scope_id == project_id),
                and_(platform_setting.c.scope == "user", platform_setting.c.key == grid_view_key(project_id)),
            )
        )
    )
    if is_sqlite(conn):
        _put_conn(conn, *INSTALL, LAST_PROJECT_ID, max(project_id, conn.scalar(_last_project_id()) or 0))


def _last_project_id() -> Select[int]:
    return select(cast(platform_setting.c.value, Integer)).where(
        platform_setting.c.scope == INSTALL[0],
        platform_setting.c.scope_id == INSTALL[1],
        platform_setting.c.key == LAST_PROJECT_ID,
    )


def unused_project_id() -> ScalarSelect[int]:
    """An id no project ever had, for SQLite: it gives a deleted newest row's id to the next one."""
    return select(
        func.max(
            func.coalesce(func.max(project.c.id), 0), func.coalesce(_last_project_id().scalar_subquery(), 0)
        )
        + 1
    ).scalar_subquery()
