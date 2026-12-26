"""What the Incidents page lists and counts, against incidents counted by hand."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from conftest import ensure_organisation
from sqlalchemy import insert

from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.db import incident_lists
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import incident, incident_event
from visiofirm.domain import SetupType
from visiofirm.errors import NotFound
from visiofirm.observability.incidents import reading

NOW = datetime.now(UTC)
OLD = "first000aaaa"  # resolved, of the release before
TWICE = "second00bbbb"  # by two people
PAGE = "third000cccc"  # in a browser


def _ago(**time: float) -> datetime:
    return NOW - timedelta(**time)


@pytest.fixture(scope="module")
def people() -> list[int]:
    init_db()
    names = ("figures1", "figures2")
    for name in names:
        create_user("Fig", "Ure", name, f"{name}@figures.test", "pw-long-enough", "acme")
    return [get_user_by_username(name).id for name in names]


@pytest.fixture
def filed(tmp_path, people) -> str:
    """Three incidents and nothing else; the project one of them is about."""
    repo = ProjectRepository.create(
        tmp_path / tmp_path.name,
        name="Crashed",
        setup_type=SetupType.BOUNDING_BOX,
        org_id=ensure_organisation(),
    )
    groups = [
        (OLD, "server", "resolved", "KeyError", "GET /a", "1.0.0", _ago(days=9), _ago(days=8), 1),
        (TWICE, "job", "open", "ValueError", "job scene", "2.0.0", _ago(hours=30), _ago(hours=1), 3),
        (PAGE, "browser", "open", "TypeError", "page /", "2.0.0", _ago(hours=2), _ago(hours=2), 1),
    ]
    names = ("id", "source", "status", "title", "culprit", "release", "first_seen", "last_seen", "count")
    times = [
        (OLD, _ago(days=8), people[0], None, "asked-old"),
        (TWICE, _ago(hours=30), people[0], None, None),
        (TWICE, _ago(hours=3), people[0], repo.project_id, "asked-one"),
        (TWICE, _ago(hours=1), people[1], repo.project_id, "asked-two"),
        (PAGE, _ago(hours=2), people[1], None, None),
    ]
    with transaction() as conn:
        conn.execute(incident_event.delete())
        conn.execute(incident.delete())
        for group in groups:
            row = dict(zip(names, group, strict=True))
            conn.execute(insert(incident).values(**row, message=f"about {row['title']}"))
        for of, ts, user_id, project_id, request_id in times:
            conn.execute(
                insert(incident_event).values(
                    incident_id=of,
                    ts=ts,
                    user_id=user_id,
                    project_id=project_id,
                    request_id=request_id,
                    release="2.0.0",
                    context=json.dumps({"kind": "scene"}),
                    trace_id="ab" * 16 if request_id == "asked-two" else None,
                )
            )
    return repo.root.name


def _ids(**asked: object) -> list[str]:
    return [found.id for found in reading.list_incidents(**asked)]


def test_the_list_is_narrowed_by_each_filter(filed):
    assert _ids() == [TWICE, PAGE, OLD]
    assert _ids(status="open") == [TWICE, PAGE] and _ids(source="browser") == [PAGE]
    assert _ids(since=_ago(days=2)) == [TWICE, PAGE] and _ids(release="1.0.0") == [OLD]
    assert _ids(since=_ago(days=2).replace(tzinfo=None)) == [TWICE, PAGE]
    assert _ids(project_name=filed) == [TWICE] and _ids(project_name="Other") == []
    assert _ids(limit=1) == [TWICE]
    for text, found in {"KEYERR": OLD, "about type": PAGE, "job scene": TWICE, "asked-one": TWICE}.items():
        assert _ids(search=f" {text} ") == [found], text
    assert _ids(search="%") == _ids(search="_____") == []
    assert _ids(search=" ") == [TWICE, PAGE, OLD]


def test_an_incident_has_its_people_and_its_days(filed):
    twice, page, old = reading.list_incidents()
    assert (twice.count, twice.people, page.people, old.people) == (3, 2, 1, 1)
    assert sum(twice.daily) == 3 and sum(page.daily) == 1 and old.count == 1
    assert twice.last_seen == _ago(hours=1)


def test_the_events_of_an_incident_come_newest_first(filed, monkeypatch):
    settings = reading.get_settings().model_copy(update={"trace_url": "https://traces.test/{trace_id}"})
    monkeypatch.setattr(reading, "get_settings", lambda: settings)
    latest = reading.get_incident(TWICE).latest
    assert (latest.request_id, latest.username, latest.project) == ("asked-two", "figures2", filed)
    assert latest.trace_url == f"https://traces.test/{'ab' * 16}" and latest.context == {"kind": "scene"}
    events = reading.incident_events(TWICE)
    assert [event.request_id for event in events] == ["asked-two", "asked-one", None]
    assert events[2].trace_url is None and len(reading.incident_events(TWICE, 2)) == 2
    for read in (reading.get_incident, reading.incident_events):
        with pytest.raises(NotFound):
            read("nowhere00000")


def test_the_summary_counts_the_last_day_and_the_one_before(filed):
    summary = reading.summary()
    kpis = summary.kpis
    assert summary.by_status == {"open": 2, "resolved": 1, "ignored": 0}
    assert (kpis.open, kpis.new_today, kpis.events_24h, kpis.events_prev_24h) == (2, 1, 3, 1)
    assert (kpis.people_24h, kpis.browser_events_24h, kpis.browser_groups) == (2, 1, 1)
    assert (kpis.job_events_24h, kpis.job_groups) == (2, 1)
    assert summary.releases == ["2.0.0", "1.0.0"] and summary.projects == [filed]
    assert incident_lists.open_count() == 2
