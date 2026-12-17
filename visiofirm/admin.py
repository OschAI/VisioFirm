"""Install administrators: who may change install-wide policy and see the console.

Kept as an install setting rather than a role column so it costs no schema
change. Unset, the first account on the install is the administrator, which is
what a single-user laptop install expects.

An organisation owner is not an administrator: owners manage their members,
administrators the install. Every refusal here is an :class:`AdminRequired`
saying exactly why, so a script or an agent can tell "ask an administrator"
from "use a token with the admin scope".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import get_args

from visiofirm import events, settings_store, twofactor
from visiofirm.actor import current
from visiofirm.domain import SignupMode
from visiofirm.errors import AdminRequired, Conflict, TwoFactorRequired

ADMINS = "install_admins"
# Off by default: an MCP agent holding an administrator's token still gets no
# console tools until an administrator says agents may administer.
AGENTS_ADMINISTER = "agents_may_administer"
SIGNUP = "signup_policy"
REQUIRE_TWO_FACTOR = "require_two_factor"

SIGNUP_MODES: tuple[SignupMode, ...] = get_args(SignupMode)


@dataclass(frozen=True, slots=True)
class SignupPolicy:
    mode: SignupMode
    require_two_factor: bool


def admins() -> list[int]:
    configured = settings_store.install_get(ADMINS)
    if configured:
        return [int(i) for i in configured]
    from visiofirm.db.accounts import get_account_store

    users = get_account_store().users()
    return [users[0].id] if users else []


def is_admin(user_id: int) -> bool:
    return user_id in admins()


def agents_may_administer() -> bool:
    return bool(settings_store.install_get(AGENTS_ADMINISTER, False))


def _refusal(user_id: int) -> AdminRequired | None:
    if not is_admin(user_id):
        return AdminRequired("Only an install administrator can do this", reason="not_admin")
    who = current()
    if who.scopes is not None and "admin" not in who.scopes:
        return AdminRequired("This token lacks the admin scope", reason="token_scope")
    if who.projects is not None:
        return AdminRequired(
            "This token is limited to some projects; the console reaches every one", reason="token_projects"
        )
    if who.is_agent and not agents_may_administer():
        return AdminRequired(
            "Agents may not use administrator tools on this install; an administrator can allow it",
            reason="agents_off",
        )
    return None


def may_administer(user_id: int) -> bool:
    """Whether the current caller would pass :func:`require_admin`: what decides if admin tools are listed."""
    return _refusal(user_id) is None


def require_admin(user_id: int) -> None:
    """Refuse anyone but an administrator acting with the admin scope, and agents unless allowed.

    A token is checked against its owner as they are now: one made by an
    administrator stops working for the console the moment they stop being one.
    """
    refusal = _refusal(user_id)
    if refusal is not None:
        raise refusal
    who = current()
    if "token_id" in who.extra:
        events.emit("admin.token_used", target=str(who.extra["token_id"]))


def signup_policy() -> SignupPolicy:
    stored = settings_store.install_get(SIGNUP, "open")
    mode = next((m for m in SIGNUP_MODES if m == stored), "open")
    return SignupPolicy(mode, bool(settings_store.install_get(REQUIRE_TWO_FACTOR, False)))


# What an account without two-step sign-in may still reach when the install
# requires it: the page and the API calls that set it up, and signing out.
# Not /api/v1/me/tokens: a token minted now would skip the requirement.
TWO_FACTOR_SETUP = (
    "/settings/security",
    "/auth/",
    "/api/v1/me/2fa",
    "/api/v1/me/password",
    "/api/v1/me/sessions",
    "/api/v1/me/preferences",
    "/api/v1/me/shortcuts",
)


def require_two_factor_setup(user_id: int, path: str) -> None:
    """Refuse a signed-in browser everything but setting up two-step sign-in, when the install requires it."""
    required = bool(settings_store.install_get(REQUIRE_TWO_FACTOR, False))
    if path == "/api/v1/me" or path.startswith(TWO_FACTOR_SETUP) or not required:
        return
    if not twofactor.status(user_id).enabled:
        raise TwoFactorRequired(
            "This install requires two-step sign-in: set it up under Settings > Security first"
        )


def set_signup_policy(mode: SignupMode, require_two_factor: bool | None = None) -> SignupPolicy:
    """Change who may sign up; the two-step rule changes only when it is given."""
    settings_store.install_put(SIGNUP, mode)
    if require_two_factor is not None:
        settings_store.install_put(REQUIRE_TWO_FACTOR, require_two_factor)
    policy = signup_policy()
    events.emit("settings.signup", mode=policy.mode, require_two_factor=policy.require_two_factor)
    return policy


def set_agents_may_administer(allowed: bool) -> None:
    settings_store.install_put(AGENTS_ADMINISTER, allowed)
    events.emit("settings.agents_administer", enabled=allowed)


def set_admins(user_ids: list[int]) -> None:
    chosen = sorted(set(user_ids))
    if not chosen:
        raise Conflict("Keep at least one administrator")
    before = set(admins())
    settings_store.install_put(ADMINS, chosen)
    for user_id in sorted(set(chosen) - before):
        events.emit("user.admin_granted", target=str(user_id))
    for user_id in sorted(before - set(chosen)):
        events.emit("user.admin_revoked", target=str(user_id))


def set_admin(user_id: int, admin: bool) -> None:
    """Make one account an administrator, or stop it being one; the last one stays."""
    current_admins = set(admins())
    set_admins(sorted(current_admins | {user_id} if admin else current_admins - {user_id}))
