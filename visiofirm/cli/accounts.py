"""Accounts and workspaces from the command line.

A server with no browser still needs a first account, a password reset, a way
back in for someone who lost their authenticator, and a way to see who can
reach what -- the things an operator actually does.
"""

from __future__ import annotations

import argparse

from visiofirm import audit, events, sessions, twofactor
from visiofirm.actor import acting_as
from visiofirm.cli import console
from visiofirm.db.accounts import Account, AccountStore, Role, UserUpdate, get_account_store
from visiofirm.errors import VisioFirmError
from visiofirm.models.user import init_db


def _store() -> AccountStore:
    init_db()
    return get_account_store()


def _audited(action: str, target: str, *, org_id: int | None = None, **details: object) -> None:
    """Record an operator's change in the audit trail, as done from the command line."""
    audit.install()
    with acting_as(channel="cli"):
        events.emit(action, org_id=org_id, target=target, **details)


def _find(identifier: str) -> Account | None:
    store = _store()
    found = store.by_username(identifier) or store.by_email(identifier)
    if found is None:
        console.error(f"No account for '{identifier}' (tried username and email).")
    return found


def list_users(args: argparse.Namespace) -> int:
    console.heading("Accounts")
    console.table(
        ["ID", "Username", "Email", "Name", "Company", "API key", "Two-step"],
        [
            [
                a.id,
                a.username,
                a.email,
                f"{a.first_name} {a.last_name}".strip(),
                a.company,
                "set" if a.api_key else "—",
                "on" if twofactor.status(a.id).enabled else "—",
            ]
            for a in _store().users()
        ],
    )
    return 0


def add_user(args: argparse.Namespace) -> int:
    store = _store()
    # Without a terminal there is no one to ask: the names fall back to the defaults the prompts offer.
    asking = console.interactive()
    if not asking and not (args.username and args.email):
        console.error("Without a terminal, give --username and --email.")
        return 2
    username = args.username or console.ask("Username")
    email = args.email or console.ask("Email")
    first_name = args.first_name or (
        console.ask("First name", username.title()) if asking else username.title()
    )
    last_name = args.last_name or (console.ask("Last name", "") if asking else "")
    company = args.company or ""
    password = args.password or console.secret("Password")
    if not password:
        console.error("A password is required.")
        return 2

    user_id = store.create_user(
        first_name=first_name,
        last_name=last_name,
        username=username,
        email=email,
        password=password,
        company=company,
    )
    if user_id is None:
        console.error(f"'{username}' or '{email}' is already taken.")
        return 1

    workspace = store.personal_organisation(user_id, username)
    console.success(f"Created '{username}' (id {user_id}) with workspace '{workspace.slug}'.")
    if args.api_key:
        console.info(f"API key: {store.rotate_api_key(user_id)}")
    return 0


def set_password(args: argparse.Namespace) -> int:
    user = _find(args.user)
    if user is None:
        return 1
    password = args.password or console.secret(f"New password for {user.username}")
    if not password:
        console.error("A password is required.")
        return 2
    _store().update_user(user.id, UserUpdate(password=password))
    signed_out = sessions.revoke_all(user.id)
    console.success(
        f"Password updated for '{user.username}' ({user.email}); signed out of {signed_out} sessions."
    )
    return 0


def sign_out(args: argparse.Namespace) -> int:
    user = _find(args.user)
    if user is None:
        return 1
    console.success(f"Signed '{user.username}' out of {sessions.revoke_all(user.id)} sessions.")
    _audited("user.sign_out_everywhere", user.username)
    return 0


def reset_two_factor(args: argparse.Namespace) -> int:
    user = _find(args.user)
    if user is None:
        return 1
    if not twofactor.status(user.id).enabled:
        console.info(f"'{user.username}' does not use two-step sign-in.")
        return 0
    twofactor.disable(user.id)
    _audited("user.reset_two_factor", user.username)
    console.success(f"Two-step sign-in is off for '{user.username}'; their recovery codes are void.")
    console.hint(
        "They sign in with their password and can set up a new authenticator under Settings > Security."
    )
    return 0


def rotate_key(args: argparse.Namespace) -> int:
    user = _find(args.user)
    if user is None:
        return 1
    console.success(f"New API key for '{user.username}':")
    console.info(_store().rotate_api_key(user.id))
    console.hint("The previous key stopped working just now.")
    return 0


def list_workspaces(args: argparse.Namespace) -> int:
    store = _store()
    console.heading("Workspaces")
    rows = []
    for user in store.users():
        for org, role in store.organisations_for(user.id):
            rows.append(
                [org.slug, org.name, "personal" if org.personal else "shared", user.username, str(role)]
            )
    console.table(["Slug", "Name", "Kind", "Member", "Role"], sorted(rows))
    return 0


def invite(args: argparse.Namespace) -> int:
    user = _find(args.user)
    if user is None:
        return 1
    store = _store()
    try:
        org = store.organisation_by_slug(args.workspace)
        store.add_member(org.org_id, user.id, Role(args.role))
    except VisioFirmError as exc:
        console.error(exc.detail)
        return 1
    _audited("member.added", user.username, org_id=org.org_id, role=args.role)
    console.success(f"'{user.username}' is now {args.role} of '{org.name}'.")
    return 0
