"""Distributable job handlers.

A closure cannot cross a process boundary, so every job kind a worker should
be able to execute needs a handler here that rebuilds the work from plain
data.  The payload carries only what does not survive the trip: a project
name rather than a repository, a request dict rather than a pydantic model.

Importing this module is what registers the handlers, so the worker imports it
and the platform imports it when it needs to know what is distributable.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from visiofirm.services.jobs import JobHandle, task

logger = logging.getLogger(__name__)


def _repository(project: str):
    """Open a project by name, the way the API resolves it."""
    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository

    return ProjectRepository.open(project_root(project))


@task("preannotate")
def preannotate(handle: JobHandle, payload: Mapping[str, Any]) -> dict[str, int]:
    """Run AI pre-annotation over a project's un-annotated images."""
    from visiofirm import actor
    from visiofirm.schemas import PreannotateRequest
    from visiofirm.services.preannotate import run_preannotation

    repo = _repository(payload["project"])
    request = PreannotateRequest.model_validate(payload.get("request") or {})
    who = actor.Actor(
        user_id=payload.get("user_id"),
        kind=str(payload.get("actor_kind") or "human"),
        session_id=payload.get("session_id"),
        channel=payload.get("channel") or "system",
    )
    with actor.acting_as(who):
        return run_preannotation(repo, request, handle)


@task("blind_trust")
def blind_trust(handle: JobHandle, payload: Mapping[str, Any]) -> dict[str, int]:
    """Accept every model proposal at or above a confidence threshold."""
    from visiofirm.services import annotating

    repo = _repository(payload["project"])
    accepted = annotating.trust(
        repo,
        user_id=payload.get("user_id"),
        min_confidence=float(payload.get("min_confidence", 0.5)),
        video_id=payload.get("video_id"),
    )
    handle.progress(100, f"{accepted} accepted")
    return {"accepted": accepted}


@task("recompute_columns")
def recompute_columns(handle: JobHandle, payload: Mapping[str, Any]) -> dict[str, int]:
    """Re-materialise custom column values after a column definition changed."""
    from visiofirm.services.columns import recompute_all

    repo = _repository(payload["project"])
    keys = payload.get("keys")
    return recompute_all(repo, keys=list(keys) if keys else None, handle=handle)


@task("scene")
def convert_scene(handle: JobHandle, payload: Mapping[str, Any]) -> dict[str, int]:
    """Convert one imported 3D scene into what the viewer streams."""
    from visiofirm.services.scenes import convert

    repo = _repository(payload["project"])
    header = convert(repo, int(payload["image_id"]), payload.get("up_axis", "auto"))
    return {"points": header.points, "faces": header.faces}


@task("bulk")
def bulk_action(handle: JobHandle, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Run one bulk action over selected or matching images."""
    from visiofirm.services.bulk import run_bulk_payload

    return run_bulk_payload(handle, dict(payload))
