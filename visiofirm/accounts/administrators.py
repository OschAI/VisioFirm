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

from collections.abc import Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import get_args

from visiofirm import events
from visiofirm.accounts.twofactor import REQUIRE_TWO_FACTOR
from visiofirm.core import netguard
from visiofirm.core.actor import current
from visiofirm.db import settings as settings_store
from visiofirm.db.engine import atomic
from visiofirm.db.users import get_account_store
from visiofirm.domain import SignupMode
from visiofirm.errors import AdminRequired, Conflict

ADMINS = "install_admins"
# Off by default: an MCP agent holding an administrator's token still gets no
# console tools until an administrator says agents may administer.
AGENTS_ADMINISTER = "agents_may_administer"
SIGNUP = "signup_policy"

SIGNUP_MODES: tuple[SignupMode, ...] = get_args(SignupMode)


@dataclass(frozen=True, slots=True)
class SignupPolicy:
    mode: SignupMode
    require_two_factor: bool


def admins() -> list[int]:
    configured = settings_store.install_get(ADMINS)
    if isinstance(configured, list) and configured:
        return [user_id for user_id in configured if isinstance(user_id, int)]
    users = get_account_store().users()
    return [users[0].id] if users else []


def is_admin(user_id: int) -> bool:
    return user_id in admins()


def may_lead_inside(url: str) -> bool:
    """What to keep with an address the caller saves: whether it may lead to the server's own network.

    It may when it does now. One that leads nowhere yet may only when an administrator saves it.
    """
    inside = netguard.leads_inside(url)
    if inside is None:
        who = current().user_id
        return who is not None and is_admin(who)
    return inside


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
    mode: SignupMode = next((m for m in SIGNUP_MODES if m == stored), "open")
    return SignupPolicy(mode, bool(settings_store.install_get(REQUIRE_TWO_FACTOR, False)))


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


@contextmanager
def keeping_one() -> Iterator[None]:
    """For a change of who is an administrator, or of whether one can sign in.

    It is taken back when nobody would be left who is both, and no other such change comes in between.
    """
    accounts = get_account_store()
    with atomic():
        held: list[int] = []
        while (now := admins()) != held:  # others were chosen while this one waited
            accounts.hold(now)
            held = now
        yield
        if all(account.disabled for account in accounts.by_ids(admins())):
            raise Conflict("Keep at least one administrator who can sign in")


def set_admins(user_ids: Collection[int]) -> None:
    with keeping_one():
        _choose(set(user_ids))


def _choose(chosen: set[int]) -> None:
    if not chosen:  # stored, it would stand for the first account
        raise Conflict("Keep at least one administrator who can sign in")
    before = set(admins())
    settings_store.install_put(ADMINS, [*sorted(chosen)])
    for user_id in sorted(chosen - before):
        events.emit("user.admin_granted", target=str(user_id))
    for user_id in sorted(before - chosen):
        events.emit("user.admin_revoked", target=str(user_id))


def set_admin(user_id: int, admin: bool) -> None:
    """Make one account an administrator, or stop it being one."""
    with keeping_one():
        _choose(set(admins()) | {user_id} if admin else set(admins()) - {user_id})
