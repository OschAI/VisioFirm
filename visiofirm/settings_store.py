"""Small JSON settings stored in the database, by scope.

Policies an administrator edits at runtime -- an organisation's LLM gateway
rules, a project's class lock, the install's retention window -- rather than
deployment settings, which stay in :mod:`visiofirm.config`.
"""

from __future__ import annotations

import json

from pydantic import JsonValue
from sqlalchemy import delete, select

from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import _now, platform_setting

INSTALL = ("install", 0)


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
        conn.execute(
            delete(platform_setting).where(
                platform_setting.c.scope == scope,
                platform_setting.c.scope_id == scope_id,
                platform_setting.c.key == key,
            )
        )
        if value is not None:
            conn.execute(
                platform_setting.insert().values(
                    scope=scope, scope_id=scope_id, key=key, value=json.dumps(value), updated_at=_now()
                )
            )


def install_get(key: str, default: JsonValue = None) -> JsonValue:
    return get(*INSTALL, key, default)


def install_put(key: str, value: JsonValue) -> None:
    put(*INSTALL, key, value)
