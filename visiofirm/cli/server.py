"""The server and the project a command acts on: named with it, or those of the clone it runs in.

``visiofirm login`` stores one access token per server in ``~/.config/visiofirm/credentials.json``
(mode 600). A clone keeps its server and project in ``.visiofirm/config.json``.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

from pydantic import BaseModel

from visiofirm.cli.arguments import UsedWrongly
from visiofirm.errors import AuthenticationFailed, VisioFirmError
from visiofirm.sdk import Client, Project
from visiofirm.sdk.config import Credentials, normalise

CLONE_DIR = ".visiofirm"


class CloneConfig(BaseModel):
    """``.visiofirm/config.json``: what a clone holds, so commands inside it need no arguments."""

    server: str
    project: str
    ref: str = "main"
    format: str = "YOLO"
    unannotated: bool = False
    pulled_head: str | None = None
    # The list, beside this file, of what the clone put there; a clone made by an earlier version has none.
    files: str | None = None

    @classmethod
    def of(cls, root: Path) -> CloneConfig | None:
        """The clone that this folder is, if it is one."""
        path = root / CLONE_DIR / "config.json"
        if not path.exists():
            return None
        try:
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise VisioFirmError(
                "The clone's file is damaged: clone the project again", file=str(path)
            ) from exc


def address(url: str) -> str:
    """A server's address as it is stored and shown."""
    full = normalise(url)
    try:
        parts = urlsplit(full)
        if parts.hostname and parts.port != 0:
            return full
    except ValueError:  # a port that is none, or half an IPv6 address
        pass
    # Out here, and without the address: a password can be in it.
    raise UsedWrongly("This is not a server's address: write it like https://labels.example:8000")


class Remote(Client):
    """A signed-in server, as the CLI and its plugins talk to it."""

    def __init__(self, url: str, token: str) -> None:
        if not token.isascii():
            raise UsedWrongly("This is not an access token: they are letters without accents and digits")
        # Exports of a large dataset take minutes to build.
        super().__init__(address(url), api_key=token, timeout=600, user_agent="visiofirm-cli")

    call = Client.request  # the name CLI plugins use


class Place(NamedTuple):
    """Where a command acts, and the clone it runs in, if it does."""

    remote: Remote
    project: str
    root: Path | None
    clone: CloneConfig | None


def credentials() -> Credentials:
    """What `visiofirm login` stored."""
    try:
        return Credentials.load()
    except ValueError as exc:
        raise VisioFirmError(
            "The file with your sign-ins is damaged: remove it and sign in again",
            file=str(Credentials.path()),
        ) from exc


def signed_in(args: argparse.Namespace, clone: CloneConfig | None = None) -> Remote:
    """The server --server names, else the clone's, else the default one, with your token for it."""
    creds = credentials()
    url = args.server or (clone.server if clone else None) or os.environ.get("VISIOFIRM_URL") or creds.default
    if not url:
        raise AuthenticationFailed("Not signed in: run `visiofirm login <server-url>` first")
    url = normalise(url)
    entry = creds.servers.get(url)
    token = (
        os.environ.get("VISIOFIRM_API_KEY")
        or os.environ.get("VISIOFIRM_TOKEN")
        or (entry.token if entry else None)
    )
    if not token:
        raise AuthenticationFailed(f"Not signed in to {url}: run `visiofirm login {url}`")
    return Remote(url, token)


def clone_here() -> tuple[Path, CloneConfig] | None:
    """The clone the working folder is in, if it is in one."""
    here = Path.cwd().resolve()
    for folder in (here, *here.parents):
        config = CloneConfig.of(folder)
        if config is not None:
            return folder, config
    return None


def place_of(args: argparse.Namespace) -> Place:
    """The server and project a command acts on: its --server/--project, else the clone it runs in."""
    root, clone = clone_here() or (None, None)
    project = args.project or (clone.project if clone else None)
    if not project:
        raise UsedWrongly("Name the project with --project, or run this inside a clone")
    return Place(signed_in(args, clone), project, root, clone)


def remote_of(args: argparse.Namespace) -> Remote:
    """The server a command acts on when it names no project: --server, the clone's, else the default."""
    return signed_in(args, (clone_here() or (None, None))[1])


def handle(args: argparse.Namespace) -> Project:
    """The project a command acts on."""
    at = place_of(args)
    return Project(at.remote, at.project)
