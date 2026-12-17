# tools/sync_sdk.py writes me.py from this file: run it after a change here.
"""The account a client is signed in as: ``await vf.me()`` and its own keyboard shortcuts, ``vf.me.shortcuts``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from pydantic import JsonValue

from visiofirm.schemas import Account, Shortcuts
from visiofirm.sdk.models import one

if TYPE_CHECKING:
    from visiofirm.sdk.aio import AsyncClient

#: An action's keys: one, several, or None for its default.
Keys = str | Sequence[str] | None


def _body(changes: Mapping[str, Keys]) -> dict[str, JsonValue]:
    shortcuts: dict[str, JsonValue] = {
        action: [keys] if isinstance(keys, str) else None if keys is None else list(keys)
        for action, keys in changes.items()
    }
    return {"shortcuts": shortcuts}


class AsyncMyShortcuts:
    """Your keys for the editors' actions, by action id (``tool.rect``, ``image.next``...)."""

    def __init__(self, client: AsyncClient) -> None:
        self._client = client

    async def get(self) -> Shortcuts:
        """Every action with its keys and default, your own changes, and where a class takes one of them."""
        return one(Shortcuts, await self._client._call("GET", "/me/shortcuts"))

    async def set(self, changes: Mapping[str, Keys]) -> Shortcuts:
        """Change some actions and keep the rest: ``set({"tool.rect": "x", "image.next": ["right", "d"]})``.

        ``[]`` leaves an action without a key, ``None`` puts its default back.
        A key another action has, or one the browser keeps, is refused.
        """
        return one(Shortcuts, await self._client._call("PATCH", "/me/shortcuts", json=_body(changes)))

    async def reset(self, *actions: str) -> Shortcuts:
        """Put the actions named back on their default keys; every action when none is named."""
        if actions:
            return await self.set(dict.fromkeys(actions))
        return one(Shortcuts, await self._client._call("PUT", "/me/shortcuts", json=_body({})))


class AsyncMe:
    """The signed-in account: ``await vf.me()`` reads it, ``vf.me.shortcuts`` is its keyboard."""

    def __init__(self, client: AsyncClient) -> None:
        self._client = client
        self.shortcuts = AsyncMyShortcuts(client)

    async def __call__(self) -> Account:
        return one(Account, await self._client._call("GET", "/me"))
