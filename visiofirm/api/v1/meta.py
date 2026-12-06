"""Server capabilities, the signed-in account, and background jobs."""

from __future__ import annotations

import importlib.util

from fastapi import APIRouter

from visiofirm.api.deps import CurrentUser, Jobs
from visiofirm.config import get_settings
from visiofirm.inference import describe as describe_segmenters
from visiofirm.models.user import generate_api_key
from visiofirm.schemas import Account, ApiKey, BackendInfo, DeviceInfo, Health, JobStatus, ModelCatalog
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

    return DevicePolicy.resolve(get_settings().device).describe(), torch.cuda.is_available()


@router.get("/health", response_model=Health, summary="Liveness probe")
async def health() -> Health:
    from visiofirm import __version__

    return Health(status="ok", version=__version__)


@router.get("/devices", response_model=DeviceInfo, summary="What this host can run on")
async def devices(user: CurrentUser) -> DeviceInfo:
    description, cuda = _device_description()
    return DeviceInfo(
        device=description,
        cuda_available=cuda,
        inference_installed=importlib.util.find_spec("torch") is not None,
    )


@router.get("/models", response_model=ModelCatalog, summary="Installed inference backends")
async def models(user: CurrentUser) -> ModelCatalog:
    """Optional backends appear with ``available: false`` and their missing
    imports, rather than failing only once a job is submitted."""
    description, _ = _device_description()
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
        detectors={task: catalogue(task) for task in ("detect", "segment", "obb", "classify")},
        # Grounding DINO is addressed by size, the rest by weight name.
        open_vocabulary=["tiny", "base", *catalogue("open_vocabulary")],
        device=description,
    )


@router.get("/me", response_model=Account, summary="The signed-in account")
async def me(user: CurrentUser) -> Account:
    return Account(
        id=user.id,
        username=user.username,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        company=user.company or "",
        avatar=user.avatar,
        api_key=user.api_key,
    )


@router.post("/me/api-key", response_model=ApiKey, summary="Issue a new API key")
async def rotate_api_key(user: CurrentUser) -> ApiKey:
    """Replaces any existing key; the old one stops working immediately."""
    from visiofirm.errors import VisioFirmError

    key = generate_api_key(user.id)
    if not key:
        raise VisioFirmError("Could not issue an API key", user_id=user.id)
    return ApiKey(api_key=key)


@router.get("/jobs", response_model=list[JobStatus], summary="List active jobs")
async def list_jobs(user: CurrentUser, jobs: Jobs) -> list[JobStatus]:
    return [JobStatus(**job.snapshot()) for job in jobs.active()]


@router.get("/jobs/{job_id}", response_model=JobStatus, summary="Poll a job")
async def get_job(job_id: str, user: CurrentUser, jobs: Jobs) -> JobStatus:
    return JobStatus(**jobs.get(job_id).snapshot())


@router.delete("/jobs/{job_id}", response_model=JobStatus, summary="Cancel a job")
async def cancel_job(job_id: str, user: CurrentUser, jobs: Jobs) -> JobStatus:
    jobs.cancel(job_id)
    return JobStatus(**jobs.get(job_id).snapshot())
