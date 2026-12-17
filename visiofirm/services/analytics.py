"""Active time tracking and the project analytics behind the Analytics tab.

``log_time`` stores the active seconds the editor reports for one image visit
(idle gaps above a minute are already removed in the browser). ``project_analytics``
counts, for a date range, each person's images, objects, time per image,
accept/reject rates, agreement and accuracy (W1 pass agreement), and each day's
throughput. The admin Usage page reads the same active time and accuracy.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta, tzinfo

from sqlalchemy import ColumnElement, func, insert, select

from visiofirm.days import day_start, local_day, today, zone
from visiofirm.db.engine import among, connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import (
    _now,
    annotation,
    annotation_set,
    annotation_time,
    image,
    image_comment,
    prediction_decision,
    set_annotation,
    users,
)
from visiofirm.domain import Annotation
from visiofirm.errors import ValidationFailed
from visiofirm.models.user import user_initials
from visiofirm.schemas import (
    AnalyticsTotals,
    DayAnalytics,
    PersonAnalytics,
    ProjectAnalytics,
    TimeRecorded,
)
from visiofirm.services.agreement import Participant, compare


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _day_of(value: object) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:10]


# ------------------------------------------------------------- time tracking
def log_time(
    repo: ProjectRepository,
    filename: str,
    user_id: int,
    seconds: float,
    *,
    started_at: datetime | None = None,
) -> TimeRecorded:
    """Store one image visit's active seconds and return the person's total on it."""
    record = repo.image_by_path(repo.image_path(filename))
    if record is None:
        from visiofirm.errors import NotFound

        raise NotFound("Image not found in project", image=filename)
    rounded = round(float(seconds), 2)
    if rounded <= 0:
        raise ValidationFailed("Time must be positive", seconds=seconds)
    moment = started_at or _now()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    with transaction() as conn:
        conn.execute(
            insert(annotation_time).values(
                project_id=repo.project_id,
                image_id=record.image_id,
                user_id=user_id,
                seconds=rounded,
                started_at=moment,
            )
        )
        total = conn.execute(
            select(func.coalesce(func.sum(annotation_time.c.seconds), 0.0)).where(
                annotation_time.c.project_id == repo.project_id,
                annotation_time.c.image_id == record.image_id,
                annotation_time.c.user_id == user_id,
            )
        ).scalar_one()
    return TimeRecorded(image=filename, recorded=rounded, total=round(float(total), 2))


# ---------------------------------------------------------------- analytics
def _window(
    from_date: date | None, to_date: date | None, days: int, tz: tzinfo
) -> tuple[date, date, datetime, datetime]:
    end_day = to_date or today(tz)
    start_day = from_date or (end_day - timedelta(days=max(1, days) - 1))
    if start_day > end_day:
        raise ValidationFailed(
            "from cannot be after to", **{"from": start_day.isoformat(), "to": end_day.isoformat()}
        )
    return start_day, end_day, day_start(start_day, tz), day_start(end_day + timedelta(days=1), tz)


def _usernames() -> dict[int, tuple[str, str]]:
    with connection() as conn:
        rows = conn.execute(select(users.c.id, users.c.username, users.c.first_name, users.c.last_name)).all()
    return {int(uid): (str(username), f"{first} {last}".strip()) for uid, username, first, last in rows}


def _accuracy_by_user(repo: ProjectRepository, start: datetime, end: datetime) -> dict[int, float]:
    """Mean pairwise F1 of each person's submitted passes against the other passes on the same images."""
    with connection() as conn:
        rows = conn.execute(
            select(annotation_set.c.id, annotation_set.c.image_id, annotation_set.c.owner_id)
            .select_from(annotation_set.join(image, image.c.id == annotation_set.c.image_id))
            .where(
                image.c.project_id == repo.project_id,
                annotation_set.c.status == "submitted",
                func.coalesce(annotation_set.c.submitted_at, annotation_set.c.updated_at) >= start,
                func.coalesce(annotation_set.c.submitted_at, annotation_set.c.updated_at) < end,
            )
        ).all()
        if not rows:
            return {}
        by_image: dict[int, set[int]] = defaultdict(set)
        for set_id, image_id, _owner in rows:
            by_image[int(image_id)].add(int(set_id))
        image_ids = list(by_image)
        submitted: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for set_id, image_id, owner_id in conn.execute(
            select(annotation_set.c.id, annotation_set.c.image_id, annotation_set.c.owner_id).where(
                among(annotation_set.c.image_id, image_ids), annotation_set.c.status == "submitted"
            )
        ):
            submitted[int(image_id)].append((int(set_id), int(owner_id)))
        objects: dict[int, dict[int, list[Annotation]]] = defaultdict(lambda: defaultdict(list))
        statement = (
            repo._set_objects()
            .add_columns(set_annotation.c.set_id.label("of_set"))
            .where(
                among(annotation_set.c.image_id, image_ids),
                annotation_set.c.status == "submitted",
            )
            .order_by(set_annotation.c.id)
        )
        for row in conn.execute(statement).mappings():
            objects[int(row["image_id"])][int(row["of_set"])].append(Annotation.from_row(row))
    scores: dict[int, list[float]] = defaultdict(list)
    for image_id, window_sets in by_image.items():
        sets = submitted.get(image_id, [])
        if len(sets) < 2:
            continue
        image_objects = objects.get(image_id, {})
        participants = [
            Participant(f"set:{set_id}", image_objects.get(set_id, [])) for set_id, _owner in sets
        ]
        owners = dict(sets)
        result = compare(participants)
        for (a, b), value in result.pairwise.items():
            set_a = int(a.split(":", 1)[1])
            set_b = int(b.split(":", 1)[1])
            if set_a in window_sets:
                scores[owners.get(set_a, 0)].append(value)
            if set_b in window_sets:
                scores[owners.get(set_b, 0)].append(value)
    return {uid: round(sum(values) / len(values), 4) for uid, values in scores.items() if values and uid}


def project_analytics(
    repo: ProjectRepository,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    days: int = 30,
    tz: str | None = None,
) -> ProjectAnalytics:
    """Per-person and per-day counts for a period of one project; the days are those of ``tz``."""
    clock = zone(tz)
    start_day, end_day, start, end = _window(from_date, to_date, days, clock)

    def day_of(column: ColumnElement[datetime]) -> ColumnElement[str]:
        return local_day(column, start, end, clock)

    project = repo.project_id
    human = annotation.c.confidence.is_(None)
    annotation_ts = func.coalesce(annotation.c.updated_at, annotation.c.created_at)

    # Images each person annotated (final annotations or submitted passes).
    human_images = (
        select(annotation.c.user_id.label("uid"), annotation.c.image_id.label("iid"))
        .select_from(annotation.join(image, image.c.id == annotation.c.image_id))
        .where(
            image.c.project_id == project,
            annotation.c.user_id.is_not(None),
            human,
            annotation_ts >= start,
            annotation_ts < end,
        )
        .distinct()
    )
    set_images = (
        select(annotation_set.c.owner_id.label("uid"), annotation_set.c.image_id.label("iid"))
        .select_from(annotation_set.join(image, image.c.id == annotation_set.c.image_id))
        .where(
            image.c.project_id == project,
            annotation_set.c.status == "submitted",
            func.coalesce(annotation_set.c.submitted_at, annotation_set.c.updated_at) >= start,
            func.coalesce(annotation_set.c.submitted_at, annotation_set.c.updated_at) < end,
        )
        .distinct()
    )
    union_imgs = human_images.union(set_images).subquery()

    with connection() as conn:
        images_by_user = dict(
            conn.execute(
                select(union_imgs.c.uid, func.count(func.distinct(union_imgs.c.iid))).group_by(
                    union_imgs.c.uid
                )
            ).all()
        )
        agreement_by_user = dict(
            conn.execute(
                select(union_imgs.c.uid, func.avg(image.c.agreement))
                .select_from(union_imgs.join(image, image.c.id == union_imgs.c.iid))
                .where(image.c.agreement.is_not(None))
                .group_by(union_imgs.c.uid)
            ).all()
        )
        objects_human = dict(
            conn.execute(
                select(annotation.c.user_id, func.count(annotation.c.id))
                .select_from(annotation.join(image, image.c.id == annotation.c.image_id))
                .where(
                    image.c.project_id == project,
                    annotation.c.user_id.is_not(None),
                    human,
                    annotation_ts >= start,
                    annotation_ts < end,
                )
                .group_by(annotation.c.user_id)
            ).all()
        )
        objects_set = dict(
            conn.execute(
                select(annotation_set.c.owner_id, func.count(set_annotation.c.id))
                .select_from(
                    set_annotation.join(annotation_set, set_annotation.c.set_id == annotation_set.c.id).join(
                        image, image.c.id == annotation_set.c.image_id
                    )
                )
                .where(
                    image.c.project_id == project,
                    annotation_set.c.status == "submitted",
                    func.coalesce(annotation_set.c.submitted_at, annotation_set.c.updated_at) >= start,
                    func.coalesce(annotation_set.c.submitted_at, annotation_set.c.updated_at) < end,
                )
                .group_by(annotation_set.c.owner_id)
            ).all()
        )
        time_by_user = dict(
            conn.execute(
                select(annotation_time.c.user_id, func.sum(annotation_time.c.seconds))
                .where(
                    annotation_time.c.project_id == project,
                    annotation_time.c.started_at >= start,
                    annotation_time.c.started_at < end,
                )
                .group_by(annotation_time.c.user_id)
            ).all()
        )
        timed_images_by_user = dict(
            conn.execute(
                select(annotation_time.c.user_id, func.count(func.distinct(annotation_time.c.image_id)))
                .where(
                    annotation_time.c.project_id == project,
                    annotation_time.c.started_at >= start,
                    annotation_time.c.started_at < end,
                )
                .group_by(annotation_time.c.user_id)
            ).all()
        )
        reviews_by_user = dict(
            conn.execute(
                select(image.c.reviewed_by, func.count(image.c.id))
                .where(
                    image.c.project_id == project,
                    image.c.reviewed_by.is_not(None),
                    image.c.reviewed_at >= start,
                    image.c.reviewed_at < end,
                )
                .group_by(image.c.reviewed_by)
            ).all()
        )
        rejections_by_user = dict(
            conn.execute(
                select(image_comment.c.author_id, func.count(image_comment.c.id))
                .select_from(image_comment.join(image, image.c.id == image_comment.c.image_id))
                .where(
                    image.c.project_id == project,
                    image_comment.c.kind == "issue",
                    image_comment.c.created_at >= start,
                    image_comment.c.created_at < end,
                )
                .group_by(image_comment.c.author_id)
            ).all()
        )
        accepted_by_user = dict(
            conn.execute(
                select(prediction_decision.c.user_id, func.count(prediction_decision.c.id))
                .where(
                    prediction_decision.c.project_id == project,
                    prediction_decision.c.user_id.is_not(None),
                    prediction_decision.c.accepted.is_(True),
                    prediction_decision.c.ts >= start,
                    prediction_decision.c.ts < end,
                )
                .group_by(prediction_decision.c.user_id)
            ).all()
        )
        rejected_by_user = dict(
            conn.execute(
                select(prediction_decision.c.user_id, func.count(prediction_decision.c.id))
                .where(
                    prediction_decision.c.project_id == project,
                    prediction_decision.c.user_id.is_not(None),
                    prediction_decision.c.accepted.is_(False),
                    prediction_decision.c.ts >= start,
                    prediction_decision.c.ts < end,
                )
                .group_by(prediction_decision.c.user_id)
            ).all()
        )

        # Per day.
        day_images: dict[str, int] = {}
        day_objects: dict[str, int] = {}
        # One expression in each SELECT and its GROUP BY, or PostgreSQL would not see they are the same.
        worked = day_of(annotation_ts)
        for day, images_count, objects_count in conn.execute(
            select(
                worked,
                func.count(func.distinct(annotation.c.image_id)),
                func.count(annotation.c.id),
            )
            .select_from(annotation.join(image, image.c.id == annotation.c.image_id))
            .where(image.c.project_id == project, human, annotation_ts >= start, annotation_ts < end)
            .group_by(worked)
        ):
            key = _day_of(day)
            day_images[key] = int(images_count)
            day_objects[key] = int(objects_count)
        active = day_of(annotation_time.c.started_at)
        day_time: dict[str, float] = {
            _day_of(day): float(seconds or 0.0)
            for day, seconds in conn.execute(
                select(active, func.sum(annotation_time.c.seconds))
                .where(
                    annotation_time.c.project_id == project,
                    annotation_time.c.started_at >= start,
                    annotation_time.c.started_at < end,
                )
                .group_by(active)
            )
        }
        reviewed = day_of(image.c.reviewed_at)
        day_reviewed: dict[str, int] = {
            _day_of(day): int(count)
            for day, count in conn.execute(
                select(reviewed, func.count(image.c.id))
                .where(
                    image.c.project_id == project,
                    image.c.reviewed_at >= start,
                    image.c.reviewed_at < end,
                )
                .group_by(reviewed)
            )
        }
        day_accepted: dict[str, int] = {}
        day_rejected: dict[str, int] = {}
        decided = day_of(prediction_decision.c.ts)
        for day, accepted, rejected in conn.execute(
            select(
                decided,
                func.count(prediction_decision.c.id).filter(prediction_decision.c.accepted.is_(True)),
                func.count(prediction_decision.c.id).filter(prediction_decision.c.accepted.is_(False)),
            )
            .where(
                prediction_decision.c.project_id == project,
                prediction_decision.c.ts >= start,
                prediction_decision.c.ts < end,
            )
            .group_by(decided)
        ):
            key = _day_of(day)
            day_accepted[key] = int(accepted)
            day_rejected[key] = int(rejected)

        # Totals.
        total_images = int(
            conn.execute(select(func.count(image.c.id)).where(image.c.project_id == project)).scalar_one()
        )
        annotated_images = int(conn.execute(select(func.count(func.distinct(union_imgs.c.iid)))).scalar_one())
        reviewed_images = int(
            conn.execute(
                select(func.count(image.c.id)).where(
                    image.c.project_id == project,
                    image.c.reviewed_at >= start,
                    image.c.reviewed_at < end,
                )
            ).scalar_one()
        )
        total_objects_human = int(
            conn.execute(
                select(func.count(annotation.c.id))
                .select_from(annotation.join(image, image.c.id == annotation.c.image_id))
                .where(image.c.project_id == project, human, annotation_ts >= start, annotation_ts < end)
            ).scalar_one()
        )
        total_objects_set = int(
            conn.execute(
                select(func.count(set_annotation.c.id))
                .select_from(
                    set_annotation.join(annotation_set, set_annotation.c.set_id == annotation_set.c.id).join(
                        image, image.c.id == annotation_set.c.image_id
                    )
                )
                .where(
                    image.c.project_id == project,
                    annotation_set.c.status == "submitted",
                    func.coalesce(annotation_set.c.submitted_at, annotation_set.c.updated_at) >= start,
                    func.coalesce(annotation_set.c.submitted_at, annotation_set.c.updated_at) < end,
                )
            ).scalar_one()
        )
        total_time = float(
            conn.execute(
                select(func.coalesce(func.sum(annotation_time.c.seconds), 0.0)).where(
                    annotation_time.c.project_id == project,
                    annotation_time.c.started_at >= start,
                    annotation_time.c.started_at < end,
                )
            ).scalar_one()
        )
        total_accepted = int(
            conn.execute(
                select(func.count(prediction_decision.c.id)).where(
                    prediction_decision.c.project_id == project,
                    prediction_decision.c.accepted.is_(True),
                    prediction_decision.c.ts >= start,
                    prediction_decision.c.ts < end,
                )
            ).scalar_one()
        )
        total_rejected = int(
            conn.execute(
                select(func.count(prediction_decision.c.id)).where(
                    prediction_decision.c.project_id == project,
                    prediction_decision.c.accepted.is_(False),
                    prediction_decision.c.ts >= start,
                    prediction_decision.c.ts < end,
                )
            ).scalar_one()
        )
        total_agreement = conn.execute(
            select(func.avg(image.c.agreement))
            .select_from(union_imgs.join(image, image.c.id == union_imgs.c.iid))
            .where(image.c.agreement.is_not(None))
        ).scalar_one()

    accuracy = _accuracy_by_user(repo, start, end)
    people_names = _usernames()
    activity_users = (
        set(images_by_user)
        | set(time_by_user)
        | set(reviews_by_user)
        | set(rejections_by_user)
        | set(accepted_by_user)
        | set(rejected_by_user)
        | set(objects_human)
        | set(objects_set)
    )
    people: list[PersonAnalytics] = []
    for uid in activity_users:
        username, name = people_names.get(int(uid), (f"user-{uid}", f"User {uid}"))
        images_count = int(images_by_user.get(uid, 0))
        timed = int(timed_images_by_user.get(uid, 0))
        seconds = round(float(time_by_user.get(uid) or 0.0), 2)
        denominator = images_count or timed
        reviews_accepted = int(reviews_by_user.get(uid, 0))
        reviews_rejected = int(rejections_by_user.get(uid, 0))
        pred_accepted = int(accepted_by_user.get(uid, 0))
        pred_rejected = int(rejected_by_user.get(uid, 0))
        agreement = agreement_by_user.get(uid)
        people.append(
            PersonAnalytics(
                user_id=int(uid),
                username=username,
                name=name,
                initials=user_initials(int(uid)),
                images=images_count,
                objects=int(objects_human.get(uid, 0)) + int(objects_set.get(uid, 0)),
                time_seconds=seconds,
                time_per_image=round(seconds / denominator, 2) if denominator else None,
                reviews_accepted=reviews_accepted,
                reviews_rejected=reviews_rejected,
                review_accept_rate=_rate(reviews_accepted, reviews_accepted + reviews_rejected),
                predictions_accepted=pred_accepted,
                predictions_rejected=pred_rejected,
                accept_rate=_rate(pred_accepted, pred_accepted + pred_rejected),
                agreement=round(float(agreement), 4) if agreement is not None else None,
                accuracy=accuracy.get(int(uid)),
            )
        )
    people.sort(key=lambda p: (-p.time_seconds, -p.objects, p.username))

    by_day: list[DayAnalytics] = []
    cursor = start_day
    while cursor <= end_day:
        key = cursor.isoformat()
        by_day.append(
            DayAnalytics(
                day=key,
                images=day_images.get(key, 0),
                objects=day_objects.get(key, 0),
                time_seconds=round(day_time.get(key, 0.0), 2),
                reviewed=day_reviewed.get(key, 0),
                predictions_accepted=day_accepted.get(key, 0),
                predictions_rejected=day_rejected.get(key, 0),
            )
        )
        cursor += timedelta(days=1)

    total_objects = total_objects_human + total_objects_set
    totals = AnalyticsTotals(
        images=total_images,
        annotated_images=annotated_images,
        reviewed_images=reviewed_images,
        objects=total_objects,
        time_seconds=round(total_time, 2),
        time_per_image=round(total_time / annotated_images, 2) if annotated_images else None,
        predictions_accepted=total_accepted,
        predictions_rejected=total_rejected,
        accept_rate=_rate(total_accepted, total_accepted + total_rejected),
        agreement=round(float(total_agreement), 4) if total_agreement is not None else None,
    )
    return ProjectAnalytics(
        project=repo.folder,
        from_date=start_day.isoformat(),
        to_date=end_day.isoformat(),
        tz=str(clock),
        totals=totals,
        people=people,
        by_day=by_day,
    )


CSV_COLUMNS = (
    "section",
    "name",
    "username",
    "day",
    "images",
    "objects",
    "time_seconds",
    "time_per_image",
    "reviews_accepted",
    "reviews_rejected",
    "review_accept_rate",
    "predictions_accepted",
    "predictions_rejected",
    "accept_rate",
    "agreement",
    "accuracy",
)


def _csv_cell(value: object) -> object:
    """Neutralise spreadsheet formulas in user-controlled text cells."""
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def analytics_csv(data: ProjectAnalytics) -> str:
    """The analytics tables as CSV: a totals row, one row per person and one per day."""
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")

    def write(cells: list[object]) -> None:
        writer.writerow([_csv_cell(cell) for cell in cells])

    write(list(CSV_COLUMNS))
    totals = data.totals
    write(
        [
            "total",
            data.project,
            "",
            "",
            totals.images,
            totals.objects,
            totals.time_seconds,
            "" if totals.time_per_image is None else totals.time_per_image,
            0,
            0,
            "",
            totals.predictions_accepted,
            totals.predictions_rejected,
            "" if totals.accept_rate is None else totals.accept_rate,
            "" if totals.agreement is None else totals.agreement,
            "",
        ]
    )
    for person in data.people:
        write(
            [
                "person",
                person.name,
                person.username,
                "",
                person.images,
                person.objects,
                person.time_seconds,
                "" if person.time_per_image is None else person.time_per_image,
                person.reviews_accepted,
                person.reviews_rejected,
                "" if person.review_accept_rate is None else person.review_accept_rate,
                person.predictions_accepted,
                person.predictions_rejected,
                "" if person.accept_rate is None else person.accept_rate,
                "" if person.agreement is None else person.agreement,
                "" if person.accuracy is None else person.accuracy,
            ]
        )
    for day in data.by_day:
        write(
            [
                "day",
                "",
                "",
                day.day,
                day.images,
                day.objects,
                day.time_seconds,
                "",
                0,
                0,
                "",
                day.predictions_accepted,
                day.predictions_rejected,
                "",
                "",
                "",
            ]
        )
    return out.getvalue()


__all__ = ["CSV_COLUMNS", "analytics_csv", "log_time", "project_analytics"]
