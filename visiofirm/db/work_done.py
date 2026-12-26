"""The work done on an install in a period: counted by day, or by organisation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TypeVar

from sqlalchemy import ColumnElement, Connection, func, select
from sqlalchemy.sql.elements import SQLCoreOperations

from visiofirm.core.days import Period
from visiofirm.db.days import local_day
from visiofirm.db.engine import connection
from visiofirm.db.tables import annotation_time, image, organisation, prediction_decision, project

K = TypeVar("K")
Moment = ColumnElement[datetime]


@dataclass(frozen=True, slots=True)
class Work:
    """``people``: images and frames marked finished. ``accepted``, ``rejected``: predictions. ``seconds``: active."""

    people: int = 0
    accepted: int = 0
    rejected: int = 0
    seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class WorkOfOrganisation:
    slug: str
    name: str
    work: Work


def by_day(period: Period, org_id: int | None = None) -> dict[str, Work]:
    """The days on which something was done, as YYYY-MM-DD."""

    def day(moment: Moment) -> ColumnElement[str]:
        return local_day(moment, period.start, period.end, period.tz)

    with connection() as conn:
        done = _Done(conn, period.start, org_id)
        return _together(
            _by_text(done.people(day(image.c.reviewed_at))),
            _by_text(done.decisions(day(prediction_decision.c.ts), accepted=True)),
            _by_text(done.decisions(day(prediction_decision.c.ts), accepted=False)),
            _by_text(done.seconds(day(annotation_time.c.started_at))),
        )


def by_organisation(since: datetime, org_id: int | None = None) -> list[WorkOfOrganisation]:
    """Those where something was done."""
    named = select(organisation.c.id, organisation.c.slug, organisation.c.name)
    with connection() as conn:
        done = _Done(conn, since, org_id)
        work = _together(
            done.people(project.c.org_id),
            done.decisions(project.c.org_id, accepted=True),
            done.decisions(project.c.org_id, accepted=False),
            done.seconds(project.c.org_id),
        )
        rows = conn.execute(named).all()
    return [WorkOfOrganisation(slug, name, work[key]) for key, slug, name in rows if key in work]


@dataclass(frozen=True, slots=True)
class _Done:
    conn: Connection
    since: datetime
    org_id: int | None  # None: of every organisation

    def _where(self, moment: SQLCoreOperations[datetime]) -> list[ColumnElement[bool]]:
        narrowed = [] if self.org_id is None else [project.c.org_id == self.org_id]
        return [moment >= self.since, *narrowed]

    def people(self, group: ColumnElement[K]) -> dict[K, int]:
        query = (
            select(group, func.count())
            .select_from(image.join(project, project.c.id == image.c.project_id))
            .where(*self._where(image.c.reviewed_at), image.c.reviewed_by.is_not(None))
            .group_by(group)
        )
        return {key: count for key, count in self.conn.execute(query)}

    def decisions(self, group: ColumnElement[K], *, accepted: bool) -> dict[K, int]:
        query = (
            select(group, func.count())
            .select_from(prediction_decision.join(project, project.c.id == prediction_decision.c.project_id))
            .where(*self._where(prediction_decision.c.ts), prediction_decision.c.accepted.is_(accepted))
            .group_by(group)
        )
        return {key: count for key, count in self.conn.execute(query)}

    def seconds(self, group: ColumnElement[K]) -> dict[K, float]:
        query = (
            select(group, func.sum(annotation_time.c.seconds))
            .select_from(annotation_time.join(project, project.c.id == annotation_time.c.project_id))
            .where(*self._where(annotation_time.c.started_at))
            .group_by(group)
        )
        return {key: float(total) for key, total in self.conn.execute(query)}


N = TypeVar("N", int, float)


def _by_text(found: Mapping[str, N]) -> dict[str, N]:
    """PostgreSQL answers a day with a date, SQLite with its text."""
    return {str(day): number for day, number in found.items()}


def _together(
    people: Mapping[K, int], accepted: Mapping[K, int], rejected: Mapping[K, int], seconds: Mapping[K, float]
) -> dict[K, Work]:
    keys = [*people, *accepted, *rejected, *(key for key, total in seconds.items() if total)]
    return {
        key: Work(people.get(key, 0), accepted.get(key, 0), rejected.get(key, 0), seconds.get(key, 0.0))
        for key in keys
    }
