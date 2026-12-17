"""The team workflow: who annotates which image, who reviews it, and where it goes next.

An image moves through stages: **new**, **in progress** once someone saves a
draft, **submitted** once its annotator is done, **in review** while a
reviewer has it open, **rework** when they send it back, and **done**. With
review off a submitted image is done at once; with sampling only a share of
them waits for a reviewer. When several people annotate each image
(``overlap``), it is submitted once enough of them have, and a reviewer merges
their passes.

A person's queue serves what is assigned to them first, then rework, then the
pool -- images assigned to nobody. Opening an image claims it, softly: the
claim tells the others someone is on it and keeps the queue from handing it
out twice, but it never blocks a save. Skipping and rejecting follow the
project's rules (:class:`visiofirm.schemas.WorkflowSettings`).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from visiofirm import events, settings_store
from visiofirm.api.deps import authorise_project, may_work_on
from visiofirm.db import workflow as rows
from visiofirm.db.accounts import get_account_store
from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import as_utc
from visiofirm.db.workflow import Holder, QueueScope, StageRecord
from visiofirm.domain import QueueKind, Stage
from visiofirm.errors import AuthorizationFailed, Conflict, NotFound, ValidationFailed
from visiofirm.schemas import (
    AssignmentCreate,
    AssignmentResult,
    CommentCreate,
    ImageTask,
    NextTask,
    QueueOut,
    ReviewDecision,
    SkipRequest,
    TaskHolder,
    WorkflowSettings,
)
from visiofirm.services import comments, history

WORKFLOW_KEY = "workflow"


def settings(repo: ProjectRepository) -> WorkflowSettings:
    return WorkflowSettings.model_validate(settings_store.get("project", repo.project_id, WORKFLOW_KEY, {}))


def _self_review(rules: WorkflowSettings) -> bool:
    """With review off, only merging passes needs a reviewer, and one may merge passes including their own."""
    return rules.self_review or rules.review == "off"


def scope(rules: WorkflowSettings, user_id: int, kind: QueueKind) -> QueueScope:
    return QueueScope(
        user_id=user_id,
        kind=kind,
        overlap=rules.overlap,
        skip=rules.skip,
        reject=rules.reject,
        self_review=_self_review(rules),
    )


def can_review(repo: ProjectRepository, user_id: int) -> bool:
    """Reviewing -- accepting, rejecting, merging passes -- is a permission a plugin may refuse."""
    try:
        authorise_project(repo.folder, user_id, write=True, action="review")
    except AuthorizationFailed:
        return False
    return True


# ------------------------------------------------------------------ reading
def holder(held: Holder) -> TaskHolder:
    return TaskHolder(
        user_id=held.user_id,
        name=held.name,
        initials=held.initials,
        kind=held.kind,
        since=as_utc(held.since).isoformat() if held.since else None,
    )


def _own_work(repo: ProjectRepository, image_id: int, stage: StageRecord, user_id: int) -> bool:
    """The person submitted the image, alone or as one of several. ``db.workflow._own_work`` says the same."""
    return stage.submitted_by == user_id or any(
        s.owner_id == user_id and s.status == "submitted" for s in repo.annotation_sets(image_id)
    )


def _may_review(
    repo: ProjectRepository, image_id: int, stage: StageRecord, user_id: int, rules: WorkflowSettings
) -> bool:
    """The caller reviews, and the image is not their own work unless the project allows that."""
    return can_review(repo, user_id) and (
        _self_review(rules) or not _own_work(repo, image_id, stage, user_id)
    )


def _reviewable(
    repo: ProjectRepository, image_id: int, stage: StageRecord, user_id: int, rules: WorkflowSettings
) -> bool:
    """The caller may decide on this image now: it waits for review, and they may review it."""
    return stage.stage in rows.TO_REVIEW and _may_review(repo, image_id, stage, user_id, rules)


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


def queue(repo: ProjectRepository, user_id: int, kind: QueueKind) -> QueueOut:
    rules = settings(repo)
    return _queue(repo, scope(rules, user_id, kind), rules)


# ------------------------------------------------------------------ the queue
def _require_reviewer(repo: ProjectRepository, user_id: int) -> None:
    if not can_review(repo, user_id):
        raise AuthorizationFailed("Reviewing needs the review permission on this project")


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
        _require_reviewer(repo, user_id)
    if order != "default":
        from visiofirm.db.uncertainty import validate_order

        validate_order(order)
    task_id = repo.task_named(task).task_id if task is not None else None
    if run_id is not None:
        from visiofirm.services import runs

        runs.require_run(repo, run_id)
    rules = settings(repo)
    q = scope(rules, user_id, kind)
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
        rows.release(image_id, user_id)
    return NextTask(image=None, queue=state)


def claim(repo: ProjectRepository, image_id: int, user_id: int) -> ImageTask:
    """The editor's heartbeat: the caller has the image open.

    A claim says someone is working on the image: annotating it, or
    reviewing it, which puts a submitted image in review. Looking at an image
    that waits for someone else, or is done, claims nothing.
    """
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
    rows.release(image_id, user_id)
    with connection() as conn:
        still_open = rows.claims(conn, [image_id]).get(image_id)
    if not still_open:
        rows.set_stage(repo.project_id, [image_id], "submitted", only_from=("in_review",))


def skip(repo: ProjectRepository, image_id: int, user_id: int, request: SkipRequest) -> ImageTask:
    reason = request.reason.strip()
    if settings(repo).skip_comment and not reason:
        raise ValidationFailed("This project needs a reason to skip an image")
    if request.kind == "review":
        _require_reviewer(repo, user_id)
    rows.close_task(repo.project_id, image_id, user_id, request.kind, "skipped")
    if reason:
        comments.create(repo, image_id, user_id, CommentCreate(body=f"Skipped: {reason}"))
    release(repo, image_id, user_id)
    events.emit(
        "image.skipped", project_id=repo.project_id, target=str(image_id), kind=request.kind, reason=reason
    )
    return task(repo, image_id, user_id)


# ------------------------------------------------------------------ assigning
def _members(repo: ProjectRepository) -> dict[str, int]:
    accounts = get_account_store()
    record = accounts.project_record(repo.folder)
    if record is None:
        raise NotFound("Project not found", project=repo.folder)
    return {m.username: m.user_id for m in accounts.members(record.org_id)}


def team(repo: ProjectRepository) -> list[str]:
    """Who may be given images to annotate: members who can change the project, and see it if it is private."""
    return [name for name, user_id in _members(repo).items() if may_work_on(repo.folder, user_id, "annotate")]


def _people(repo: ProjectRepository, usernames: list[str], kind: QueueKind) -> list[int]:
    """Members of the project's organisation who may do the task."""
    members = _members(repo)
    found: list[int] = []
    for username in dict.fromkeys(usernames):
        user_id = members.get(username)
        if user_id is None:
            raise ValidationFailed("Not a member of this project's organisation", user=username)
        if not may_work_on(repo.folder, user_id, kind):
            raise ValidationFailed(f"{username} may not {kind} images in this project", user=username)
        found.append(user_id)
    return found


def assign(repo: ProjectRepository, user_id: int, request: AssignmentCreate) -> AssignmentResult:
    """Give images to people, replacing their open tasks of the kind, or with nobody return them to the pool.

    ``split`` shares the images evenly instead: in turn, and with overlap
    each image goes to that many different people.
    """
    _require_reviewer(repo, user_id)
    named = repo.image_ids_named(request.images)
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
    _require_reviewer(repo, user_id)
    people = _people(repo, to, kind)
    if split and people:
        per_image = min(settings(repo).overlap, len(people)) if kind == "annotate" else 1
        pairs = [
            (image_id, people[(i * per_image + j) % len(people)])
            for i, image_id in enumerate(image_ids)
            for j in range(per_image)
        ]
    else:
        pairs = [(image_id, person) for image_id in image_ids for person in people]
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
def _needs_review(image_id: int, rules: WorkflowSettings) -> bool:
    """Sampling by image, not by draw: an image picked for review is picked again after rework."""
    if rules.review == "sample":
        return (image_id * 2654435761) % 100 < rules.review_sample
    return rules.review == "all"


def _submit(repo: ProjectRepository, image_id: int, user_id: int, *, review: bool) -> None:
    rows.mark_submitted(repo.project_id, image_id, user_id, "submitted" if review else "done")
    rows.close_task(repo.project_id, image_id, user_id, "annotate", "done")
    # Anyone else given the image has nothing left to do on it.
    rows.unassign(repo.project_id, [image_id], "annotate")
    rows.release(image_id, None)
    if review:
        # The annotator's approval is a submission: a reviewer approves it.
        repo.set_reviewed(image_id, None, reviewed=False)
    events.emit(
        "image.submitted",
        project_id=repo.project_id,
        target=str(image_id),
        stage="submitted" if review else "done",
    )


def _accept(repo: ProjectRepository, image_id: int, user_id: int) -> None:
    rows.set_stage(repo.project_id, [image_id], "done")
    repo.set_reviewed(image_id, user_id)
    rows.close_task(repo.project_id, image_id, user_id, "review", "done")
    rows.unassign(repo.project_id, [image_id], "review")
    rows.release(image_id, None)
    events.emit("image.accepted", project_id=repo.project_id, target=str(image_id))


def _started(repo: ProjectRepository, image_id: int) -> None:
    rows.set_stage(repo.project_id, [image_id], "in_progress", only_from=("new",))


def saved(repo: ProjectRepository, image_id: int, user_id: int | None, *, submitted: bool) -> None:
    """After the final annotation is saved: a draft starts the image, an approval submits it.

    Where the image waits for a reviewer -- it was submitted, several people's
    passes make it, or it came back with nobody to rework it -- only a
    reviewer's approval counts, and accepts it. Anyone else's leaves it
    waiting, not approved.
    """
    if user_id is None:
        return
    if not submitted:
        _started(repo, image_id)
        return
    stage = rows.stage_of(repo.project_id, image_id)
    if stage.stage == "done":
        return
    rules = settings(repo)
    waits_for_reviewer = (
        stage.stage in rows.TO_REVIEW
        or rules.overlap > 1
        or (stage.stage == "rework" and rules.reject == "none")
    )
    if not waits_for_reviewer:
        _submit(repo, image_id, user_id, review=_needs_review(image_id, rules))
    elif _may_review(repo, image_id, stage, user_id, rules):
        _accept(repo, image_id, user_id)
    else:
        repo.set_reviewed(image_id, None, reviewed=False)
        _started(repo, image_id)


def set_saved(repo: ProjectRepository, image_id: int, user_id: int, *, submitted: bool) -> None:
    """After someone saves their own pass: with overlap, the image is submitted once enough are."""
    if submitted:
        rows.close_task(repo.project_id, image_id, user_id, "annotate", "done")
        rows.release(image_id, user_id)
        done = sum(s.status == "submitted" for s in repo.annotation_sets(image_id))
        if (
            done >= settings(repo).overlap
            and rows.stage_of(repo.project_id, image_id).stage in rows.TO_ANNOTATE
        ):
            # Passes always wait for a reviewer to merge them into the final annotation.
            _submit(repo, image_id, user_id, review=True)
            return
    _started(repo, image_id)


def imported(repo: ProjectRepository, image_ids: list[int]) -> None:
    """Annotations that came with an import are done work."""
    history.record_many(repo, image_ids, "imported")
    rows.set_stage(repo.project_id, image_ids, "done", only_from=("new", "in_progress"))


# ------------------------------------------------------------------ reviewing
def review(repo: ProjectRepository, image_id: int, user_id: int, decision: ReviewDecision) -> ImageTask:
    """Accept an image, or reject it with a comment that becomes an issue on it."""
    _require_reviewer(repo, user_id)
    stage = rows.stage_of(repo.project_id, image_id)
    rules = settings(repo)
    if not _self_review(rules) and _own_work(repo, image_id, stage, user_id):
        raise AuthorizationFailed("You cannot review your own work in this project", image_id=image_id)
    if decision.decision == "accept":
        if stage.stage not in rows.TO_REVIEW:
            raise Conflict("Only a submitted image can be accepted", stage=stage.stage)
        _accept(repo, image_id, user_id)
    else:
        _reject(repo, image_id, user_id, decision, stage.stage, rules)
    history.record_many(repo, [image_id], "approved" if decision.decision == "accept" else "returned")
    return task(repo, image_id, user_id)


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
    rework_to = _people(repo, [decision.assignee], "annotate") if decision.assignee else []
    issue = comments.create(
        repo,
        image_id,
        user_id,
        CommentCreate(body=comment, kind="issue", category=decision.category or "other"),
    )
    rows.set_stage(repo.project_id, [image_id], "rework")
    rows.release(image_id, None)
    repo.set_reviewed(image_id, None, reviewed=False)
    if rules.overlap > 1:
        rows.reopen_sets(image_id)
    if rework_to:
        rows.unassign(repo.project_id, [image_id], "annotate")
        rows.assign(repo.project_id, [(image_id, rework_to[0])], "annotate", user_id)
    rows.close_task(repo.project_id, image_id, user_id, "review", "done")
    events.emit(
        "image.rejected",
        project_id=repo.project_id,
        target=str(image_id),
        comment_id=issue.id,
        category=issue.category,
        assignee=decision.assignee,
    )
