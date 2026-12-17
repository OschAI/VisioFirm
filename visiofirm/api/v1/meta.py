"""Server capabilities, the signed-in account, and background jobs."""

from __future__ import annotations

import asyncio
import importlib.util
import time

from fastapi import APIRouter, Query
from pydantic import JsonValue

from visiofirm import preferences
from visiofirm.api.deps import BrowserSession, CurrentUser, Jobs, WritingUser
from visiofirm.errors import VisioFirmError
from visiofirm.inference import describe as describe_segmenters
from visiofirm.inference.registry import DETECTORS, SEMANTIC_MODELS, ocr_engines
from visiofirm.models.user import generate_api_key
from visiofirm.schemas import (
    Account,
    ApiKey,
    BackendInfo,
    DeviceInfo,
    Health,
    JobStatus,
    ModelCatalog,
    OcrEngineInfo,
    Preferences,
    Shortcuts,
    ShortcutsPatch,
    ShortcutsReplace,
    TrackingOptions,
)
from visiofirm.services.jobs import JobState
from visiofirm.utils.downloader import catalogue

router = APIRouter(tags=["meta"])


def _device_description() -> tuple[str, bool]:
    """Resolved device and whether CUDA is usable.

    A platform-only install has no torch, so this answers rather than raising:
    the model page still has to render.
    """
    if importlib.util.find_spec("torch") is None:
        return "unavailable (install 'visiofirm[inference]' to run models)", False
    import torch

    from visiofirm.inference.device import DevicePolicy

    return DevicePolicy.resolve().describe(), torch.cuda.is_available()


@router.get("/health", response_model=Health, summary="Liveness probe")
async def health() -> Health:
    from visiofirm import __version__

    return Health(status="ok", version=__version__)


@router.get("/devices", response_model=DeviceInfo, summary="What this host can run on")
def devices(user: CurrentUser) -> DeviceInfo:
    description, cuda = _device_description()
    return DeviceInfo(
        device=description,
        cuda_available=cuda,
        inference_installed=importlib.util.find_spec("torch") is not None,
    )


@router.get("/tracking", response_model=TrackingOptions, summary="Video tracking methods this host can run")
async def tracking_options(user: CurrentUser) -> TrackingOptions:
    from visiofirm.inference.hub import SAM2_MODELS
    from visiofirm.tracker import OPENCV_TRACKERS, available_methods

    methods = available_methods()
    return TrackingOptions(
        methods=methods,
        opencv_trackers=list(OPENCV_TRACKERS),
        sam_models=list(SAM2_MODELS) if "sam2" in methods else [],
        cuda_available=_device_description()[1],
    )


@router.get("/models", response_model=ModelCatalog, summary="Installed inference backends")
def models(user: CurrentUser) -> ModelCatalog:
    """Optional backends appear with ``available: false`` and their missing
    imports, rather than failing only once a job is submitted."""
    description, _ = _device_description()
    transformers_ok = importlib.util.find_spec("transformers") is not None
    hub = {"detect": list(DETECTORS), "semantic": list(SEMANTIC_MODELS)} if transformers_ok else {}
    return ModelCatalog(
        segmenters=[
            BackendInfo(
                name=spec.name,
                available=spec.is_available,
                description=spec.description,
                missing=spec.missing,
            )
            for spec in describe_segmenters()
        ],
        # RT-DETRv2 and the Hub's semantic models need only transformers; the
        # rest are Ultralytics weights, listed when that extra is installed.
        detectors={
            task: [*hub.get(task, []), *catalogue(task)]
            for task in ("detect", "segment", "obb", "classify", "pose", "semantic")
        },
        # Grounding DINO is addressed by size, the rest by weight name.
        open_vocabulary=["tiny", "base", *catalogue("open_vocabulary")],
        ocr=[
            OcrEngineInfo(
                name=spec.name,
                label=spec.label,
                licence=spec.licence,
                runtime=spec.runtime,
                description=spec.description,
                available=spec.is_available,
                missing=spec.missing,
                default=spec.default,
            )
            for spec in ocr_engines()
        ],
        device=description,
    )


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
async def get_preferences(user: CurrentUser) -> Preferences:
    return preferences.load(user.id)


@router.patch("/me/preferences", response_model=Preferences, summary="Change some display preferences")
async def patch_preferences(changes: dict[str, JsonValue], user: WritingUser) -> Preferences:
    """Any subset of the fields of ``Preferences``; the others keep their value.

    They apply on every project, on top of each project's annotation layout:
    opacity and thickness scale what the project sets, they never replace it.
    """
    return preferences.update_preferences(user.id, changes)


@router.delete("/me/preferences", response_model=Preferences, summary="Back to the default preferences")
async def reset_preferences(user: WritingUser) -> Preferences:
    """Your shortcuts stay: ``PUT /me/shortcuts`` with ``{}`` resets those."""
    return preferences.reset(user.id)


@router.get("/me/shortcuts", response_model=Shortcuts, summary="The editors' actions and your keys")
async def get_shortcuts(user: CurrentUser) -> Shortcuts:
    """Every action with the keys it answers to for you, and where a project's class takes one of yours."""
    return preferences.get_shortcuts(user.id)


@router.put("/me/shortcuts", response_model=Shortcuts, summary="Replace your keys")
async def put_shortcuts(body: ShortcutsReplace, user: WritingUser) -> Shortcuts:
    """Your own keys, by action id; the actions left out go back to their default, so ``{}`` resets them all.

    Refused (400): a key another action has, one the browser keeps, and digits,
    which pick classes, fields and tasks.
    """
    return preferences.set_shortcuts(user.id, body.shortcuts)


@router.patch("/me/shortcuts", response_model=Shortcuts, summary="Change some of your keys")
async def patch_shortcuts(body: ShortcutsPatch, user: WritingUser) -> Shortcuts:
    """Only the actions named: their new keys, ``[]`` for none, ``null`` for the default."""
    return preferences.change_shortcuts(user.id, body.shortcuts)


@router.post("/me/api-key", response_model=ApiKey, summary="Issue a new API key")
async def rotate_api_key(browser: BrowserSession) -> ApiKey:
    """Replaces any existing key; the old one stops working immediately. Shown once."""
    user, _ = browser
    key = generate_api_key(user.id)
    if not key:
        raise VisioFirmError("Could not issue an API key", user_id=user.id)
    return ApiKey(api_key=key)


@router.get("/jobs", response_model=list[JobStatus], summary="List active jobs")
async def list_jobs(user: CurrentUser, jobs: Jobs) -> list[JobStatus]:
    return [JobStatus(**job.snapshot()) for job in jobs.active_for(user.id)]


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
    job = jobs.own(job_id, user.id)
    while wait and not JobState(job.state).is_final and time.monotonic() < deadline:
        await asyncio.sleep(0.25)
        job = jobs.get(job_id)
    return JobStatus(**job.snapshot())


@router.delete("/jobs/{job_id}", response_model=JobStatus, summary="Cancel a job")
async def cancel_job(job_id: str, user: WritingUser, jobs: Jobs) -> JobStatus:
    jobs.own(job_id, user.id)
    jobs.cancel(job_id)
    return JobStatus(**jobs.get(job_id).snapshot())
