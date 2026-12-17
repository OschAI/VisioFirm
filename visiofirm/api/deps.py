"""Shared FastAPI dependencies for the versioned API."""

from __future__ import annotations

import unicodedata
from dataclasses import replace
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Header, Query, Request
from sqlalchemy import select
from werkzeug.utils import secure_filename

from visiofirm import sessions, tokens
from visiofirm.actor import Actor, require_scope, set_actor
from visiofirm.actor import current as current_actor
from visiofirm.admin import require_two_factor_setup
from visiofirm.agent import mcp_setup
from visiofirm.config import get_settings
from visiofirm.db.accounts import AccountStore, get_account_store
from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import service_account
from visiofirm.errors import (
    AuthenticationFailed,
    AuthorizationFailed,
    NotFound,
    ProjectArchived,
    ValidationFailed,
)
from visiofirm.models.user import User, get_user_by_api_key, signed_in
from visiofirm.plugins import registry
from visiofirm.security import session_from_token, user_from_token
from visiofirm.services.jobs import JobBackend
from visiofirm.sessions import Session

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
        raise ValidationFailed("Project name is too long", limit_bytes=MAX_NAME_BYTES, given=len(safe))
    candidate = (root / safe).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise ValidationFailed("Invalid project name", name=name) from None
    return candidate


# What a file name may not contain on any platform the server runs on:
# separators, and the characters Windows reserves (":" opens a data stream).
_UNSAFE_IN_NAME = frozenset('/\\<>:"|?*')


def safe_filename(name: str) -> str:
    """An uploaded file's name, kept in any script, or ValidationFailed.

    werkzeug's ``secure_filename`` keeps ASCII only, which turns ``街景.jpg``
    into ``jpg``. Refused instead of rewritten: separators and reserved
    characters (no path traversal), control characters, and a leading dot
    (hidden files are skipped on import).
    """
    clean = unicodedata.normalize("NFC", name).strip()
    if (
        not clean
        or clean.startswith(".")
        or any(c in _UNSAFE_IN_NAME or unicodedata.category(c) == "Cc" for c in clean)
    ):
        raise ValidationFailed("Malformed filename", filename=name[:80])
    if len(clean.encode("utf-8")) > MAX_NAME_BYTES:
        raise ValidationFailed("Filename is too long", limit_bytes=MAX_NAME_BYTES, given=len(clean))
    return clean


def client_ip(request: Request) -> str | None:
    # Not X-Forwarded-For: any client can send it. Behind a trusted proxy the
    # server (uvicorn's proxy headers) has already put the real address here.
    return request.client.host if request.client else None


def authenticate(request: Request, authorization: str | None) -> User:
    """Resolve the caller and record who is acting for the rest of the request.

    Accepts an API key or a JWT in ``Authorization: Bearer``, then any token a
    plugin recognises (scoped access tokens, OAuth tokens), falling back to the
    browser session cookie, so the same endpoints serve the SDK and the UI.
    """
    ip = client_ip(request)
    token = None
    found: tuple[User, Actor] | None = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        account = get_user_by_api_key(token)
        if account is not None:
            user = signed_in(account)
            found = (user, Actor(user_id=user.id, kind=_kind_of(user.id), ip=ip, channel="api"))
        else:
            found = _token_actor(token, ip)
        if found is None:
            for authenticator in registry.authenticators:
                found = authenticator(token, request)
                if found is not None:
                    found = (_enabled(found[0]), replace(found[1], ip=ip, channel="api"))
                    break
    if found is None:
        token = token or request.cookies.get(sessions.COOKIE)
        if not token:
            raise AuthenticationFailed("Provide an API key or sign in")
        user = user_from_token(token)
        found = (user, Actor(user_id=user.id, kind="human", ip=ip, channel="web"))
    user, who = found
    # Keys and tokens too: a credential made before the rule must not outlive
    # it. A service account has nobody to set it up, and is exempt.
    if who.kind != "service":
        require_two_factor_setup(user.id, request.url.path)
    if who.channel == "api" and request.headers.get("user-agent", "").startswith("visiofirm-cli"):
        who = replace(who, channel="cli")
    # An agent session the caller declares (the MCP endpoint, the chat loop)
    # marks everything written on this request as the agent's.
    session = request.headers.get("x-visiofirm-agent-session")
    if session:
        who = replace(who, kind="agent", session_id=session[:36])
    for check in registry.account_checks:
        check(user, who)
    set_actor(who)
    request.state.actor = who
    return user


def _enabled(user: User) -> User:
    """A plugin's caller, refused as any other when its account is gone or disabled."""
    account = get_account_store().by_id(user.id)
    if account is None:
        raise AuthenticationFailed("This account no longer exists")
    return signed_in(account)


def _token_actor(raw: str, ip: str | None) -> tuple[User, Actor] | None:
    """A personal, service or OAuth access token, with its scopes and projects."""
    found = tokens.verify(raw)
    if found is None:
        return None
    account = get_account_store().by_id(found.user_id)
    if account is None:
        return None
    user = signed_in(account)
    mcp_setup.require_switched_on(user.id, found.client_id)
    kind = "service" if found.kind == "service" else _kind_of(user.id)
    return user, Actor(
        user_id=user.id,
        kind=kind,
        ip=ip,
        channel="mcp" if (found.client_id or "").startswith("mcp:") else "api",
        scopes=frozenset(found.scopes),
        projects=frozenset(found.projects) if found.projects is not None else None,
        extra={"token_id": found.id, "token_kind": found.kind, "client_id": found.client_id},
    )


def _kind_of(user_id: int) -> str:
    with connection() as conn:
        is_service = conn.execute(
            select(service_account.c.id).where(service_account.c.user_id == user_id)
        ).first()
    return "service" if is_service else "human"


async def current_user(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    return authenticate(request, authorization)


CurrentUser = Annotated[User, Depends(current_user)]


def writing_user(user: CurrentUser) -> User:
    """The caller, unless their token is read-only: for a change no project's own check covers."""
    require_scope("write")
    return user


WritingUser = Annotated[User, Depends(writing_user)]


def browser_session(request: Request) -> tuple[User, Session]:
    """The account and session of a signed-in browser; tokens and keys are refused.

    For anything that issues a credential or changes how the account signs
    in: a leaked token, however narrow, must not be able to mint a broader one.
    """
    raw = request.cookies.get(sessions.COOKIE)
    if not raw or request.headers.get("authorization"):
        raise AuthenticationFailed("Sign in with a browser to change how this account signs in")
    user, session = session_from_token(raw)
    require_two_factor_setup(user.id, request.url.path)
    set_actor(Actor(user_id=user.id, kind="human", ip=client_ip(request), channel="web"))
    return user, session


BrowserSession = Annotated[tuple[User, Session], Depends(browser_session)]


def authorise_project(folder: str, user_id: int, *, write: bool, action: str | None = None) -> None:
    """Membership, token restrictions and plugin policy for one project.

    ``action`` names a finer permission ("annotate", "review", "admin") that a
    plugin with per-project roles can refuse even when ``write`` is allowed.
    "review" and "admin" are also token scopes, which the token must carry.
    """
    who = current_actor()
    if who.projects is not None and folder not in who.projects:
        raise NotFound("Project not found", project=folder)
    if write:
        require_scope("write")
    if action in ("review", "admin"):
        require_scope(action)
    # Every plugin is asked: any refusal wins over any permission, so one
    # policy (say, a qualification quiz) cannot be bypassed by another (a role).
    verdicts = [authorizer(folder, user_id, write, action) for authorizer in registry.project_authorizers]
    if False in verdicts:
        if get_account_store().project_record(folder) is None:
            raise NotFound("Project not found", project=folder)
        raise AuthorizationFailed("Your project role does not allow this", action=action or "write")
    if True in verdicts:
        return
    get_account_store().authorise(folder, user_id, write=write)


def may_work_on(folder: str, user_id: int, action: str) -> bool:
    """Whether someone may change the project to do ``action``: their role and plugin policy.

    For a person other than the caller, such as someone a task is given to,
    so the caller's token plays no part.
    """
    verdicts = [authorizer(folder, user_id, True, action) for authorizer in registry.project_authorizers]
    if False in verdicts:
        return False
    if True in verdicts:
        return True
    try:
        get_account_store().authorise(folder, user_id, write=True)
    except (NotFound, AuthorizationFailed):
        return False
    return True


def open_project(name: str, user: User, *, write: bool, action: str | None = None) -> ProjectRepository:
    """Open a project the user is entitled to, 404ing if they are not.

    Membership is checked before the project database is touched, so an
    outsider cannot learn anything about a project beyond its name -- and a
    name they already had to guess. An archived project opens for reading only.
    """
    root = project_root(name)
    authorise_project(root.name, user.id, write=write, action=action)
    if write:
        record = get_account_store().project_record(root.name)
        if record is not None and record.archived:
            raise ProjectArchived("This project is archived: unarchive it to make changes", project=root.name)
    return ProjectRepository.open(root)


def get_project(request: Request, name: str, user: CurrentUser) -> ProjectRepository:
    """Open the named project for the current user.

    Safe methods need only membership; anything that can change the project
    needs the editor or owner role. Deriving this from the HTTP method keeps
    one rule in one place instead of a permission argument on every route.
    """
    write = request.method not in ("GET", "HEAD", "OPTIONS")
    ref = request.query_params.get("ref")
    # A write to a branch, not main: plugins protecting main let it through.
    action = "branch" if write and ref and ref != "main" else None
    return open_project(name, user, write=write, action=action)


def get_readable_project(name: str, user: CurrentUser) -> ProjectRepository:
    """A project opened for reading regardless of method.

    Exports are POSTs because they carry a body, but they only read; a viewer
    is meant to be able to take a copy of the data they can already see.
    """
    return open_project(name, user, write=False)


def get_jobs(request: Request) -> JobBackend:
    return request.app.state.jobs


_TASK = Query(
    default=None,
    max_length=64,
    description="Only this task's annotations and classes (its key); omit for every task, "
    "and for the first task's classes.",
)


def get_task_project(
    repo: Annotated[ProjectRepository, Depends(get_project)], task: str | None = _TASK
) -> ProjectRepository:
    """The project, bound to the task the request names, when it names one."""
    return repo.for_task(task) if task else repo


def get_readable_task_project(
    repo: Annotated[ProjectRepository, Depends(get_readable_project)], task: str | None = _TASK
) -> ProjectRepository:
    return repo.for_task(task) if task else repo


Accounts = Annotated[AccountStore, Depends(get_account_store)]
Projects = Annotated[ProjectRepository, Depends(get_project)]
ReadableProject = Annotated[ProjectRepository, Depends(get_readable_project)]
# The same, narrowed by an optional ``?task=``.
TaskProject = Annotated[ProjectRepository, Depends(get_task_project)]
ReadableTaskProject = Annotated[ProjectRepository, Depends(get_readable_task_project)]
Jobs = Annotated[JobBackend, Depends(get_jobs)]
