"""Accounts and workspaces from the command line.

A server with no browser still needs a first account, a password reset and a
way to see who can reach what -- the three things an operator actually does.
"""

from __future__ import annotations

import argparse

from visiofirm.cli import console
from visiofirm.db.accounts import Role, UserUpdate, get_account_store
from visiofirm.errors import VisioFirmError
from visiofirm.models.user import init_db


def _store():
    init_db()
    return get_account_store()


def list_users(args: argparse.Namespace) -> int:
    console.heading("Accounts")
    console.table(
        ["ID", "Username", "Email", "Name", "Company", "API key"],
        [
            [a.id, a.username, a.email, f"{a.first_name} {a.last_name}".strip(), a.company, a.api_key or "—"]
            for a in _store().users()
        ],
    )
    return 0


def add_user(args: argparse.Namespace) -> int:
    store = _store()
    username = args.username or console.ask("Username")
    email = args.email or console.ask("Email")
    first_name = args.first_name or console.ask("First name", username.title())
    last_name = args.last_name or console.ask("Last name", "")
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
    store = _store()
    user = store.by_username(args.user) or store.by_email(args.user)
    if user is None:
        console.error(f"No account for '{args.user}' (tried username and email).")
        return 1
    password = args.password or console.secret(f"New password for {user.username}")
    if not password:
        console.error("A password is required.")
        return 2
    store.update_user(user.id, UserUpdate(password=password))
    console.success(f"Password updated for '{user.username}' ({user.email}).")
    return 0


def rotate_key(args: argparse.Namespace) -> int:
    store = _store()
    user = store.by_username(args.user) or store.by_email(args.user)
    if user is None:
        console.error(f"No account for '{args.user}'.")
        return 1
    console.success(f"New API key for '{user.username}':")
    console.info(store.rotate_api_key(user.id))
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
    store = _store()
    user = store.by_username(args.user) or store.by_email(args.user)
    if user is None:
        console.error(f"No account for '{args.user}'.")
        return 1
    try:
        org = store.organisation_by_slug(args.workspace)
        store.add_member(org.org_id, user.id, Role(args.role))
    except VisioFirmError as exc:
        console.error(exc.detail)
        return 1
    console.success(f"'{user.username}' is now {args.role} of '{org.name}'.")
    return 0
