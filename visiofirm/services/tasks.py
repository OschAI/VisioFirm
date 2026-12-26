"""Distributable job handlers.

A closure cannot cross a process boundary, so every job kind a worker should
be able to execute needs a handler here that rebuilds the work from plain
data.  The payload carries only what does not survive the trip: a project
name rather than a repository, a request dict rather than a pydantic model.

Importing this module is what registers the handlers, so the worker imports it
and the platform imports it when it needs to know what is distributable.
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, Field, JsonValue

from visiofirm.accounts.access import project_root
from visiofirm.core import actor
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import UpAxis
from visiofirm.schemas.predictions import PreannotateRequest
from visiofirm.services.jobs import JobHandle, task


class _OfProject(BaseModel):
    """What every payload has: the folder of the project it works on."""

    project: str

    def repository(self) -> ProjectRepository:
        """Opened by name, the way the API resolves it."""
        return ProjectRepository.open(project_root(self.project))


class _Preannotate(_OfProject):
    request: PreannotateRequest = Field(default_factory=PreannotateRequest)
    user_id: int | None = None
    actor_kind: str = "human"
    session_id: str | None = None
    channel: actor.Channel = "system"


@task("preannotate")
def preannotate(handle: JobHandle, payload: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    """Run AI pre-annotation over a project's un-annotated images."""
    from visiofirm.services.preannotate.running import run_preannotation

    sent = _Preannotate.model_validate(payload)
    who = actor.Actor(
        user_id=sent.user_id, kind=sent.actor_kind, session_id=sent.session_id, channel=sent.channel
    )
    with actor.acting_as(who):
        return run_preannotation(sent.repository(), sent.request, handle)


class _BlindTrust(_OfProject):
    user_id: int | None = None
    min_confidence: float = 0.5
    video_id: int | None = None


@task("blind_trust")
def blind_trust(handle: JobHandle, payload: Mapping[str, JsonValue]) -> dict[str, int]:
    """Accept every model proposal at or above a confidence threshold."""
    from visiofirm.services.annotating import proposals

    sent = _BlindTrust.model_validate(payload)
    accepted = proposals.trust(
        sent.repository(),
        user_id=sent.user_id,
        min_confidence=sent.min_confidence,
        video_id=sent.video_id,
    )
    handle.progress(100, f"{accepted} accepted")
    return {"accepted": accepted}


class _Columns(_OfProject):
    keys: list[str] | None = None


@task("recompute_columns")
def recompute_columns(handle: JobHandle, payload: Mapping[str, JsonValue]) -> dict[str, int]:
    """Re-materialise custom column values after a column definition changed."""
    from visiofirm.services.columns import recompute_in_job

    sent = _Columns.model_validate(payload)
    return recompute_in_job(sent.repository(), sent.keys or [], handle)


class _Scene(_OfProject):
    image_id: int
    up_axis: UpAxis = "auto"


@task("scene")
def convert_scene(handle: JobHandle, payload: Mapping[str, JsonValue]) -> dict[str, int]:
    """Convert one imported 3D scene into what the viewer streams."""
    from visiofirm.services.scenes.converting import convert

    sent = _Scene.model_validate(payload)
    header = convert(sent.repository(), sent.image_id, sent.up_axis)
    return {"points": header.points, "faces": header.faces}


@task("bulk")
def bulk_action(handle: JobHandle, payload: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """Run one bulk action over selected or matching images."""
    from visiofirm.services.bulk import run_bulk_payload

    return run_bulk_payload(handle, payload)
