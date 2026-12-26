"""Every figure of the analytics page, of a small project whose rows are counted by hand.

Times are UTC, the days are those of Paris, where the clocks go forward on 29 March 2026.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from conftest import ensure_organisation
from sqlalchemy import insert, update

from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import (
    annotation,
    annotation_set,
    annotation_time,
    image,
    image_comment,
    prediction_decision,
    set_annotation,
    users,
)
from visiofirm.domain import SetupType
from visiofirm.schemas.analytics import ProjectAnalytics
from visiofirm.services.analytics.report import project_analytics
from visiofirm.services.analytics.table import analytics_csv

PEOPLE = ("ada", "ben", "cyd", "dot")
PERIOD = {"from_date": date(2026, 3, 28), "to_date": date(2026, 3, 30), "tz": "Europe/Paris"}


def _at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 3, day, hour, minute, tzinfo=UTC)


@pytest.fixture
def seeded(tmp_path: Path) -> tuple[ProjectRepository, dict[str, int]]:
    name = f"Figures{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        tmp_path / name, name=name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    repo.classes.add(["car"])
    repo.images.add([(str(repo.images.path(f"i{n}.png")), 64, 48) for n in range(4)])
    one, two, three, _four = (found.image_id for found in repo.images.all())
    task = repo.tasks.current().task_id
    suffix = uuid.uuid4().hex[:8]
    box = {"kind": "rect", "label": "car", "x": 1, "y": 1, "width": 10, "height": 10, "task_id": task}
    with transaction() as conn:
        who = {}
        for person in PEOPLE:
            said = {"first_name": person.title(), "last_name": "L", "username": f"{person}-{suffix}"}
            said |= {"email": f"{person}-{suffix}@x.local", "password_hash": "-", "company": ""}
            who[person] = conn.execute(insert(users).values(**said).returning(users.c.id)).scalar_one()
        ada, ben, cyd, dot = who.values()

        def draw(where: int, by: int | None, when: datetime, **more: object) -> None:
            conn.execute(insert(annotation).values(image_id=where, user_id=by, created_at=when, **box | more))

        draw(one, ada, _at(28, 10))
        draw(one, ada, _at(1, 10), updated_at=_at(28, 11))  # drawn before the period, changed in it
        draw(two, ada, _at(29, 22, 30))  # half past midnight on the 30th in Paris
        draw(three, None, _at(29, 9))  # imported: of the day, of nobody
        draw(three, ada, _at(27, 22, 30))  # before midnight in Paris: outside
        draw(three, ada, _at(30, 22, 30))  # and after the last midnight
        draw(one, ada, _at(28, 10), confidence=0.5)

        def pass_of(by: int, where: int, x: float, when: datetime | None) -> None:
            status = "submitted" if when else "draft"
            row = {"image_id": where, "owner_id": by, "status": status, "submitted_at": when}
            made = insert(annotation_set).values(**row, updated_at=_at(29, 1)).returning(annotation_set.c.id)
            conn.execute(
                insert(set_annotation).values(set_id=conn.execute(made).scalar_one(), **box | {"x": x})
            )

        pass_of(ben, one, 1, _at(29, 12))
        pass_of(cyd, one, 1, _at(30, 12))
        pass_of(dot, one, 40, _at(1, 12))  # submitted before: compared with, not counted
        pass_of(ben, two, 1, None)

        spent = [
            (ada, one, 30.25, _at(28, 10)),
            (ada, one, 10, _at(28, 23, 30)),
            (ben, three, 5, _at(29, 0, 59)),
        ]
        spent += [(ada, one, 99, _at(27, 10)), (cyd, one, 0.12, _at(30, 21, 59))]
        for person, where, seconds, when in spent:
            row = {"user_id": person, "image_id": where, "seconds": seconds, "started_at": when}
            conn.execute(insert(annotation_time).values(project_id=repo.project_id, **row))

        for where, when in ((one, _at(30, 8)), (three, _at(20, 8))):
            conn.execute(update(image).where(image.c.id == where).values(reviewed_by=ben, reviewed_at=when))
        conn.execute(update(image).where(image.c.id == one).values(agreement=0.8))
        conn.execute(update(image).where(image.c.id == three).values(agreement=0.1))
        for kind, when in (("issue", _at(30, 8)), ("comment", _at(30, 8)), ("issue", _at(1, 8))):
            said = {"image_id": two, "author_id": ben, "body": "?", "kind": kind, "created_at": when}
            conn.execute(insert(image_comment).values(**said))

        decided = [(ada, True, 28), (ada, True, 29), (ada, False, 29), (None, True, 29), (dot, False, 30)]
        for person, accepted, day in decided:
            row = {"project_id": repo.project_id, "label": "car", "ts": _at(day, 12)}
            conn.execute(insert(prediction_decision).values(**row, user_id=person, accepted=accepted))
    return repo, who


def _of(found: ProjectAnalytics, person: int) -> dict[str, object]:
    [row] = [row for row in found.people if row.user_id == person]
    return row.model_dump(exclude={"user_id", "username", "name", "initials"})


NOTHING = {
    "images": 0,
    "objects": 0,
    "time_seconds": 0.0,
    "time_per_image": None,
    "reviews_accepted": 0,
    "reviews_rejected": 0,
    "review_accept_rate": None,
    "predictions_accepted": 0,
    "predictions_rejected": 0,
    "accept_rate": None,
    "agreement": None,
    "accuracy": None,
}


def test_what_each_person_did(seeded: tuple[ProjectRepository, dict[str, int]]) -> None:
    repo, who = seeded
    found = project_analytics(repo, **PERIOD)
    assert [row.username.split("-")[0] for row in found.people] == ["ada", "ben", "cyd", "dot"]
    assert [(row.name, row.initials) for row in found.people][:2] == [("Ada L", "A.L"), ("Ben L", "B.L")]
    assert _of(found, who["ada"]) == NOTHING | {
        "images": 2,
        "objects": 3,
        "time_seconds": 40.25,
        "time_per_image": 20.12,
        "predictions_accepted": 2,
        "predictions_rejected": 1,
        "accept_rate": 0.6667,
        "agreement": 0.8,
    }
    # His pass is as Cyd's and unlike Dot's: the mean of 1 and 0.
    assert _of(found, who["ben"]) == NOTHING | {
        "images": 1,
        "objects": 1,
        "time_seconds": 5.0,
        "time_per_image": 5.0,
        "reviews_accepted": 1,
        "reviews_rejected": 1,
        "review_accept_rate": 0.5,
        "agreement": 0.8,
        "accuracy": 0.5,
    }
    assert _of(found, who["cyd"]) == NOTHING | {
        "images": 1,
        "objects": 1,
        "time_seconds": 0.12,
        "time_per_image": 0.12,
        "agreement": 0.8,
        "accuracy": 0.5,
    }
    assert _of(found, who["dot"]) == NOTHING | {"predictions_rejected": 1, "accept_rate": 0.0}


def test_each_day_and_the_totals(seeded: tuple[ProjectRepository, dict[str, int]]) -> None:
    repo, _who = seeded
    found = project_analytics(repo, **PERIOD)
    columns = (
        "images",
        "objects",
        "time_seconds",
        "reviewed",
        "predictions_accepted",
        "predictions_rejected",
    )
    days = {day.day: tuple(day.model_dump()[column] for column in columns) for day in found.by_day}
    assert days == {
        "2026-03-28": (1, 2, 30.25, 0, 1, 0),
        "2026-03-29": (1, 1, 15.0, 0, 2, 1),
        "2026-03-30": (1, 1, 0.12, 1, 0, 1),
    }
    assert found.totals.model_dump() == {
        "images": 4,
        "annotated_images": 2,
        "reviewed_images": 1,
        "objects": 6,
        "time_seconds": 45.37,
        "time_per_image": 22.68,
        "predictions_accepted": 3,
        "predictions_rejected": 2,
        "accept_rate": 0.6,
        "agreement": 0.8,
    }
    assert (found.project, found.from_date, found.to_date, found.tz) == (
        repo.folder,
        "2026-03-28",
        "2026-03-30",
        "Europe/Paris",
    )


def test_the_agreement_is_a_mean(seeded: tuple[ProjectRepository, dict[str, int]]) -> None:
    """Of the images that each person annotated: three have 0.8 on one of them, and Ada 0.5 on another."""
    repo, who = seeded
    two = repo.images.all()[1].image_id
    repo.images.set_agreement(two, 0.5, None)
    found = project_analytics(repo, **PERIOD)
    assert _of(found, who["ada"])["agreement"] == 0.65
    assert found.totals.agreement == 0.725


def test_a_period_in_which_nothing_happened(seeded: tuple[ProjectRepository, dict[str, int]]) -> None:
    repo, _who = seeded
    found = project_analytics(repo, from_date=date(2025, 1, 1), to_date=date(2025, 1, 2))
    assert found.people == [] and [day.objects for day in found.by_day] == [0, 0]
    assert found.totals.images == 4 and found.totals.annotated_images == 0
    assert found.totals.time_per_image is found.totals.accept_rate is found.totals.agreement is None


def test_the_table_for_a_spreadsheet(seeded: tuple[ProjectRepository, dict[str, int]]) -> None:
    repo, who = seeded
    with transaction() as conn:
        conn.execute(update(users).where(users.c.id == who["ada"]).values(first_name="=1+1"))
    found = project_analytics(repo, **PERIOD)
    ada, ben, *_ = (row.username for row in found.people)
    header, total, first, second, *_, last = analytics_csv(found).splitlines()
    assert header == (
        "section,name,username,day,images,objects,time_seconds,time_per_image,reviews_accepted,reviews_rejected,"
        "review_accept_rate,predictions_accepted,predictions_rejected,accept_rate,agreement,accuracy"
    )
    assert total == f"total,{repo.folder},,,4,6,45.37,22.68,0,0,,3,2,0.6,0.8,"
    assert first == f"person,'=1+1 L,{ada},,2,3,40.25,20.12,0,0,,2,1,0.6667,0.8,"
    assert second == f"person,Ben L,{ben},,1,1,5.0,5.0,1,1,0.5,0,0,,0.8,0.5"
    assert last == "day,,,2026-03-30,1,1,0.12,,0,0,,0,1,,,"
