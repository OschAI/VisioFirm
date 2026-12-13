"""Install administrators: who may change install-wide policy.

Kept as an install setting rather than a role column so it costs no schema
change. Unset, the first account on the install is the administrator, which is
what a single-user laptop install expects.
"""

from __future__ import annotations

from visiofirm import settings_store
from visiofirm.actor import require_scope
from visiofirm.errors import AuthorizationFailed


def admins() -> list[int]:
    configured = settings_store.install_get("install_admins")
    if configured:
        return [int(i) for i in configured]
    from visiofirm.db.accounts import get_account_store

    users = get_account_store().users()
    return [users[0].id] if users else []


def is_admin(user_id: int) -> bool:
    return user_id in admins()


def require_admin(user_id: int) -> None:
    if not is_admin(user_id):
        raise AuthorizationFailed("Only an install administrator can do this")
    require_scope("admin")


def set_admins(user_ids: list[int]) -> None:
    settings_store.install_put("install_admins", sorted(set(user_ids)))
