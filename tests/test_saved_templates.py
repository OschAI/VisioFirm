"""Templates that people save."""

from __future__ import annotations

import uuid
from collections.abc import Collection

import pytest

from visiofirm.db import templates as saved
from visiofirm.db.schema import migrate
from visiofirm.errors import Conflict, ValidationFailed


def _add(key: str, *later: str) -> str:
    """The key it got, of one who was told these keys are free, one after the other."""
    keys = iter((key, *later))

    def choose(_taken: Collection[str]) -> str:
        found = next(keys, None)
        if found is None:
            raise Conflict("A template with this key already exists", template=key)
        return found

    made = saved.add(choose, name="Cars", description="", media="image", document="{}", created_by=None)
    return made.key


def test_of_two_saved_at_once_the_second_gets_another_key() -> None:
    """Both were told that the key is free, and one was stored first."""
    migrate()
    key = f"cars-{uuid.uuid4().hex[:8]}"
    assert _add(key) == key
    assert _add(key, f"{key}-2") == f"{key}-2"
    with pytest.raises(Conflict):
        _add(key)


def test_one_that_never_finds_a_free_key_is_told_so() -> None:
    migrate()
    key = f"cars-{uuid.uuid4().hex[:8]}"
    _add(key)
    with pytest.raises((Conflict, ValidationFailed)):
        _add(key, *[key] * 20)
