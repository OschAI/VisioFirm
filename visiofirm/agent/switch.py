"""Whether agents may work here at all.

One switch for the install and, when a plugin adds it, one per
organisation. Off means no chat panel and no ``/agent/tools`` -- which is
what the MCP server calls -- so a company that wants no AI near its data has a
single place to say so.
"""

from __future__ import annotations

from visiofirm.db import settings as settings_store
from visiofirm.errors import AuthorizationFailed

KEY = "agents_enabled"


def install_enabled() -> bool:
    return bool(settings_store.install_get(KEY, True))


def org_enabled(org_id: int | None) -> bool:
    if org_id is None:
        return True
    return bool(settings_store.get("org", org_id, KEY, True))


def require_enabled(org_id: int | None = None) -> None:
    if not install_enabled():
        raise AuthorizationFailed("Agents are turned off on this VisioFirm install", setting=KEY)
    if not org_enabled(org_id):
        raise AuthorizationFailed("Agents are turned off for this workspace", setting=KEY)
