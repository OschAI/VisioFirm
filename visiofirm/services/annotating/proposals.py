"""Predictions: written for review, accepted, discarded."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, replace
from functools import partial

from pydantic import JsonValue
from typing_extensions import TypedDict

from visiofirm import events
from visiofirm.core.actor import acting_as
from visiofirm.core.actor import current as current_actor
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import get_run
from visiofirm.domain import Annotation
from visiofirm.schemas.runs import RunKind
from visiofirm.services import annotation_sets, runs
from visiofirm.services.annotating import rejecting
from visiofirm.services.annotating.locking import changing, holding
from visiofirm.services.annotating.parsing import as_proposals, prepared
from visiofirm.services.annotating.records import summed_up
from visiofirm.services.annotation_checks import (
    carried,
    check_new,
    check_required,
)
from visiofirm.services.etags import check_etag, etag
from visiofirm.services.track_links import check_links, dropping_emptied

SURE_ENOUGH = 0.5  # what an accept takes that does not say how sure
_ONE_BY_ONE = "Reject them image by image"


def put_predictions(
    repo: ProjectRepository,
    image_id: int,
    annotations: Sequence[Annotation],
    *,
    replace_existing: bool = True,
    if_match: str | None = None,
    origin: str | None = None,
    run_id: str | None = None,
    run_kind: RunKind | None = None,
    run_model: str | None = None,
    run_version: str | None = None,
    run_parameters: Mapping[str, JsonValue] | None = None,
) -> tuple[int, str]:
    """Write proposals for review; human annotations are never touched.

    Every write belongs to a prediction run: the one named by ``run_id``, or a new one recorded here.
    """
    proposals = prepared(repo, image_id, as_proposals(annotations))
    with holding(repo, [image_id]):
        repo.images.get(image_id)
        check_etag(repo, image_id, if_match)
        if run_id is not None:
            run = get_run(repo.project_scope, run_id)
            origin = origin or run.origin
        else:
            run = runs.record_write(
                repo,
                proposals,
                origin=origin,
                kind=run_kind,
                model=run_model,
                version=run_version,
                parameters=run_parameters,
            )
        with dropping_emptied(repo, [image_id], proposals):
            stored = store_predictions(
                repo, {image_id: proposals}, origin=origin, run_id=run.id, replace_existing=replace_existing
            )
        return stored, etag(repo, image_id)


def store_predictions(
    repo: ProjectRepository,
    proposals: Mapping[int, Sequence[Annotation]],
    *,
    origin: str | None,
    run_id: str,
    replace_existing: bool = True,
) -> int:
    """Store :func:`prepared` proposals of one run, by image, in one transaction; returns how many."""
    origin = origin or current_actor().origin
    if origin == "human":
        origin = "model:manual"
    of_run = {image_id: [replace(a, run_id=run_id) for a in found] for image_id, found in proposals.items()}
    with holding(repo, of_run):
        check_links(repo, of_run)
        check_new(repo, of_run, draft=True, there=partial(carried, repo))
        stored = repo.predictions.put(of_run, origin=origin, run_id=run_id, replace=replace_existing)
        annotation_sets.refresh_agreements(repo, of_run.keys())
        told = {str(i): {"count": len(a), "origin": origin, "run_id": run_id} for i, a in of_run.items()}
        events.emit_each("predictions.written", told, project_id=repo.project_id)
    return stored


class Accepted(TypedDict, total=False):
    dry_run: bool
    by_class: dict[str, int]
    images: list[str]
    would_accept: int
    accepted: int


class Discarded(TypedDict, total=False):
    dry_run: bool
    by_class: dict[str, int]
    images: list[str]
    would_delete: int
    deleted: int


def least_sure(asked: float | None, named: Sequence[int] | None = None) -> float:
    """From which confidence on an accept takes suggestions: all of those that are ``named`` by their ids."""
    if asked is not None:
        return asked
    return SURE_ENOUGH if named is None else 0.0  # someone who names a suggestion has looked at it


def accept(repo: ProjectRepository, wanted: AnnotationScope, *, dry_run: bool = False) -> Accepted:
    """Make the proposals the scope matches annotations; refused whole if one lacks a required attribute."""
    if dry_run:
        found = repo.predictions.matching(wanted)
        summary = summed_up(repo, found)
        return {
            "dry_run": True,
            "would_accept": len(found),
            "by_class": summary.by_class,
            "images": summary.images,
        }
    with changing(repo, repo.predictions.matching, wanted) as (there, matching):
        check_required(repo, matching)
        accepted = repo.predictions.accept(there, user_id=current_actor().user_id)
        repo.predictions.record_decisions(matching, accepted=True)
        repo.saves.record_many((a.image_id for a in matching), "accepted")
    events.emit(
        "predictions.accepted",
        project_id=repo.project_id,
        count=accepted,
        scope={k: v for k, v in asdict(wanted).items() if v is not None},
    )
    return {"accepted": accepted}


def trust(
    repo: ProjectRepository, *, user_id: int | None, min_confidence: float, video_id: int | None = None
) -> int:
    """Accept every proposal at or above a confidence as it is, for ``user_id`` ("blind trust").

    Nobody looked at them, so they count as no decisions about their model.
    """
    wanted = AnnotationScope(min_confidence=min_confidence, video_id=video_id)
    with (
        changing(repo, repo.predictions.matching, wanted) as (there, matching),
        acting_as(replace(current_actor(), user_id=user_id)),
    ):
        accepted = repo.predictions.accept(there, user_id=user_id)
        repo.saves.record_many((a.image_id for a in matching), "accepted")
    return accepted


def check_emptied(repo: ProjectRepository, image_ids: Collection[int]) -> None:
    """Refuse a save of several images that gives them nothing for the suggestions it takes away."""
    if len(image_ids) < 2:
        return
    losing = repo.predictions.images(AnnotationScope(image_ids=list(image_ids)))
    rejecting.require_right(repo, losing, otherwise="Leave out the images you send nothing for")


def discard(repo: ProjectRepository, wanted: AnnotationScope, *, dry_run: bool = False) -> Discarded:
    if dry_run:
        found = repo.predictions.matching(wanted)
        rejecting.require_right(repo, [a.image_id for a in found], otherwise=_ONE_BY_ONE)
        summary = summed_up(repo, found)
        return {
            "dry_run": True,
            "would_delete": len(found),
            "by_class": summary.by_class,
            "images": summary.images,
        }
    with changing(repo, repo.predictions.matching, wanted) as (there, matching):
        rejecting.require_right(repo, [a.image_id for a in matching], otherwise=_ONE_BY_ONE)
        with dropping_emptied(repo, there.image_ids or ()):
            deleted = repo.predictions.discard(there)
        repo.predictions.record_decisions(matching, accepted=False)
    events.emit("predictions.discarded", project_id=repo.project_id, count=deleted)
    return {"deleted": deleted}
