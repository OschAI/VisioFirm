"""Many images' annotations and suggestions, stored in one transaction."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import chain
from pathlib import Path

from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.engine import atomic
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas.batch import AnnotationBatch, BatchSaved
from visiofirm.services import runs
from visiofirm.services.annotating import locking, many, parsing, proposals, saving
from visiofirm.services.etags import check_etags
from visiofirm.services.track_links import dropping_emptied
from visiofirm.services.versions import branches, refs
from visiofirm.services.versions.policy import require_branch_write


def ids_by_name(repo: ProjectRepository, name: str, filenames: Sequence[str]) -> dict[str, int]:
    """The image of every one of these names, one of which may be written in two ways."""
    found = repo.images.ids_named(filenames)
    for filename in filenames:
        if Path(filename).name not in found:
            raise NotFound("Image not found in project", project=name, image=filename)
    return {filename: found[Path(filename).name] for filename in filenames}


def _check_cleared(repo: ProjectRepository, image_ids: Sequence[int]) -> None:
    """Sending several images no annotations deletes those they have."""
    if len(image_ids) > 1:
        many.require_right(
            repo, repo.annotations.matching(AnnotationScope(image_ids=image_ids), kind="annotations")
        )


def save_batch(repo: ProjectRepository, body: AnnotationBatch) -> BatchSaved:
    """All of it, or on a refusal or a failure anywhere none of it."""
    branch = body.ref if body.ref != refs.MAIN else None
    if branch is not None:
        if body.predictions or body.if_match:
            raise ValidationFailed(
                "A branch takes annotations alone: no suggestions, no if_match", ref=branch
            )
        require_branch_write(repo, branch)
    approved = body.mark_reviewed and not body.draft and branch is None
    # ``def``: settling a semantic image's masks is numpy work, kept off the event loop.
    # It is also done before the transaction opens: SQLite has one writer at a time.
    ids = ids_by_name(repo, repo.folder, [*body.annotations, *body.predictions, *body.stage, *body.if_match])
    drawn = {ids[image]: items for image, items in parsing.parse_each(repo, body.annotations).items()}
    annotations = parsing.prepared_each(repo, drawn, reviewed=approved)
    proposed = parsing.parse_each(repo, body.predictions).items()
    predictions = parsing.prepared_each(
        repo, {ids[image]: parsing.as_proposals(items) for image, items in proposed}
    )
    seen = {ids[image]: stage for image, stage in body.stage.items()}
    images = annotations.keys() | predictions.keys()
    saved = BatchSaved(images=len(images), annotations=0, predictions=0)
    with atomic(), repo.columns_once():
        if branch is not None:  # a merge holds the branch, then the images: never the other way round
            for image_id, items in sorted(annotations.items()):  # each is held as it is written
                branches.write_branch(repo, branch, image_id, items)
                saved.annotations += len(items)
            return saved
        with locking.holding(repo, images) as held:
            check_etags(repo, {ids[image]: tag for image, tag in body.if_match.items()})
            sent = {
                image_id for given in (annotations, predictions) for image_id, items in given.items() if items
            }
            proposals.check_emptied(repo, set(images) - sent)
            _check_cleared(repo, [image_id for image_id, items in annotations.items() if not items])
            both = chain.from_iterable((*annotations.values(), *predictions.values()))
            with dropping_emptied(repo, images, both):
                if annotations:
                    stored = saving.store_each(
                        repo,
                        annotations,
                        held=held,
                        mark_reviewed=approved,
                        keep_predictions=body.draft,
                        seen=seen,
                    )
                    saved.annotations = sum(stored.values())
                if predictions:
                    run = runs.record_write(
                        repo,
                        [*chain.from_iterable(predictions.values())],
                        origin=body.origin,
                        parameters={"batch": True, "images": len(predictions)},
                    )
                    saved.predictions = proposals.store_predictions(
                        repo, predictions, origin=body.origin, run_id=run.id
                    )
    return saved
