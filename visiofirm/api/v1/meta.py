"""Server capabilities, the signed-in account, and background jobs."""

from __future__ import annotations

import asyncio
import time
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import JsonValue

from visiofirm import preferences
from visiofirm.accounts.user import generate_api_key
from visiofirm.api.deps import BrowserSession, CurrentUser, Jobs, WritingUser
from visiofirm.core.threads import in_thread
from visiofirm.errors import VisioFirmError
from visiofirm.schemas.account import Account, ApiKey, Preferences
from visiofirm.schemas.base import Health, JobStatus
from visiofirm.schemas.predictions import DeviceInfo, ModelCatalog, ModelsOn
from visiofirm.schemas.shortcuts import Shortcuts, ShortcutsPatch, ShortcutsReplace
from visiofirm.schemas.tracks import TrackingOptions
from visiofirm.services import abilities, server_info
from visiofirm.services.jobs import JobState

router = APIRouter(tags=["meta"])

On = Annotated[
    ModelsOn,
    Query(
        description="`jobs`: what a job can use, such as a pre-annotation; with separate workers, what they have. "
        "`server`: what the server runs itself, such as a click or one image's detection."
    ),
]


@router.get("/health", response_model=Health, summary="Liveness probe")
async def health() -> Health:
    # Neither a thread nor the database: a server that is only busy lives.
    from visiofirm.version import __version__

    return Health(status="ok", version=__version__)


@router.get("/devices", response_model=DeviceInfo, summary="What jobs, or this host, can run on")
def devices(user: CurrentUser, jobs: Jobs, on: On = "jobs") -> DeviceInfo:
    return abilities.devices(jobs if on == "jobs" else None)


@router.get("/tracking", response_model=TrackingOptions, summary="Video tracking methods this host can run")
def tracking_options(user: CurrentUser) -> TrackingOptions:
    return server_info.tracking_options()


@router.get("/models", response_model=ModelCatalog, summary="Installed inference backends")
def models(user: CurrentUser, jobs: Jobs, on: On = "jobs") -> ModelCatalog:
    """Optional backends appear with ``available: false`` and their missing
    imports, rather than failing only once a job is submitted."""
    return abilities.models(jobs if on == "jobs" else None)


@router.get("/me", response_model=Account, summary="The signed-in account")
def me(user: CurrentUser) -> Account:
    return Account(
        id=user.id,
        username=user.username,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        company=user.company or "",
        avatar=user.avatar,
        has_api_key=bool(user.api_key),
    )


@router.get("/me/preferences", response_model=Preferences, summary="Your display preferences")
def get_preferences(user: CurrentUser) -> Preferences:
    return preferences.load(user.id)


@router.patch("/me/preferences", response_model=Preferences, summary="Change some display preferences")
def patch_preferences(changes: dict[str, JsonValue], user: WritingUser) -> Preferences:
    """Any subset of the fields of ``Preferences``; the others keep their value.

    They apply on every project, on top of each project's annotation layout:
    opacity and thickness scale what the project sets, they never replace it.
    """
    return preferences.update_preferences(user.id, changes)


@router.delete("/me/preferences", response_model=Preferences, summary="Back to the default preferences")
def reset_preferences(user: WritingUser) -> Preferences:
    """Your shortcuts stay: ``PUT /me/shortcuts`` with ``{}`` resets those."""
    return preferences.reset(user.id)


@router.get("/me/shortcuts", response_model=Shortcuts, summary="The editors' actions and your keys")
def get_shortcuts(user: CurrentUser) -> Shortcuts:
    """Every action with the keys it answers to for you, and where a project's class takes one of yours."""
    return preferences.get_shortcuts(user.id)


@router.put("/me/shortcuts", response_model=Shortcuts, summary="Replace your keys")
def put_shortcuts(body: ShortcutsReplace, user: WritingUser) -> Shortcuts:
    """Your own keys, by action id; the actions left out go back to their default, so ``{}`` resets them all.

    Refused (400): a key another action has, one the browser keeps, and digits,
    which pick classes, fields and tasks.
    """
    return preferences.set_shortcuts(user.id, body.shortcuts)


@router.patch("/me/shortcuts", response_model=Shortcuts, summary="Change some of your keys")
def patch_shortcuts(body: ShortcutsPatch, user: WritingUser) -> Shortcuts:
    """Only the actions named: their new keys, ``[]`` for none, ``null`` for the default."""
    return preferences.change_shortcuts(user.id, body.shortcuts)


@router.post("/me/api-key", response_model=ApiKey, summary="Issue a new API key")
def rotate_api_key(browser: BrowserSession) -> ApiKey:
    """Replaces any existing key; the old one stops working immediately. Shown once."""
    user, _ = browser
    key = generate_api_key(user.id)
    if not key:
        raise VisioFirmError("Could not issue an API key", user_id=user.id)
    return ApiKey(api_key=key)


@router.get("/jobs", response_model=list[JobStatus], summary="List active jobs")
def list_jobs(user: CurrentUser, jobs: Jobs) -> list[JobStatus]:
    return [job.status() for job in jobs.active_for(user.id)]


@router.get("/jobs/{job_id}", response_model=JobStatus, summary="Poll a job")
async def get_job(
    job_id: str,
    user: CurrentUser,
    jobs: Jobs,
    wait: float = Query(
        default=0,
        ge=0,
        le=120,
        description="Hold the request up to this many seconds until "
        "the job finishes (long-poll), instead of polling repeatedly.",
    ),
) -> JobStatus:
    deadline = time.monotonic() + wait
    job = await in_thread(lambda: jobs.own(job_id, user.id))
    while wait and not JobState(job.state).is_final and time.monotonic() < deadline:
        await asyncio.sleep(0.25)
        job = await in_thread(lambda: jobs.get(job_id))
    return job.status()


@router.delete("/jobs/{job_id}", response_model=JobStatus, summary="Cancel a job")
async def cancel_job(job_id: str, user: WritingUser, jobs: Jobs) -> JobStatus:
    def cancel() -> JobStatus:
        jobs.own(job_id, user.id)
        jobs.cancel(job_id)
        return jobs.get(job_id).status()

    return await in_thread(cancel)
