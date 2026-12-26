"""How long incidents are kept, and how many times each."""

from __future__ import annotations

from visiofirm.db import settings as settings_store
from visiofirm.schemas.incidents import (
    IncidentSettings,
    IncidentSettingsUpdate,
)

SETTINGS_KEY = "incidents"


def policy() -> IncidentSettings:
    stored = settings_store.install_get(SETTINGS_KEY)
    return IncidentSettings.model_validate(stored if isinstance(stored, dict) else {})


def set_policy(changes: IncidentSettingsUpdate) -> IncidentSettings:
    value = policy().model_copy(update=changes.model_dump(exclude_none=True))
    settings_store.install_put(SETTINGS_KEY, value.model_dump())
    return value
