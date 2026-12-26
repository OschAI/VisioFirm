"""The team workflow's rows: an image's stage, who has it open, and who it is assigned to.

Plain SQL, shared by the repository (whose image browser filters on a queue
and lists assignees and claims) and by ``visiofirm.services.workflow``, which
decides what moves where. Nothing here reads a project's settings: the caller
says which rules apply through a :class:`QueueScope`.

A queue is a condition on ``image``, so the browser's "My queue" view and the
Next button agree by construction.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import Connection, and_, bindparam, delete, false, func, or_, select, true, update
from sqlalchemy.sql import ColumnElement

from visiofirm.core.names import full_name, initials
from visiofirm.db.engine import among, connection, insert_ignore, lock_rows, transaction
from visiofirm.db.tables import (
    _now,
    annotation_save,
    annotation_set,
    frame,
    image,
    image_claim,
    review_assignment,
    users,
)
from visiofirm.domain import QueueKind, RejectRouting, SkipRouting, Stage
from visiofirm.errors import NotFound

# A claim lapses this long after the editor's last heartbeat: a closed tab or
# a person gone to lunch frees the image without anyone releasing it.
CLAIM_TTL = timedelta(minutes=10)

TO_ANNOTATE: tuple[Stage, ...] = ("new", "in_progress", "rework")
TO_REVIEW: tuple[Stage, ...] = ("submitted", "in_review")


@dataclass(frozen=True, slots=True)
class QueueScope:
    """One person's queue in one project, and the project's rules for it."""

    user_id: int
    kind: QueueKind
    # More than one: each image is annotated by this many people, each on
    # their own annotation set, and a claim is one person's on their own set.
    overlap: int = 1
    skip: SkipRouting = "requeue"
    reject: RejectRouting = "same"
    self_review: bool = False
    # Only what is the person's own: images given to them by name, those they have begun, and work of
    # theirs that came back.
    own_only: bool = False


@dataclass(frozen=True, slots=True)
class Holder:
    """Someone holding an image: a claim on it, or a task on it."""

    user_id: int
    name: str
    initials: str | None
    kind: QueueKind | None = None
    since: datetime | None = None


@dataclass(frozen=True, slots=True)
class StageRecord:
    """An image's file and where it stands: its stage, and who submitted it."""

    path: str
    stage: Stage
    submitted_by: int | None
    submitter: str | None


def _live() -> datetime:
    return _now() - CLAIM_TTL


def _holder(
    user_id: int, first: str, last: str, *, kind: QueueKind | None = None, since: datetime | None = None
) -> Holder:
    return Holder(user_id, full_name(first, last), initials(first, last), kind, since)


# ------------------------------------------------------------------ queues
def _task(kind: QueueKind, *conditions: ColumnElement[bool]) -> ColumnElement[bool]:
    return (
        select(review_assignment.c.id)
        .where(
            # The project narrows it to the (project, image) index.
            review_assignment.c.project_id == image.c.project_id,
            review_assignment.c.image_id == image.c.id,
            review_assignment.c.kind == kind,
            *conditions,
        )
        .exists()
    )


def assigned_to(project_id: int, user_id: int, kind: QueueKind) -> ColumnElement[bool]:
    """The images with an open task for this person: what the queue serves first."""
    return image.c.id.in_(
        select(review_assignment.c.image_id).where(
            review_assignment.c.project_id == project_id,
            review_assignment.c.assignee_id == user_id,
            review_assignment.c.kind == kind,
            review_assignment.c.status == "open",
        )
    )


def skipped_by(user_id: int, kind: QueueKind) -> ColumnElement[bool]:
    return _task(kind, review_assignment.c.assignee_id == user_id, review_assignment.c.status == "skipped")


def _set_of(user_id: int, *conditions: ColumnElement[bool]) -> ColumnElement[bool]:
    return (
        select(annotation_set.c.id)
        .where(annotation_set.c.image_id == image.c.id, annotation_set.c.owner_id == user_id, *conditions)
        .exists()
    )


def _own_work(user_id: int) -> ColumnElement[bool]:
    """Images the person submitted, alone or as one of several. ``services.workflow.own_work`` says the same."""
    return or_(image.c.submitted_by == user_id, _set_of(user_id, annotation_set.c.status == "submitted"))


def _begun_by(user_id: int) -> ColumnElement[bool]:
    """Images not done yet that the person saved something on, or has open now."""
    saves, claim = annotation_save.c, image_claim.c
    saved = select(saves.id).where(saves.image_id == image.c.id, saves.user_id == user_id)
    is_open = select(claim.image_id).where(
        claim.image_id == image.c.id, claim.user_id == user_id, claim.claimed_at > _live()
    )
    return or_(and_(image.c.stage == "in_progress", saved.exists()), is_open.exists())


def queue_condition(q: QueueScope) -> ColumnElement[bool]:
    """The images ``q``'s person may be handed next, in no particular order; no frame, a video is one piece."""
    of_a_video = select(frame.c.image_id).where(frame.c.image_id == image.c.id).exists()
    return and_(~of_a_video, _handed_by_the_rules(q))


def _handed_by_the_rules(q: QueueScope) -> ColumnElement[bool]:
    """What the kind of work and the project's rules leave to ``q``'s person.

    Annotating: an image not submitted yet that is assigned to them, or to
    nobody (``own_only`` leaves out those they have not begun); a rejected one
    goes where the project's rule sends it. With
    overlap, each person works on their own set, so another person's claim
    holds back the image only once enough people are on it. Reviewing: a
    submitted image nobody else has open, never one's own work unless the
    project allows it.
    """
    me = q.user_id
    open_task = review_assignment.c.status == "open"
    mine = _task(q.kind, review_assignment.c.assignee_id == me, open_task)
    others_live = and_(
        image_claim.c.image_id == image.c.id, image_claim.c.user_id != me, image_claim.c.claimed_at > _live()
    )
    claimed_by_other = select(image_claim.c.image_id).where(others_live).exists()
    # What was given to the person stays theirs while somebody looks at it who was not given it.
    given = _task(q.kind, review_assignment.c.assignee_id == image_claim.c.user_id, open_task)
    held = or_(
        and_(~mine, claimed_by_other),
        select(image_claim.c.image_id).where(others_live, given).exists(),
    )
    # A skip never hides an image given to the person since.
    skip = or_(
        mine,
        {
            "requeue": true(),
            "others": ~skipped_by(me, q.kind),
            "ignore": ~_task(q.kind, review_assignment.c.status == "skipped"),
        }[q.skip],
    )
    if q.kind == "review":
        return and_(
            image.c.stage.in_(TO_REVIEW),
            ~claimed_by_other,
            true() if q.self_review else ~_own_work(me),
            or_(mine, ~_task("review", open_task)),
            skip,
        )
    if q.overlap > 1:
        # Enough people on it: those who submitted their set, and those who have it open.
        submitted = (
            select(func.count(annotation_set.c.id))
            .where(
                annotation_set.c.image_id == image.c.id,
                annotation_set.c.owner_id != me,
                annotation_set.c.status == "submitted",
            )
            .scalar_subquery()
        )
        # Someone who has it open and was given it counts once, as a task.
        working = (
            select(func.count())
            .where(
                others_live,
                ~select(review_assignment.c.id)
                .where(
                    review_assignment.c.image_id == image_claim.c.image_id,
                    review_assignment.c.assignee_id == image_claim.c.user_id,
                    review_assignment.c.kind == "annotate",
                    open_task,
                )
                .exists(),
            )
            .scalar_subquery()
        )
        tasks = (
            select(func.count(review_assignment.c.id))
            .where(
                review_assignment.c.image_id == image.c.id,
                review_assignment.c.kind == "annotate",
                open_task,
            )
            .scalar_subquery()
        )
        has_mine = _set_of(me)
        begun = _begun_by(me) if q.own_only else true()
        return and_(
            image.c.stage.in_(TO_ANNOTATE),
            ~_set_of(me, annotation_set.c.status == "submitted"),
            or_(image.c.stage != "rework", has_mine),
            or_(mine, has_mine, and_(begun, tasks + submitted + working < q.overlap)),
            skip,
        )
    rework = {
        "same": image.c.submitted_by == me,
        "others": or_(image.c.submitted_by.is_(None), image.c.submitted_by != me),
        "none": false(),
    }[q.reject]
    came_back = and_(image.c.stage == "rework", rework)
    unassigned = (
        or_(and_(came_back, image.c.submitted_by == me), and_(image.c.stage != "rework", _begun_by(me)))
        if q.own_only
        else or_(image.c.stage != "rework", came_back)
    )
    return and_(
        image.c.stage.in_(TO_ANNOTATE),
        ~held,
        or_(mine, and_(~_task("annotate", open_task), unassigned)),
        skip,
    )


def queue_priorities(project_id: int, q: QueueScope, *, ranked: bool = False) -> list[ColumnElement[bool]]:
    """Narrower conditions tried in turn, so the next task is found through an index:
    what is assigned to the person, then rework and what they have begun, then the rest, and with
    ``requeue`` what they skipped last of all. ``ranked``, in an order asked for by name, what they
    have begun has its place among the rest."""
    tiers = [assigned_to(project_id, q.user_id, q.kind)]
    if q.kind == "annotate":
        rework = image.c.stage == "rework"
        started = rework if ranked else or_(rework, _begun_by(q.user_id))
        tiers.append(and_(started, ~skipped_by(q.user_id, q.kind)))
    tiers.append(~skipped_by(q.user_id, q.kind))
    if q.skip == "requeue":
        tiers.append(true())
    return tiers


def has_assigned(project_id: int, q: QueueScope) -> bool:
    """Whether an image that is assigned to the person waits in their queue."""
    waiting = select(image.c.id).where(
        image.c.project_id == project_id, assigned_to(project_id, q.user_id, q.kind), queue_condition(q)
    )
    with connection() as conn:
        return conn.execute(waiting.limit(1)).first() is not None


def queue_counts(project_id: int, q: QueueScope) -> tuple[int, int]:
    """How many images the queue holds, and how many of them are assigned to the person."""
    with connection() as conn:
        row = conn.execute(
            select(func.count(), func.count().filter(assigned_to(project_id, q.user_id, q.kind))).where(
                image.c.project_id == project_id, queue_condition(q)
            )
        ).one()
    return row[0], row[1]


def next_image(
    project_id: int,
    q: QueueScope,
    *,
    order: str = "default",
    threshold: float = 0.5,
    task_id: int | None = None,
    run_id: str | None = None,
) -> int | None:
    base = [image.c.project_id == project_id, queue_condition(q)]
    order_by: Sequence[ColumnElement[object]] = [image.c.id]
    if order != "default":
        from visiofirm.db.uncertainty import order_expressions

        extra, order_by = order_expressions(order, threshold, task_id=task_id, run_id=run_id)
        base = [*base, *extra]
    with connection() as conn:
        for tier in queue_priorities(project_id, q, ranked=order != "default"):
            found: int | None = conn.execute(
                select(image.c.id).where(*base, tier).order_by(*order_by).limit(1)
            ).scalar_one_or_none()
            if found is not None:
                return found
    return None


def tasks_submitted(project_id: int, user_id: int) -> int:
    """Images this person submitted in the project, alone or as one of several."""
    with connection() as conn:
        return conn.execute(
            select(func.count())
            .select_from(image)
            .where(image.c.project_id == project_id, _own_work(user_id))
        ).scalar_one()


# ------------------------------------------------------------------ stage
def stage_of(project_id: int, image_id: int) -> StageRecord:
    found = stages_of(project_id, [image_id])
    if not found:
        raise NotFound("Image not found", image_id=image_id)
    return found[image_id]


def stages_of(project_id: int, image_ids: Collection[int]) -> dict[int, StageRecord]:
    """Where each of these images stands, in the order of their ids."""
    submitter = func.trim(users.c.first_name + " " + users.c.last_name)
    stages = (
        select(image.c.id, image.c.path, image.c.stage, image.c.submitted_by, submitter)
        .outerjoin(users, users.c.id == image.c.submitted_by)
        .where(among(image.c.id, image_ids), image.c.project_id == project_id)
    )
    with connection() as conn:
        return {row.id: StageRecord(*row[1:]) for row in conn.execute(stages.order_by(image.c.id))}


def set_stage(
    project_id: int, image_ids: Collection[int], stage: Stage, *, only_from: Sequence[Stage] = ()
) -> None:
    """Move images to ``stage``; with ``only_from``, only those in one of those stages."""
    if not image_ids:
        return
    where = [image.c.project_id == project_id, among(image.c.id, image_ids)]
    if only_from:
        where.append(image.c.stage.in_(only_from))
    with transaction() as conn:
        lock_rows(conn, image.c.id, image_ids)
        conn.execute(update(image).where(*where).values(stage=stage))


def mark_submitted(project_id: int, image_ids: Collection[int], user_id: int, stage: Stage) -> None:
    with transaction() as conn:
        conn.execute(
            update(image)
            .where(among(image.c.id, image_ids), image.c.project_id == project_id)
            .values(stage=stage, submitted_by=user_id)
        )


# ------------------------------------------------------------------ claims
def claim(image_id: int, user_id: int) -> None:
    """Take or renew a claim: the editor's heartbeat."""
    with transaction() as conn:
        renewed = conn.execute(
            update(image_claim)
            .where(image_claim.c.image_id == image_id, image_claim.c.user_id == user_id)
            .values(claimed_at=_now())
        ).rowcount
        if not renewed:
            conn.execute(
                insert_ignore(conn, image_claim).values(image_id=image_id, user_id=user_id, claimed_at=_now())
            )


def release(image_ids: Collection[int], user_id: int | None) -> None:
    """Give up a claim; with no user, every claim on the images, once the work they were for is done."""
    query = delete(image_claim).where(among(image_claim.c.image_id, image_ids))
    if user_id is not None:
        query = query.where(image_claim.c.user_id == user_id)
    with transaction() as conn:
        conn.execute(query)


def claims(conn: Connection, image_ids: Sequence[int]) -> dict[int, list[Holder]]:
    """The live claims on these images, oldest first."""
    found: dict[int, list[Holder]] = {}
    for row in conn.execute(
        select(
            image_claim.c.image_id,
            image_claim.c.user_id,
            image_claim.c.claimed_at,
            users.c.first_name,
            users.c.last_name,
        )
        .join(users, users.c.id == image_claim.c.user_id)
        .where(among(image_claim.c.image_id, image_ids), image_claim.c.claimed_at > _live())
        .order_by(image_claim.c.image_id, image_claim.c.claimed_at, image_claim.c.user_id)
    ):
        found.setdefault(row.image_id, []).append(
            _holder(row.user_id, row.first_name, row.last_name, since=row.claimed_at)
        )
    return found


# ------------------------------------------------------------------ tasks
def assignees(conn: Connection, project_id: int, image_ids: Sequence[int]) -> dict[int, list[Holder]]:
    """The open tasks on these images, oldest first."""
    found: dict[int, list[Holder]] = {}
    for row in conn.execute(
        select(
            review_assignment.c.image_id,
            review_assignment.c.assignee_id,
            review_assignment.c.kind,
            users.c.first_name,
            users.c.last_name,
        )
        .join(users, users.c.id == review_assignment.c.assignee_id)
        .where(
            review_assignment.c.project_id == project_id,
            among(review_assignment.c.image_id, image_ids),
            review_assignment.c.status == "open",
        )
        .order_by(review_assignment.c.image_id, review_assignment.c.id)
    ):
        found.setdefault(row.image_id, []).append(
            _holder(row.assignee_id, row.first_name, row.last_name, kind=row.kind)
        )
    return found


def _upsert_tasks(
    conn: Connection, project_id: int, kind: QueueKind, keys: list[dict[str, int]], **values: object
) -> None:
    """Write ``values`` on each (image, person) task of the kind, adding the missing ones."""
    key = [
        review_assignment.c.project_id == project_id,
        review_assignment.c.image_id == bindparam("image"),
        review_assignment.c.assignee_id == bindparam("person"),
        review_assignment.c.kind == kind,
    ]
    new = {"project_id": project_id, "image_id": bindparam("image"), "assignee_id": bindparam("person")}
    conn.execute(insert_ignore(conn, review_assignment).values(**new, kind=kind), keys)
    conn.execute(update(review_assignment).where(*key).values(**values), keys)


def assign(project_id: int, pairs: Sequence[tuple[int, int]], kind: QueueKind, assigned_by: int) -> None:
    """Open a task for each (image, person), reopening one that was done or skipped."""
    if not pairs:
        return
    keys = [{"image": image_id, "person": user_id} for image_id, user_id in pairs]
    with transaction() as conn:
        _upsert_tasks(
            conn,
            project_id,
            kind,
            keys,
            status="open",
            assigned_by=assigned_by,
            created_at=_now(),
            completed_at=None,
        )


def unassign(project_id: int, image_ids: Collection[int], kind: QueueKind) -> None:
    """Back to the pool: the images' open tasks of this kind go."""
    with transaction() as conn:
        conn.execute(
            delete(review_assignment).where(
                review_assignment.c.project_id == project_id,
                among(review_assignment.c.image_id, image_ids),
                review_assignment.c.kind == kind,
                review_assignment.c.status == "open",
            )
        )


def close_tasks(
    project_id: int,
    image_ids: Collection[int],
    user_id: int,
    kind: QueueKind,
    status: Literal["done", "skipped"],
) -> None:
    """Record that a person finished (``done``) or skipped these images, assigned or not."""
    keys = [{"image": image_id, "person": user_id} for image_id in image_ids]
    with transaction() as conn:
        _upsert_tasks(conn, project_id, kind, keys, status=status, completed_at=_now())
