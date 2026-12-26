"""Personal display preferences, one set per account.

Stored as the values that differ from the defaults, so a default changed in a
later release reaches everyone who never touched it.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence

from pydantic import JsonValue, ValidationError

from visiofirm.db.users import get_account_store
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.account import Preferences
from visiofirm.schemas.shortcuts import Shortcuts
from visiofirm.services import shortcuts

# The keys are reset on their own, and what the app has shown a person is no setting of theirs.
KEPT_ON_RESET = ("shortcuts", "offer_tour", "tours_seen")


def load(user_id: int) -> Preferences:
    return _parse(get_account_store().preferences(user_id))


def _parse(raw: str | None) -> Preferences:
    if not raw:
        return Preferences()
    # A setting a later release removed is ignored, and one it narrowed falls
    # back to the defaults, rather than breaking every page.
    stored = {key: value for key, value in json.loads(raw).items() if key in Preferences.model_fields}
    try:
        found = Preferences.model_validate(stored)
    except ValidationError:
        return Preferences()
    return found.model_copy(update={"shortcuts": shortcuts.stored(found.shortcuts)})


def _change(user_id: int, edit: Callable[[Preferences], Preferences]) -> Preferences:
    """Store what ``edit`` makes of the person's preferences; of two changes made at once both are kept."""
    changed = Preferences()

    def stored(raw: str | None) -> str | None:
        nonlocal changed
        changed = edit(_parse(raw))
        own = changed.model_dump(exclude_defaults=True)
        return json.dumps(own) if own else None

    get_account_store().change_preferences(user_id, stored)
    return changed


def _merge(before: Preferences, changes: Mapping[str, JsonValue]) -> Preferences:
    try:
        merged = Preferences.model_validate({**before.model_dump(), **changes})
    except ValidationError as exc:
        raise ValidationFailed(
            "Invalid preferences",
            errors=exc.errors(include_url=False, include_context=False, include_input=False),
        ) from None
    if "shortcuts" in changes:
        merged = merged.model_copy(update={"shortcuts": shortcuts.check(merged.shortcuts, before.shortcuts)})
    return merged


def update_preferences(user_id: int, changes: Mapping[str, JsonValue]) -> Preferences:
    """Apply some settings and keep the rest; unknown names and bad values are refused."""
    return _change(user_id, lambda before: _merge(before, changes))


def get_shortcuts(user_id: int) -> Shortcuts:
    return shortcuts.view(user_id, load(user_id).shortcuts)


def set_shortcuts(user_id: int, own: Mapping[str, Sequence[str]]) -> Shortcuts:
    """Replace every key of the person's own; ``{}`` puts them all back."""
    values: dict[str, JsonValue] = {action: list(keys) for action, keys in own.items()}
    return shortcuts.view(user_id, update_preferences(user_id, {"shortcuts": values}).shortcuts)


def change_shortcuts(user_id: int, changes: Mapping[str, Sequence[str] | None]) -> Shortcuts:
    """Change some actions' keys and keep the rest; ``None`` puts an action back on its default."""

    def edit(before: Preferences) -> Preferences:
        own: dict[str, JsonValue] = {action: list(keys) for action, keys in before.shortcuts.items()}
        for action, keys in changes.items():
            if keys is None:
                own.pop(action, None)
            else:
                own[action] = list(keys)
        return _merge(before, {"shortcuts": own})

    return shortcuts.view(user_id, _change(user_id, edit).shortcuts)


def reset(user_id: int) -> Preferences:
    """Back to the defaults, except what ``KEPT_ON_RESET`` names."""
    return _change(user_id, lambda before: Preferences(**before.model_dump(include=set(KEPT_ON_RESET))))
