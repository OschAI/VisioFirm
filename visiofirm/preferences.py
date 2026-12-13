"""Personal display preferences, one set per account.

Stored as the values that differ from the defaults, so a default changed in a
later release reaches everyone who never touched it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from pydantic import JsonValue, ValidationError
from sqlalchemy import select, update

from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import users
from visiofirm.errors import ValidationFailed
from visiofirm.schemas import Preferences


def load(user_id: int) -> Preferences:
    with connection() as conn:
        raw = conn.execute(select(users.c.preferences).where(users.c.id == user_id)).scalar_one_or_none()
    if not raw:
        return Preferences()
    # A setting a later release removed is ignored, and one it narrowed falls
    # back to the defaults, rather than breaking every page.
    stored = {key: value for key, value in json.loads(raw).items() if key in Preferences.model_fields}
    try:
        return Preferences.model_validate(stored)
    except ValidationError:
        return Preferences()


def update_preferences(user_id: int, changes: Mapping[str, JsonValue]) -> Preferences:
    """Apply some settings and keep the rest; unknown names and bad values are refused."""
    try:
        merged = Preferences.model_validate({**load(user_id).model_dump(), **changes})
    except ValidationError as exc:
        raise ValidationFailed(
            "Invalid preferences", errors=exc.errors(include_url=False, include_context=False)
        ) from None
    _store(user_id, merged)
    return merged


def reset(user_id: int) -> Preferences:
    _store(user_id, Preferences())
    return Preferences()


def _store(user_id: int, preferences: Preferences) -> None:
    changed = preferences.model_dump(exclude_defaults=True)
    with transaction() as conn:
        conn.execute(
            update(users)
            .where(users.c.id == user_id)
            .values(preferences=json.dumps(changed) if changed else None)
        )
