"""Signing in to a server from a terminal, and out again."""

from __future__ import annotations

import argparse
import contextlib
import getpass
import os
import platform
import sys

from visiofirm.cli import console
from visiofirm.cli.arguments import Commands, common
from visiofirm.cli.server import Remote, address, credentials, signed_in
from visiofirm.cli.whole import to_the_end
from visiofirm.core.addresses import shown
from visiofirm.errors import AuthenticationFailed, VisioFirmError
from visiofirm.schemas.security import TokenCreated
from visiofirm.sdk import Client
from visiofirm.sdk.config import Credentials, ServerLogin, normalise


def _new_token(url: str, username: str, password: str) -> TokenCreated:
    """Sign in as a browser does, asking for the second step if there is one, and make an access token."""
    try:
        browser = Client.sign_in(url, username, password)
    except AuthenticationFailed as exc:
        if exc.context.get("reason") != "two_factor":
            raise
        if not console.interactive():
            raise AuthenticationFailed("This account uses two-step sign-in: pass --token instead") from exc
        code = input("Authentication code (or a recovery code): ").strip()
        browser = Client.sign_in(url, username, password, code=code)
    with browser:
        return browser.create_token(f"CLI on {platform.node() or 'this machine'}")


def login(args: argparse.Namespace) -> int:
    url = address(args.server)
    credentials()  # a damaged file is told of before a token is made
    token = args.token or os.environ.get("VISIOFIRM_TOKEN")
    if token:
        _store(url, token, None)
        return 0
    if not console.interactive() and not (args.username and args.password_stdin):
        console.error("Pass --token, or run interactively to sign in with your password.")
        return 2
    username = args.username or input("Username or email: ")
    password = sys.stdin.readline().rstrip("\n") if args.password_stdin else getpass.getpass("Password: ")
    made = _new_token(url, username, password)
    try:
        _store(url, made.token, made.id)
    except BaseException:  # nobody would know of the token
        with contextlib.suppress(VisioFirmError):
            Remote(url, made.token).revoke_token(made.id)
        raise
    return 0


def _store(url: str, token: str, token_id: int | None) -> None:
    username = Remote(url, token).me().username
    creds = credentials()
    creds.servers[url] = ServerLogin(token=token, token_id=token_id, username=username)
    creds.default = url
    with to_the_end():
        creds.save()
    console.success(f"Signed in to {shown(url)} as {username}")
    console.hint(f"Token stored in {Credentials.path()}")


def logout(args: argparse.Namespace) -> int:
    creds = credentials()
    url = normalise(args.server) if args.server else creds.default
    entry = creds.servers.pop(url, None) if url else None
    if url is None or entry is None:
        console.warn("Not signed in.")
        return 0
    if entry.token_id is not None:
        try:
            Remote(url, entry.token).revoke_token(entry.token_id)
        except VisioFirmError:  # signing out locally must not depend on the server
            console.hint("Could not revoke the token on the server; it was removed locally.")
    if creds.default == url:
        creds.default = next(iter(creds.servers), None)
    creds.save()
    console.success(f"Signed out of {shown(url)}")
    return 0


def whoami(args: argparse.Namespace) -> int:
    remote = signed_in(args)
    console.info(f"{remote.me().username} on {shown(remote.base_url)}")
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("login", help="Sign in to a VisioFirm server.")
    p.add_argument("server", help="e.g. http://localhost:8000")
    p.add_argument("--token", help="An access token instead of a password.")
    p.add_argument("--username")
    p.add_argument("--password-stdin", action="store_true", help="Read the password from stdin.")
    p.set_defaults(run=login)

    p = sub.add_parser("logout", help="Forget (and revoke) the stored token.")
    p.add_argument("server", nargs="?")
    p.set_defaults(run=logout)

    p = sub.add_parser("whoami", help="Who you are signed in as.")
    common(p, project=False)
    p.set_defaults(run=whoami)
