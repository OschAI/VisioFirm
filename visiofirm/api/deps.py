"""Shared FastAPI dependencies for the versioned API."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import Depends, Header, Request
from werkzeug.utils import secure_filename

from visiofirm.config import get_settings
from visiofirm.db.accounts import AccountStore, get_account_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import AuthenticationFailed, ValidationFailed
from visiofirm.models.user import User, get_user_by_api_key
from visiofirm.security import user_from_token
from visiofirm.services.jobs import JobBackend

# Linux caps a single path component at 255 bytes; a longer name reaches the
# filesystem and raises OSError(ENAMETOOLONG) from deep inside pathlib, which
# surfaces to the client as an opaque 500 instead of "that name is too long".
MAX_NAME_BYTES = 255


def project_root(name: str) -> Path:
    """Resolve a project name to a directory guaranteed to sit inside the root."""
    root = get_settings().projects_dir.resolve()
    safe = secure_filename(name)
    if not safe:
        raise ValidationFailed("Invalid project name", name=name[:80])
    if len(safe.encode("utf-8")) > MAX_NAME_BYTES:
        raise ValidationFailed(
            "Project name is too long", limit_bytes=MAX_NAME_BYTES, given=len(safe)
        )
    candidate = (root / safe).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise ValidationFailed("Invalid project name", name=name) from None
    return candidate


async def current_user(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    """Authenticate a request.

    Accepts an API key or a JWT in ``Authorization: Bearer``, falling back to
    the browser session cookie, so the same endpoints serve the SDK and the UI.
    """
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        account = get_user_by_api_key(token)
        if account is not None:
            return User.of(account)
    token = token or request.cookies.get("access_token")
    if not token:
        raise AuthenticationFailed("Provide an API key or sign in")
    return user_from_token(token)


CurrentUser = Annotated[User, Depends(current_user)]


def get_accounts() -> AccountStore:
    return get_account_store()


def open_project(name: str, user: User, *, write: bool) -> ProjectRepository:
    """Open a project the user is entitled to, 404ing if they are not.

    Membership is checked before the project database is touched, so an
    outsider cannot learn anything about a project beyond its name -- and a
    name they already had to guess.
    """
    root = project_root(name)
    get_account_store().authorise(root.name, user.id, write=write)
    return ProjectRepository.open(root)


def get_project(request: Request, name: str, user: CurrentUser) -> ProjectRepository:
    """Open the named project for the current user.

    Safe methods need only membership; anything that can change the project
    needs the editor or owner role. Deriving this from the HTTP method keeps
    one rule in one place instead of a permission argument on every route.
    """
    return open_project(name, user, write=request.method not in ("GET", "HEAD", "OPTIONS"))


def get_readable_project(name: str, user: CurrentUser) -> ProjectRepository:
    """A project opened for reading regardless of method.

    Exports are POSTs because they carry a body, but they only read; a viewer
    is meant to be able to take a copy of the data they can already see.
    """
    return open_project(name, user, write=False)


def get_jobs(request: Request) -> JobBackend:
    return request.app.state.jobs


Accounts = Annotated[AccountStore, Depends(get_accounts)]
Projects = Annotated[ProjectRepository, Depends(get_project)]
ReadableProject = Annotated[ProjectRepository, Depends(get_readable_project)]
Jobs = Annotated[JobBackend, Depends(get_jobs)]
