"""Shared FastAPI dependencies for the versioned API."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Header, Query, Request
from fastapi.concurrency import run_in_threadpool

from visiofirm.accounts import sessions, tokens
from visiofirm.accounts.access import open_project
from visiofirm.accounts.security import admit, admit_browser, client_ip, user_from_token
from visiofirm.accounts.sessions import Session
from visiofirm.accounts.twofactor import require_two_factor_setup
from visiofirm.accounts.user import User, get_user_by_api_key, signed_in
from visiofirm.agent import mcp_setup
from visiofirm.core.actor import Actor, Channel, require_scope
from visiofirm.core.threads import in_thread
from visiofirm.db.organisations import OrganisationStore, get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.users import get_account_store
from visiofirm.domain import ImageRecord
from visiofirm.errors import AuthenticationFailed, NotFound
from visiofirm.plugins import registry
from visiofirm.services.jobs import JobBackend
from visiofirm.services.versions.policy import write_to
from visiofirm.storage import served_file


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
    if who.channel == "api":
        who = replace(who, channel=_client_of(request))
    # An agent session the caller declares (the MCP endpoint, the chat loop)
    # marks everything written on this request as the agent's.
    session = request.headers.get("x-visiofirm-agent-session")
    if session:
        who = replace(who, kind="agent", session_id=session[:36], of_service=who.is_service)
    admit(request, user, who)
    return user


def _client_of(request: Request) -> Channel:
    """Our own clients say what they are: with an account's key nothing else tells."""
    name, _, _ = request.headers.get("user-agent", "").partition("/")
    clients: dict[str, Channel] = {"visiofirm-cli": "cli", "visiofirm-mcp": "mcp"}
    return clients.get(name, "api")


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
    return "service" if get_account_store().is_service(user_id) else "human"


async def current_user(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    return await in_thread(lambda: authenticate(request, authorization))


CurrentUser = Annotated[User, Depends(current_user)]


async def writing_user(user: CurrentUser) -> User:
    """The caller, unless their token is read-only: for a change no project's own check covers."""
    require_scope("write")
    return user


WritingUser = Annotated[User, Depends(writing_user)]


async def browser_session(request: Request) -> tuple[User, Session]:
    """The account and session of a signed-in browser; tokens and keys are refused.

    For anything that issues a credential or changes how the account signs
    in: a leaked token, however narrow, must not be able to mint a broader one.
    """
    raw = request.cookies.get(sessions.COOKIE)
    if not raw or request.headers.get("authorization"):
        raise AuthenticationFailed("Sign in with a browser to change how this account signs in")
    return await in_thread(lambda: admit_browser(request, raw))


BrowserSession = Annotated[tuple[User, Session], Depends(browser_session)]


def get_project(request: Request, name: str, user: CurrentUser) -> ProjectRepository:
    return _opened(request, name, user, annotates=True)


_SAFE = ("GET", "HEAD", "OPTIONS")


def _opened(request: Request, name: str, user: User, *, annotates: bool) -> ProjectRepository:
    """Open the named project for the current user.

    Safe methods need only membership; anything that can change the project
    needs the editor or owner role. Deriving this from the HTTP method keeps
    one rule in one place instead of a permission argument on every route.
    """
    return open_project(name, user, write=request.method not in _SAFE, annotates=annotates)


def get_project_to_set_up(request: Request, name: str, user: CurrentUser) -> ProjectRepository:
    """As ``get_project``, for routes that change what the project is and not what is drawn in it.

    A plugin that has the labelling guide read before anybody annotates does not hold these back.
    """
    return _opened(request, name, user, annotates=False)


def get_project_settings(name: str, user: CurrentUser) -> ProjectRepository:
    """A project whose settings are changed; no guide has to be read before."""
    return open_project(name, user, write=True, action="settings", annotates=False)


def get_readable_project(name: str, user: CurrentUser) -> ProjectRepository:
    """A project opened for reading regardless of method."""
    return open_project(name, user, write=False)


def get_project_to_export(name: str, user: CurrentUser) -> ProjectRepository:
    """A project whose dataset or files are taken out in bulk: reading, unless a plugin says otherwise."""
    return open_project(name, user, write=False, action="export")


def get_project_for_media(name: str, user: CurrentUser) -> ProjectRepository:
    """A project whose images, videos or scenes are added to or deleted."""
    return open_project(name, user, write=True, action="media")


async def get_jobs(request: Request) -> JobBackend:
    jobs: JobBackend = request.app.state.jobs
    return jobs


TASK = Query(
    default=None,
    max_length=64,
    description="Only this task's annotations and classes (its key); omit for every task, "
    "and for the first task's classes.",
)


def get_task_project(
    repo: Annotated[ProjectRepository, Depends(get_project)], task: str | None = TASK
) -> ProjectRepository:
    """The project, bound to the task the request names, when it names one."""
    return repo.for_task(task) if task else repo


def open_ref_to_write(name: str, user: User, ref: str | None, task: str | None = None) -> ProjectRepository:
    """The project for a write that goes to ``ref``: plugins protecting main let one to a branch through.

    ``ref`` is what the write itself goes by; one named where nothing reads it still changes main.
    """
    repo = open_project(name, user, write=True, action=write_to(ref))
    return repo.for_task(task) if task else repo


def get_task_or_branch(
    request: Request, name: str, user: CurrentUser, task: str | None = TASK
) -> ProjectRepository:
    """For the one write that ``?ref=`` sends to a branch."""
    return open_ref_to_write(name, user, request.query_params.get("ref"), task)


def get_task_to_set_up(
    repo: Annotated[ProjectRepository, Depends(get_project_to_set_up)], task: str | None = TASK
) -> ProjectRepository:
    return repo.for_task(task) if task else repo


def get_readable_task_project(
    repo: Annotated[ProjectRepository, Depends(get_readable_project)], task: str | None = TASK
) -> ProjectRepository:
    return repo.for_task(task) if task else repo


async def get_picture(
    filename: str, repo: Annotated[ProjectRepository, Depends(get_readable_project)]
) -> ImageRecord:
    """The named image, its file on this disk.

    Fetched here and not in the route: one that works with the file holds one of the threads that
    answer everybody, and would hold it for as long as the object storage hangs.
    """
    record = await run_in_threadpool(lambda: repo.images.named(filename))
    if not await served_file(Path(record.path)):
        raise NotFound("Image file is missing or unreadable", filename=Path(record.path).name)
    return record


Picture = Annotated[ImageRecord, Depends(get_picture)]
Organisations = Annotated[OrganisationStore, Depends(get_organisation_store)]
Projects = Annotated[ProjectRepository, Depends(get_project)]
ProjectSetup = Annotated[ProjectRepository, Depends(get_project_to_set_up)]
ProjectToConfigure = Annotated[ProjectRepository, Depends(get_project_settings)]
ReadableProject = Annotated[ProjectRepository, Depends(get_readable_project)]
ExportedProject = Annotated[ProjectRepository, Depends(get_project_to_export)]
MediaProject = Annotated[ProjectRepository, Depends(get_project_for_media)]
# The same, narrowed by an optional ``?task=``.
TaskProject = Annotated[ProjectRepository, Depends(get_task_project)]
TaskOrBranch = Annotated[ProjectRepository, Depends(get_task_or_branch)]
TaskSetup = Annotated[ProjectRepository, Depends(get_task_to_set_up)]
ReadableTaskProject = Annotated[ProjectRepository, Depends(get_readable_task_project)]
Jobs = Annotated[JobBackend, Depends(get_jobs)]
