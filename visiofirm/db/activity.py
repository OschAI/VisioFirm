"""What people did in a project in a period: each person's work, and each day's."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import ColumnElement, Connection, Integer, func, insert, select, type_coerce
from sqlalchemy.sql import Select

from visiofirm.core.days import Period
from visiofirm.db.days import local_day
from visiofirm.db.engine import connection, transaction
from visiofirm.db.scope import AnyTable, ProjectScope
from visiofirm.db.tables import (
    annotation,
    annotation_set,
    annotation_time,
    image,
    image_comment,
    prediction_decision,
    set_annotation,
)


@dataclass(slots=True)
class PersonsWork:
    images: int = 0  # annotated, in the final annotation or in a pass they submitted
    agreement: float | None = None  # the mean of those images'
    drawn: int = 0
    in_passes: int = 0  # objects of the passes they submitted
    seconds: float = 0.0
    timed_images: int = 0
    approved: int = 0
    issues: int = 0
    accepted: int = 0  # predictions
    rejected: int = 0


@dataclass(slots=True)
class DaysWork:
    images: int = 0
    objects: int = 0
    seconds: float = 0.0
    approved: int = 0
    accepted: int = 0  # predictions
    rejected: int = 0


@dataclass(frozen=True, slots=True)
class Annotated:
    """The images that people annotated."""

    images: int
    agreement: float | None  # the mean, an image counted for each person who annotated it


Conditions = tuple[ColumnElement[bool], ...]

# When a thing was done, by what it is about.
_DRAWN = func.coalesce(annotation.c.updated_at, annotation.c.created_at)
_PASSED = func.coalesce(annotation_set.c.submitted_at, annotation_set.c.updated_at)
_ACCEPTED = func.count().filter(prediction_decision.c.accepted.is_(True))
_REJECTED = func.count().filter(prediction_decision.c.accepted.is_(False))


class Activity:
    """The work on a project, whatever task is bound."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope
        self._of_project = image.c.project_id == scope.project_id

    # ------------------------------------------------------------------ time
    def add_time(self, image_id: int, user_id: int, seconds: float, started_at: datetime) -> float:
        """Record a visit to an image; all the seconds the person spent on it."""
        visit = {"image_id": image_id, "user_id": user_id, "seconds": seconds, "started_at": started_at}
        mine = (annotation_time.c.image_id == image_id, annotation_time.c.user_id == user_id)
        with transaction() as conn:
            conn.execute(insert(annotation_time).values(project_id=self._scope.project_id, **visit))
            total: float = conn.execute(select(func.sum(annotation_time.c.seconds)).where(*mine)).scalar_one()
        return total

    # --------------------------------------------------------------- figures
    def by_person(self, period: Period) -> dict[int, PersonsWork]:
        found: defaultdict[int, PersonsWork] = defaultdict(PersonsWork)
        with connection() as conn:
            for user_id, images, agreement in conn.execute(self._annotated_by_person(period)):
                found[user_id].images, found[user_id].agreement = images, agreement
            for user_id, number in conn.execute(self._drawn_by_person(period)):
                found[user_id].drawn = number
            for user_id, number in conn.execute(self._in_passes_by_person(period)):
                found[user_id].in_passes = number
            for user_id, seconds, images in conn.execute(self._time_by_person(period)):
                found[user_id].seconds, found[user_id].timed_images = seconds, images
            for user_id, number in conn.execute(self._approved_by_person(period)):
                found[user_id].approved = number
            for user_id, number in conn.execute(self._issues_by_person(period)):
                found[user_id].issues = number
            for user_id, accepted, rejected in conn.execute(self._decided_by_person(period)):
                found[user_id].accepted, found[user_id].rejected = accepted, rejected
        return dict(found)

    def by_day(self, period: Period) -> dict[date, DaysWork]:
        """The days on which something was done."""
        found: defaultdict[date, DaysWork] = defaultdict(DaysWork)
        with connection() as conn:
            for day, images, objects in self._drawn_by_day(conn, period):
                found[day].images, found[day].objects = images, objects
            for day, seconds in self._time_by_day(conn, period):
                found[day].seconds = seconds
            for day, number in self._approved_by_day(conn, period):
                found[day].approved = number
            for day, accepted, rejected in self._decided_by_day(conn, period):
                found[day].accepted, found[day].rejected = accepted, rejected
        return dict(found)

    def annotated(self, period: Period) -> Annotated:
        worked = self._annotated_images(period)
        both = worked.join(image, image.c.id == worked.c.image_id)
        numbers = select(func.count(worked.c.image_id.distinct()), func.avg(image.c.agreement))
        with connection() as conn:
            images, agreement = conn.execute(numbers.select_from(both)).one()
        return Annotated(images, agreement)

    # ------------------------------------------------------------- per person
    def _annotated_images(self, period: Period) -> AnyTable:
        """Each person with each image they annotated, once."""
        drew = select(annotation.c.user_id, annotation.c.image_id).join(image)
        passed = select(annotation_set.c.owner_id, annotation_set.c.image_id).join(image)
        return (
            drew.where(annotation.c.user_id.is_not(None), *self._drawn(period))
            .union(passed.where(*self._passed(period)))
            .subquery()
        )

    def _annotated_by_person(self, period: Period) -> Select[int, int, float | None]:
        worked = self._annotated_images(period)
        numbers = select(type_coerce(worked.c.user_id, Integer), func.count(), func.avg(image.c.agreement))
        return numbers.join(image, image.c.id == worked.c.image_id).group_by(worked.c.user_id)

    def _drawn_by_person(self, period: Period) -> Select[int, int]:
        person = annotation.c.user_id
        numbers = select(person, func.count()).join(image, image.c.id == annotation.c.image_id)
        return numbers.where(person.is_not(None), *self._drawn(period)).group_by(person)

    def _in_passes_by_person(self, period: Period) -> Select[int, int]:
        numbers = select(annotation_set.c.owner_id, func.count(set_annotation.c.id))
        numbers = numbers.join(set_annotation, set_annotation.c.set_id == annotation_set.c.id)
        numbers = numbers.join(image, image.c.id == annotation_set.c.image_id)
        return numbers.where(*self._passed(period)).group_by(annotation_set.c.owner_id)

    def _time_by_person(self, period: Period) -> Select[int, float, int]:
        spent, images = func.sum(annotation_time.c.seconds), func.count(annotation_time.c.image_id.distinct())
        numbers = select(annotation_time.c.user_id, spent, images)
        return numbers.where(*self._timed(period)).group_by(annotation_time.c.user_id)

    def _approved_by_person(self, period: Period) -> Select[int, int]:
        person = image.c.reviewed_by
        numbers = select(person, func.count())
        return numbers.where(person.is_not(None), *self._approved(period)).group_by(person)

    def _issues_by_person(self, period: Period) -> Select[int, int]:
        numbers = select(image_comment.c.author_id, func.count())
        numbers = numbers.join(image, image.c.id == image_comment.c.image_id)
        filed = (
            self._of_project,
            image_comment.c.kind == "issue",
            *_within(image_comment.c.created_at, period),
        )
        return numbers.where(*filed).group_by(image_comment.c.author_id)

    def _decided_by_person(self, period: Period) -> Select[int, int, int]:
        person = prediction_decision.c.user_id
        numbers = select(person, _ACCEPTED, _REJECTED)
        return numbers.where(person.is_not(None), *self._decided(period)).group_by(person)

    # ---------------------------------------------------------------- per day
    # One expression in a SELECT and its GROUP BY, or PostgreSQL would not see that they are the same.
    def _drawn_by_day(self, conn: Connection, period: Period) -> Iterable[tuple[date, int, int]]:
        day = _day(_DRAWN, period)
        numbers = select(day, func.count(annotation.c.image_id.distinct()), func.count())
        numbers = numbers.join(image, image.c.id == annotation.c.image_id)
        rows = conn.execute(numbers.where(*self._drawn(period)).group_by(day))
        return [(_date(at), images, objects) for at, images, objects in rows]

    def _time_by_day(self, conn: Connection, period: Period) -> Iterable[tuple[date, float]]:
        day = _day(annotation_time.c.started_at, period)
        numbers = select(day, func.sum(annotation_time.c.seconds)).where(*self._timed(period))
        return [(_date(at), seconds) for at, seconds in conn.execute(numbers.group_by(day))]

    def _approved_by_day(self, conn: Connection, period: Period) -> Iterable[tuple[date, int]]:
        day = _day(image.c.reviewed_at, period)
        numbers = select(day, func.count()).select_from(image).where(*self._approved(period))
        return [(_date(at), number) for at, number in conn.execute(numbers.group_by(day))]

    def _decided_by_day(self, conn: Connection, period: Period) -> Iterable[tuple[date, int, int]]:
        day = _day(prediction_decision.c.ts, period)
        numbers = select(day, _ACCEPTED, _REJECTED).where(*self._decided(period))
        return [(_date(at), yes, no) for at, yes, no in conn.execute(numbers.group_by(day))]

    # ------------------------------------------------------- done in a period
    def _drawn(self, period: Period) -> Conditions:
        """People's annotations, joined with their images."""
        return self._of_project, annotation.c.confidence.is_(None), *_within(_DRAWN, period)

    def _passed(self, period: Period) -> Conditions:
        """The passes they submitted, joined with their images."""
        return self._of_project, annotation_set.c.status == "submitted", *_within(_PASSED, period)

    def _timed(self, period: Period) -> Conditions:
        mine = annotation_time.c.project_id == self._scope.project_id
        return mine, *_within(annotation_time.c.started_at, period)

    def _approved(self, period: Period) -> Conditions:
        return self._of_project, *_within(image.c.reviewed_at, period)

    def _decided(self, period: Period) -> Conditions:
        mine = prediction_decision.c.project_id == self._scope.project_id
        return mine, *_within(prediction_decision.c.ts, period)


def _within(moment: ColumnElement[datetime], period: Period) -> Conditions:
    return moment >= period.start, moment < period.end


def _day(moment: ColumnElement[datetime], period: Period) -> ColumnElement[str]:
    return local_day(moment, period.start, period.end, period.tz)


def _date(day: date | str) -> date:
    """A day as the database gives it: SQLite has it as text."""
    return day if isinstance(day, date) else date.fromisoformat(day)
