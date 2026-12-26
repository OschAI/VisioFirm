"""The team workflow: who annotates which image, who reviews it, and where it goes next.

An image moves through stages: **new**, **in progress** once someone saves a
draft, **submitted** once its annotator is done, **in review** while a
reviewer has it open, **rework** when they send it back, and **done**. With
review off a submitted image is done at once; with sampling only a share of
them waits for a reviewer. When several people annotate each image
(``overlap``), it is submitted once enough of them have, and a reviewer merges
their passes.

While images are assigned to a person, their queue is those and the work that
came back to them; after that it is rework and the pool -- images assigned to
nobody. Opening an image claims it, softly: the
claim tells the others someone is on it and keeps the queue from handing it
out twice, but it never blocks a save. Skipping and rejecting follow the
project's rules (:class:`visiofirm.schemas.WorkflowSettings`).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import replace
from pathlib import Path

from visiofirm import events
from visiofirm.db import settings as settings_store
from visiofirm.db import workflow as rows
from visiofirm.db.engine import at_one_moment, connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import get_run
from visiofirm.db.workflow import Holder, QueueScope, StageRecord
from visiofirm.domain import QueueKind, Stage
from visiofirm.errors import AuthorizationFailed, Conflict, NotFound, ValidationFailed
from visiofirm.schemas.comments import CommentCreate
from visiofirm.schemas.images import TaskHolder
from visiofirm.schemas.workflow import (
    AssignmentCreate,
    AssignmentResult,
    ImageTask,
    NextTask,
    QueueOut,
    ReviewDecision,
    SkipRequest,
    WorkflowSettings,
)
from visiofirm.services import comments, team

WORKFLOW_KEY = "workflow"


def settings(repo: ProjectRepository) -> WorkflowSettings:
    return WorkflowSettings.model_validate(settings_store.get("project", repo.project_id, WORKFLOW_KEY, {}))


def _self_review(rules: WorkflowSettings) -> bool:
    """With review off, only merging passes needs a reviewer, and one may merge passes including their own."""
    return rules.self_review or rules.review == "off"


def scope(repo: ProjectRepository, rules: WorkflowSettings, user_id: int, kind: QueueKind) -> QueueScope:
    """The caller's queue. To annotate, it is what they were given while there is any, and the pool after that."""
    q = QueueScope(
        user_id=user_id,
        kind=kind,
        overlap=rules.overlap,
        skip=rules.skip,
        reject=rules.reject,
        self_review=_self_review(rules),
    )
    return replace(q, own_only=kind == "annotate" and rows.has_assigned(repo.project_id, q))


# ------------------------------------------------------------------ reading
def holder(held: Holder) -> TaskHolder:
    return TaskHolder(
        user_id=held.user_id,
        name=held.name,
        initials=held.initials,
        kind=held.kind,
        since=held.since.isoformat() if held.since else None,
    )


Stages = Mapping[int, StageRecord]


def _own_work(repo: ProjectRepository, stages: Stages, user_id: int) -> set[int]:
    """The images the person submitted, alone or as one of several. ``db.workflow._own_work`` says the same."""
    alone = {image_id for image_id, stage in stages.items() if stage.submitted_by == user_id}
    return alone | repo.sets.submitted_by(user_id, stages.keys() - alone)


def _may_review(repo: ProjectRepository, stages: Stages, user_id: int, rules: WorkflowSettings) -> set[int]:
    """Those of these images the caller may review: not their own work, unless the project allows that."""
    if not stages or not team.can_review(repo, user_id):
        return set()
    return set(stages) if _self_review(rules) else stages.keys() - _own_work(repo, stages, user_id)


def _reviewable(
    repo: ProjectRepository, image_id: int, stage: StageRecord, user_id: int, rules: WorkflowSettings
) -> bool:
    """The caller may decide on this image now: it waits for review, and they may review it."""
    return stage.stage in rows.TO_REVIEW and bool(_may_review(repo, {image_id: stage}, user_id, rules))


def _task(
    repo: ProjectRepository, image_id: int, user_id: int, stage: StageRecord, rules: WorkflowSettings
) -> ImageTask:
    with connection() as conn:
        assigned = rows.assignees(conn, repo.project_id, [image_id]).get(image_id, [])
        claimed = rows.claims(conn, [image_id]).get(image_id, [])
    return ImageTask(
        image=Path(stage.path).name,
        stage=stage.stage,
        submitted_by=stage.submitter,
        assignees=[holder(h) for h in assigned],
        claims=[holder(h) for h in claimed],
        can_review=_reviewable(repo, image_id, stage, user_id, rules),
    )


def task(repo: ProjectRepository, image_id: int, user_id: int) -> ImageTask:
    return _task(repo, image_id, user_id, rows.stage_of(repo.project_id, image_id), settings(repo))


def _queue(repo: ProjectRepository, q: QueueScope, rules: WorkflowSettings) -> QueueOut:
    remaining, assigned = rows.queue_counts(repo.project_id, q)
    limit = rules.task_limit if q.kind == "annotate" else None
    submitted = rows.tasks_submitted(repo.project_id, q.user_id)
    return QueueOut(
        kind=q.kind,
        remaining=remaining,
        assigned=assigned,
        submitted=submitted,
        task_limit=limit,
        limit_reached=limit is not None and submitted >= limit,
    )


@at_one_moment()
def queue(repo: ProjectRepository, user_id: int, kind: QueueKind) -> QueueOut:
    rules = settings(repo)
    return _queue(repo, scope(repo, rules, user_id, kind), rules)


# ------------------------------------------------------------------ the queue
def next_task(
    repo: ProjectRepository,
    user_id: int,
    kind: QueueKind,
    *,
    order: str = "default",
    threshold: float = 0.5,
    task: str | None = None,
    run_id: str | None = None,
) -> NextTask:
    """Claim the next image of the caller's queue and say where the queue stands.

    ``order`` picks the next image by uncertainty instead of image id:
    least_confident, margin or no_predictions_above (with ``threshold``).
    """
    if kind == "review":
        team.require_reviewer(repo, user_id)
    if order != "default":
        from visiofirm.db.uncertainty import validate_order

        validate_order(order)
    task_id = repo.tasks.named(task).task_id if task is not None else None
    if run_id is not None:
        get_run(repo.project_scope, run_id)
    rules = settings(repo)
    q = scope(repo, rules, user_id, kind)
    state = _queue(repo, q, rules)
    if state.limit_reached or not state.remaining:
        return NextTask(image=None, queue=state)
    shared = kind == "annotate" and rules.overlap > 1
    for _ in range(3):
        image_id = rows.next_image(
            repo.project_id,
            q,
            order=order,
            threshold=threshold,
            task_id=task_id,
            run_id=run_id,
        )
        if image_id is None:
            break
        taken = claim(repo, image_id, user_id)
        # Two people asking at the same moment get the same image: the first claim keeps it.
        if shared or not taken.claims or taken.claims[0].user_id == user_id:
            return NextTask(image=taken, queue=state)
        rows.release([image_id], user_id)
    return NextTask(image=None, queue=state)


def claim(repo: ProjectRepository, image_id: int, user_id: int) -> ImageTask:
    """The editor's heartbeat: the caller has the image open.

    A claim says someone is working on the image: annotating it, or
    reviewing it, which puts a submitted image in review. Looking at an image
    that waits for someone else, or is done, claims nothing.
    """
    with repo.project_scope.holding([image_id]):
        stage = rows.stage_of(repo.project_id, image_id)
        rules = settings(repo)
        if _reviewable(repo, image_id, stage, user_id, rules):
            rows.claim(image_id, user_id)
            if stage.stage == "submitted":
                rows.set_stage(repo.project_id, [image_id], "in_review", only_from=("submitted",))
                stage = replace(stage, stage="in_review")
        elif stage.stage in rows.TO_ANNOTATE:
            rows.claim(image_id, user_id)
        return _task(repo, image_id, user_id, stage, rules)


def release(repo: ProjectRepository, image_id: int, user_id: int) -> None:
    """The caller closed the image. One left in review with nobody on it waits for a reviewer again."""
    rows.release([image_id], user_id)
    with connection() as conn:
        still_open = rows.claims(conn, [image_id]).get(image_id)
    if not still_open:
        rows.set_stage(repo.project_id, [image_id], "submitted", only_from=("in_review",))


def skip(repo: ProjectRepository, image_id: int, user_id: int, request: SkipRequest) -> ImageTask:
    reason = request.reason.strip()
    if settings(repo).skip_comment and not reason:
        raise ValidationFailed("This project needs a reason to skip an image")
    if request.kind == "review":
        team.require_reviewer(repo, user_id)
    with repo.project_scope.holding([image_id]):
        rows.close_tasks(repo.project_id, [image_id], user_id, request.kind, "skipped")
        if reason:
            comments.create(repo, image_id, user_id, CommentCreate(body=f"Skipped: {reason}"))
        release(repo, image_id, user_id)
    events.emit(
        "image.skipped", project_id=repo.project_id, target=str(image_id), kind=request.kind, reason=reason
    )
    return task(repo, image_id, user_id)


# ------------------------------------------------------------------ assigning
def assign(repo: ProjectRepository, user_id: int, request: AssignmentCreate) -> AssignmentResult:
    """Give images to people, replacing their open tasks of the kind, or with nobody return them to the pool.

    ``split`` shares the images evenly instead: in turn, and with overlap
    each image goes to that many different people.
    """
    team.require_reviewer(repo, user_id)
    named = repo.images.ids_named(request.images)
    missing = [name for name in request.images if name not in named]
    if missing:
        raise NotFound("Images not found in project", images=missing[:20], missing=len(missing))
    image_ids = list(dict.fromkeys(named.values()))
    return assign_ids(repo, user_id, image_ids, to=request.to, kind=request.kind, split=request.split)


def assign_ids(
    repo: ProjectRepository,
    user_id: int,
    image_ids: list[int],
    *,
    to: list[str],
    kind: QueueKind = "annotate",
    split: bool = False,
) -> AssignmentResult:
    """Give these image ids to people (usernames), or with nobody return them to the pool."""
    team.require_reviewer(repo, user_id)
    people = team.people(repo, to, kind)
    if split and people:
        per_image = min(settings(repo).overlap, len(people)) if kind == "annotate" else 1
        pairs = [
            (image_id, people[(i * per_image + j) % len(people)])
            for i, image_id in enumerate(image_ids)
            for j in range(per_image)
        ]
    else:
        pairs = [(image_id, person) for image_id in image_ids for person in people]
    with repo.project_scope.holding(image_ids) as held:
        if gone := set(image_ids).difference(held):
            raise NotFound("Images were deleted meanwhile, so none was assigned", missing=len(gone))
        rows.unassign(repo.project_id, image_ids, kind)
        rows.assign(repo.project_id, pairs, kind, user_id)
    events.emit(
        "image.assigned",
        project_id=repo.project_id,
        count=len(image_ids),
        to=sorted(set(to)),
        kind=kind,
        split=split,
    )
    return AssignmentResult(images=len(image_ids), tasks=len(pairs))


# ------------------------------------------------------------------ submitting
def reviews_images(repo: ProjectRepository) -> bool:
    """Whether some images of the project are done only once a reviewer says so."""
    rules = settings(repo)
    return rules.review != "off" or rules.overlap > 1


def _needs_review(image_id: int, rules: WorkflowSettings) -> bool:
    """Sampling by image, not by draw: an image picked for review is picked again after rework."""
    if rules.review == "sample":
        return (image_id * 2654435761) % 100 < rules.review_sample
    return rules.review == "all"


def _submit(repo: ProjectRepository, image_ids: Collection[int], user_id: int, *, review: bool) -> None:
    if not image_ids:
        return
    stage: Stage = "submitted" if review else "done"
    rows.mark_submitted(repo.project_id, image_ids, user_id, stage)
    # Anyone else given the image has nothing left to do on it.
    _finish(repo, image_ids, user_id, "annotate")
    if review:
        # The annotator's approval is a submission: a reviewer approves it.
        repo.images.set_reviewed(image_ids, None, reviewed=False)
    told = {str(image_id): {"stage": stage} for image_id in image_ids}
    events.emit_each("image.submitted", told, project_id=repo.project_id)


def _accept(repo: ProjectRepository, image_ids: Collection[int], user_id: int) -> None:
    if not image_ids:
        return
    rows.set_stage(repo.project_id, image_ids, "done")
    repo.images.set_reviewed(image_ids, user_id)
    _finish(repo, image_ids, user_id, "review")
    events.emit_each("image.accepted", {str(i): {} for i in image_ids}, project_id=repo.project_id)


def _finish(repo: ProjectRepository, image_ids: Collection[int], user_id: int, kind: QueueKind) -> None:
    rows.close_tasks(repo.project_id, image_ids, user_id, kind, "done")
    rows.unassign(repo.project_id, image_ids, kind)
    rows.release(image_ids, None)


def _started(repo: ProjectRepository, image_ids: Collection[int]) -> None:
    rows.set_stage(repo.project_id, image_ids, "in_progress", only_from=("new",))


def saved(
    repo: ProjectRepository,
    image_ids: Collection[int],
    user_id: int | None,
    *,
    submitted: bool,
    seen: Mapping[int, Stage],
) -> None:
    """After the final annotations of images are saved: a draft starts an image, an approval submits it.

    Where the image waits for a reviewer -- it was submitted, several people's
    passes make it, or it came back with nobody to rework it -- only a
    reviewer's approval counts, and accepts it. Anyone else's leaves it
    waiting, not approved; so does one by a person who saw the image at a stage
    before it was submitted (``seen``): it is their submission, sent twice.
    """
    if user_id is None:
        return
    if not submitted:
        _started(repo, image_ids)
        return
    stages = {i: s for i, s in rows.stages_of(repo.project_id, image_ids).items() if s.stage != "done"}
    if not stages:
        return
    rules = settings(repo)
    waiting = {i: s for i, s in stages.items() if _waits_for_reviewer(s.stage, rules)}
    for review in (True, False):
        theirs = [i for i in stages if i not in waiting and _needs_review(i, rules) is review]
        _submit(repo, theirs, user_id, review=review)
    fresh = {i: s for i, s in waiting.items() if not _sent_twice(s.stage, seen.get(i))}
    accepted = _may_review(repo, fresh, user_id, rules)
    _accept(repo, accepted, user_id)
    if left := waiting.keys() - accepted:
        repo.images.set_reviewed(left, None, reviewed=False)
        _started(repo, left)


def _waits_for_reviewer(stage: Stage, rules: WorkflowSettings) -> bool:
    return stage in rows.TO_REVIEW or rules.overlap > 1 or (stage == "rework" and rules.reject == "none")


def _sent_twice(stage: Stage, seen: Stage | None) -> bool:
    return stage in rows.TO_REVIEW and seen is not None and seen not in rows.TO_REVIEW


def set_saved(repo: ProjectRepository, image_id: int, user_id: int, *, submitted: bool) -> None:
    """After someone saves their own pass: with overlap, the image is submitted once enough are."""
    if submitted:
        rows.close_tasks(repo.project_id, [image_id], user_id, "annotate", "done")
        rows.release([image_id], user_id)
        done = sum(s.status == "submitted" for s in repo.sets.of_image(image_id))
        enough = done >= settings(repo).overlap
        if enough and rows.stage_of(repo.project_id, image_id).stage in rows.TO_ANNOTATE:
            # Passes always wait for a reviewer to merge them into the final annotation.
            _submit(repo, [image_id], user_id, review=True)
            return
    _started(repo, [image_id])


# ------------------------------------------------------------------ reviewing
def _require_to_decide(
    repo: ProjectRepository, stages: Stages, user_id: int, rules: WorkflowSettings
) -> None:
    """Refuse who may not review these images: it takes the permission, and somebody else's work."""
    team.require_reviewer(repo, user_id)
    if not _self_review(rules) and (own := _own_work(repo, stages, user_id)):
        raise AuthorizationFailed("You cannot review your own work in this project", image_id=min(own))


def require_to_move(repo: ProjectRepository, image_ids: Collection[int], user_id: int, to: Stage) -> bool:
    """Refuse a change of stage that decides on images in a reviewer's place, before any is moved.

    Returns whether it took the right to review.
    """
    rules = settings(repo)
    decided = {
        image_id: stage
        for image_id, stage in rows.stages_of(repo.project_id, image_ids).items()
        if stage.stage != to and _is_decision(image_id, stage.stage, to, rules)
    }
    if decided:
        _require_to_decide(repo, decided, user_id, rules)
    return bool(decided)


def _is_decision(image_id: int, now: Stage, to: Stage, rules: WorkflowSettings) -> bool:
    """An image that waits for a reviewer is moved, or one that must be reviewed is finished or reopened."""
    if now in rows.TO_REVIEW:
        return True
    return "done" in (now, to) and (_needs_review(image_id, rules) or _waits_for_reviewer(now, rules))


def review(repo: ProjectRepository, image_id: int, user_id: int, decision: ReviewDecision) -> ImageTask:
    """Accept an image, or reject it with a comment that becomes an issue on it."""
    with repo.project_scope.holding([image_id]):
        _decide(repo, image_id, user_id, decision)
        repo.saves.record_many([image_id], "approved" if decision.decision == "accept" else "returned")
    return task(repo, image_id, user_id)


def _decide(repo: ProjectRepository, image_id: int, user_id: int, decision: ReviewDecision) -> None:
    stage = rows.stage_of(repo.project_id, image_id)
    rules = settings(repo)
    _require_to_decide(repo, {image_id: stage}, user_id, rules)
    if decision.decision == "accept":
        if stage.stage not in rows.TO_REVIEW:
            raise Conflict("Only a submitted image can be accepted", stage=stage.stage)
        _accept(repo, [image_id], user_id)
    else:
        _reject(repo, image_id, user_id, decision, stage.stage, rules)


def _reject(
    repo: ProjectRepository,
    image_id: int,
    user_id: int,
    decision: ReviewDecision,
    stage: Stage,
    rules: WorkflowSettings,
) -> None:
    comment = decision.comment.strip()
    if not comment:
        raise ValidationFailed("Say what to fix: a rejection needs a comment")
    if stage not in (*rows.TO_REVIEW, "done"):
        raise Conflict("Only a submitted or done image can be rejected", stage=stage)
    rework_to = team.people(repo, [decision.assignee], "annotate") if decision.assignee else []
    issue = comments.create(
        repo,
        image_id,
        user_id,
        CommentCreate(body=comment, kind="issue", category=decision.category or "other"),
    )
    rows.set_stage(repo.project_id, [image_id], "rework")
    rows.release([image_id], None)
    repo.images.set_reviewed([image_id], None, reviewed=False)
    if rules.overlap > 1:
        repo.sets.reopen(image_id)
    if rework_to:
        rows.unassign(repo.project_id, [image_id], "annotate")
        rows.assign(repo.project_id, [(image_id, rework_to[0])], "annotate", user_id)
    rows.close_tasks(repo.project_id, [image_id], user_id, "review", "done")
    events.emit(
        "image.rejected",
        project_id=repo.project_id,
        target=str(image_id),
        comment_id=issue.id,
        category=issue.category,
        assignee=decision.assignee,
    )
