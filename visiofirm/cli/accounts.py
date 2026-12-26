"""Accounts and workspaces from the command line.

A server with no browser still needs a first account, a password reset, a way
back in for someone who lost their authenticator, and a way to see who can
reach what -- the things an operator actually does.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from contextlib import contextmanager

from visiofirm import audit, events
from visiofirm.accounts import sessions, twofactor
from visiofirm.accounts.passwords import check_new_password, hash_password
from visiofirm.accounts.user import (
    UserUpdate,
    check_new_account,
    init_db,
    is_username_of_another,
    update_user,
)
from visiofirm.cli import console
from visiofirm.cli.arguments import Commands, group
from visiofirm.cli.whole import to_the_end
from visiofirm.core.actor import acting_as
from visiofirm.db.organisations import Role, get_organisation_store
from visiofirm.db.users import Account, AccountStore, get_account_store
from visiofirm.errors import ValidationFailed, VisioFirmError
from visiofirm.services import organisations


def _accounts() -> AccountStore:
    init_db()
    return get_account_store()


@contextmanager
def _audited() -> Iterator[None]:
    """What the operator changes in here is in the audit trail, as done from the command line."""
    audit.install()
    with acting_as(channel="cli"):
        yield


def _find(identifier: str) -> Account | None:
    found = _accounts().named(identifier)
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
            for a in _accounts().users()
        ],
    )
    return 0


def add_user(args: argparse.Namespace) -> int:
    store = _accounts()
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
    try:
        check_new_account(username, email, password)
    except ValidationFailed as exc:
        console.error(exc.detail)
        return 2

    user_id = (
        None
        if is_username_of_another(email)
        else store.create_user(
            first_name=first_name,
            last_name=last_name,
            username=username,
            email=email,
            password_hash=hash_password(password),
            company=company,
        )
    )
    if user_id is None:
        console.error(f"'{username}' or '{email}' is already taken.")
        return 1

    workspace = get_organisation_store().personal_organisation(user_id, username)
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
    try:
        check_new_password(password)
    except ValidationFailed as exc:
        console.error(exc.detail)
        return 2
    with to_the_end():
        update_user(user.id, UserUpdate(password=password))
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
    with _audited():
        events.emit("user.sign_out_everywhere", target=user.username)
    return 0


def reset_two_factor(args: argparse.Namespace) -> int:
    user = _find(args.user)
    if user is None:
        return 1
    if not twofactor.status(user.id).enabled:
        console.info(f"'{user.username}' does not use two-step sign-in.")
        return 0
    twofactor.disable(user.id)
    with _audited():
        events.emit("user.reset_two_factor", target=user.username)
    console.success(f"Two-step sign-in is off for '{user.username}'; their recovery codes are void.")
    console.hint(
        "They sign in with their password and can set up a new authenticator under Settings > Security."
    )
    return 0


def enable(args: argparse.Namespace) -> int:
    """Let an account sign in again that an administrator disabled."""
    user = _find(args.user)
    if user is None:
        return 1
    if not user.disabled:
        console.info(f"'{user.username}' is not disabled.")
        return 0
    _accounts().set_disabled(user.id, False)
    with _audited():
        events.emit("user.enable", target=user.username)
    console.success(f"Enabled '{user.username}': it can sign in again.")
    return 0


def rotate_key(args: argparse.Namespace) -> int:
    user = _find(args.user)
    if user is None:
        return 1
    console.success(f"New API key for '{user.username}':")
    console.info(_accounts().rotate_api_key(user.id))
    console.hint("The previous key stopped working just now.")
    return 0


def list_workspaces(args: argparse.Namespace) -> int:
    console.heading("Workspaces")
    rows = []
    for user in _accounts().users():
        for org, role in get_organisation_store().organisations_for(user.id):
            rows.append(
                [org.slug, org.name, "personal" if org.personal else "shared", user.username, str(role)]
            )
    console.table(["Slug", "Name", "Kind", "Member", "Role"], sorted(rows))
    return 0


def invite(args: argparse.Namespace) -> int:
    user = _find(args.user)
    if user is None:
        return 1
    role = Role(args.role)
    try:
        org = get_organisation_store().organisation_by_slug(args.workspace)
        with _audited():
            before = organisations.set_role(org, user, role)
    except VisioFirmError as exc:
        console.error(exc.detail)
        return 1
    if before is role:
        console.info(f"'{user.username}' is already {role} of '{org.name}'.")
    else:
        console.success(f"'{user.username}' is now {role} of '{org.name}'.")
    return 0


def remove(args: argparse.Namespace) -> int:
    user = _find(args.user)
    if user is None:
        return 1
    try:
        org = get_organisation_store().organisation_by_slug(args.workspace)
        with _audited():
            organisations.remove_member(org, user)
    except VisioFirmError as exc:
        console.error(exc.detail)
        return 1
    console.success(f"'{user.username}' no longer belongs to '{org.name}'. Its projects stay.")
    return 0


def add_commands(sub: Commands) -> None:
    actions = group(sub, "users", "Manage accounts.")
    actions.add_parser("list", help="Every account on this install.").set_defaults(run=list_users)

    add = actions.add_parser("add", help="Create an account and its personal workspace.")
    add.add_argument("--username")
    add.add_argument("--email")
    add.add_argument("--password", help="Omit to be prompted without echo.")
    add.add_argument("--first-name")
    add.add_argument("--last-name")
    add.add_argument("--company", default="")
    add.add_argument("--api-key", action="store_true", help="Also issue an API key.")
    add.set_defaults(run=add_user)

    passwd = actions.add_parser("passwd", help="Set an account's password and sign it out everywhere.")
    passwd.add_argument("user", help="Username or email.")
    passwd.add_argument("--password", help="Omit to be prompted without echo.")
    passwd.set_defaults(run=set_password)

    out = actions.add_parser("sign-out", help="End every browser session of an account.")
    out.add_argument("user", help="Username or email.")
    out.set_defaults(run=sign_out)

    again = actions.add_parser("enable", help="Let an account sign in again that was disabled.")
    again.add_argument("user", help="Username or email.")
    again.set_defaults(run=enable)

    reset = actions.add_parser(
        "reset-2fa", help="Turn two-step sign-in off for someone who lost their authenticator."
    )
    reset.add_argument("user", help="Username or email.")
    reset.set_defaults(run=reset_two_factor)

    key = actions.add_parser("api-key", help="Issue a new API key, invalidating the old one.")
    key.add_argument("user", help="Username or email.")
    key.set_defaults(run=rotate_key)

    actions = group(sub, "workspaces", "Manage workspaces and who belongs to them.")
    actions.add_parser("list", help="Every workspace and its members.").set_defaults(run=list_workspaces)
    joining = actions.add_parser("invite", help="Add an account to a workspace.")
    joining.add_argument("workspace", help="Workspace slug, from `workspaces list`.")
    joining.add_argument("user", help="Username or email.")
    joining.add_argument("--role", choices=["owner", "editor", "viewer"], default="editor")
    joining.set_defaults(run=invite)
    leaving = actions.add_parser("remove", help="Take an account out of a workspace. The projects stay.")
    leaving.add_argument("workspace", help="Workspace slug, from `workspaces list`.")
    leaving.add_argument("user", help="Username or email.")
    leaving.set_defaults(run=remove)
