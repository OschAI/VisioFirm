# Written by tools/sync_sdk.py from visiofirm/sdk/aio_me.py: edit that file, then run the script again.
"""The account a client is signed in as: ``vf.me()`` and its own keyboard shortcuts, ``vf.me.shortcuts``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from pydantic import JsonValue

from visiofirm.schemas import Account, Shortcuts
from visiofirm.sdk.models import one

if TYPE_CHECKING:
    from visiofirm.sdk.client import Client

#: An action's keys: one, several, or None for its default.
Keys = str | Sequence[str] | None


def _body(changes: Mapping[str, Keys]) -> dict[str, JsonValue]:
    shortcuts: dict[str, JsonValue] = {
        action: [keys] if isinstance(keys, str) else None if keys is None else list(keys)
        for action, keys in changes.items()
    }
    return {"shortcuts": shortcuts}


class MyShortcuts:
    """Your keys for the editors' actions, by action id (``tool.rect``, ``image.next``...)."""

    def __init__(self, client: Client) -> None:
        self._client = client

    def get(self) -> Shortcuts:
        """Every action with its keys and default, your own changes, and where a class takes one of them."""
        return one(Shortcuts, self._client._call("GET", "/me/shortcuts"))

    def set(self, changes: Mapping[str, Keys]) -> Shortcuts:
        """Change some actions and keep the rest: ``set({"tool.rect": "x", "image.next": ["right", "d"]})``.

        ``[]`` leaves an action without a key, ``None`` puts its default back.
        A key another action has, or one the browser keeps, is refused.
        """
        return one(Shortcuts, self._client._call("PATCH", "/me/shortcuts", json=_body(changes)))

    def reset(self, *actions: str) -> Shortcuts:
        """Put the actions named back on their default keys; every action when none is named."""
        if actions:
            return self.set(dict.fromkeys(actions))
        return one(Shortcuts, self._client._call("PUT", "/me/shortcuts", json=_body({})))


class Me:
    """The signed-in account: ``vf.me()`` reads it, ``vf.me.shortcuts`` is its keyboard."""

    def __init__(self, client: Client) -> None:
        self._client = client
        self.shortcuts = MyShortcuts(client)

    def __call__(self) -> Account:
        return one(Account, self._client._call("GET", "/me"))
