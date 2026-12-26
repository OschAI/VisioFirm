"""The analytics of a project: for a range of days each person's work, and each day's."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import date, timedelta

from visiofirm.accounts.user import initials_of
from visiofirm.core.days import Period, today, zone
from visiofirm.db.activity import DaysWork, PersonsWork
from visiofirm.db.engine import at_one_moment
from visiofirm.db.image_browser import EVERY
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.users import get_account_store
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.analytics import AnalyticsTotals, DayAnalytics, PersonAnalytics, ProjectAnalytics
from visiofirm.services.analytics.accuracy import accuracy_by_person


@at_one_moment()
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
    last = to_date or today(clock)
    period = Period(from_date or last - timedelta(days=max(1, days) - 1), last, clock)
    if period.first > period.last:
        said = {"from": period.first.isoformat(), "to": period.last.isoformat()}
        raise ValidationFailed("from cannot be after to", **said)
    by_person, by_day = repo.activity.by_person(period), repo.activity.by_day(period)
    return ProjectAnalytics(
        project=repo.folder,
        from_date=period.first.isoformat(),
        to_date=period.last.isoformat(),
        tz=str(clock),
        totals=_totals(repo, period, by_person.values(), by_day.values()),
        people=_people(by_person, accuracy_by_person(repo, period)),
        by_day=[_day(day, by_day.get(day, DaysWork())) for day in period.days()],
    )


def _totals(
    repo: ProjectRepository, period: Period, people: Collection[PersonsWork], days: Collection[DaysWork]
) -> AnalyticsTotals:
    annotated = repo.activity.annotated(period)
    seconds = sum(day.seconds for day in days)
    accepted, rejected = sum(day.accepted for day in days), sum(day.rejected for day in days)
    return AnalyticsTotals(
        images=repo.browser.count(EVERY),
        annotated_images=annotated.images,
        reviewed_images=sum(day.approved for day in days),
        objects=sum(day.objects for day in days) + sum(person.in_passes for person in people),
        time_seconds=round(seconds, 2),
        time_per_image=round(seconds / annotated.images, 2) if annotated.images else None,
        predictions_accepted=accepted,
        predictions_rejected=rejected,
        accept_rate=_rate(accepted, rejected),
        agreement=_rounded(annotated.agreement),
    )


def _people(found: Mapping[int, PersonsWork], accuracy: Mapping[int, float]) -> list[PersonAnalytics]:
    """Those who spent the most time first."""
    accounts = {account.id: account for account in get_account_store().by_ids(found)}
    initials = initials_of(found)
    people = []
    for user_id, work in found.items():
        account = accounts.get(user_id)
        images, seconds = work.images or work.timed_images, round(work.seconds, 2)
        people.append(
            PersonAnalytics(
                user_id=user_id,
                username=account.username if account else f"user-{user_id}",
                name=f"{account.first_name} {account.last_name}".strip() if account else f"User {user_id}",
                initials=initials.get(user_id),
                images=work.images,
                objects=work.drawn + work.in_passes,
                time_seconds=seconds,
                time_per_image=round(seconds / images, 2) if images else None,
                reviews_accepted=work.approved,
                reviews_rejected=work.issues,
                review_accept_rate=_rate(work.approved, work.issues),
                predictions_accepted=work.accepted,
                predictions_rejected=work.rejected,
                accept_rate=_rate(work.accepted, work.rejected),
                agreement=_rounded(work.agreement),
                accuracy=accuracy.get(user_id),
            )
        )
    return sorted(people, key=lambda one: (-one.time_seconds, -one.objects, one.username))


def _day(day: date, work: DaysWork) -> DayAnalytics:
    return DayAnalytics(
        day=day.isoformat(),
        images=work.images,
        objects=work.objects,
        time_seconds=round(work.seconds, 2),
        reviewed=work.approved,
        predictions_accepted=work.accepted,
        predictions_rejected=work.rejected,
    )


def _rate(accepted: int, rejected: int) -> float | None:
    decided = accepted + rejected
    return round(accepted / decided, 4) if decided else None


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 4)
