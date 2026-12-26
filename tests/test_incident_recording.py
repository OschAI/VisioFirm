"""An error of ours is an incident whatever it says, whoever it happened to, and wherever it was met."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import ensure_organisation
from in_between import between
from sqlalchemy import delete, select

from visiofirm import events
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import incident_event, project, users
from visiofirm.domain import SetupType
from visiofirm.observability.incidents.places import Where
from visiofirm.observability.incidents.reading import get_incident, list_incidents
from visiofirm.observability.incidents.recording import record_exception


@pytest.fixture(autouse=True)
def tables() -> None:
    init_db()


def _failed(text: str) -> BaseException:
    try:
        raise RuntimeError(text)
    except RuntimeError as exc:
        return exc


def _culprit() -> str:
    return f"job {uuid.uuid4().hex[:8]}"


@pytest.mark.parametrize("text", ["no\0where", "half a pair \ud83d", "\udcff.png"])
def test_text_that_no_database_keeps(text: str) -> None:
    found = record_exception(
        "job", _failed(text), culprit=_culprit(), where=Where(route=text, user_agent=text)
    )
    stored = get_incident(found)
    assert stored.count == 1 and stored.latest is not None
    assert "\0" not in stored.message and "RuntimeError" in stored.latest.traceback


def test_someone_and_a_project_that_are_gone(tmp_path: Path) -> None:
    name = f"gone{uuid.uuid4().hex[:6]}"
    create_user("Go", "Ne", name, f"{name}@test.local", "pw-long-enough", "acme")
    who = get_user_by_username(name).id
    repo = ProjectRepository.create(
        tmp_path / name, name=name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    where = Where(user_id=who, project_id=repo.project_id, route="/here")
    with transaction() as conn:
        conn.execute(delete(project).where(project.c.id == repo.project_id))
        conn.execute(delete(users).where(users.c.id == who))
    latest = get_incident(record_exception("server", _failed("late"), culprit=_culprit(), where=where)).latest
    assert latest is not None
    assert (latest.route, latest.username, latest.project) == ("/here", None, None)


@pytest.fixture
def broken_sink() -> Iterator[str]:
    """Something that listens to an event of its own, and fails."""
    action = f"unit.{uuid.uuid4().hex[:8]}"

    def fail(_event: events.Event) -> None:
        raise RuntimeError("the sink is broken")

    events.subscribe(action, fail)
    yield action
    events.unsubscribe(fail)


def test_a_listener_that_fails_is_an_incident(broken_sink: str, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR, logger="visiofirm.events"):
        events.emit(broken_sink)  # and does not raise
    [found] = list_incidents(search=broken_sink)
    assert (found.source, found.culprit, found.message) == (
        "server",
        f"event {broken_sink}",
        "the sink is broken",
    )


def _someone() -> tuple[int, str]:
    name = f"met{uuid.uuid4().hex[:6]}"
    create_user("Me", "Et", name, f"{name}@test.local", "pw-long-enough", "acme")
    return get_user_by_username(name).id, name


def _somewhere(tmp_path: Path) -> ProjectRepository:
    name = f"met{uuid.uuid4().hex[:6]}"
    return ProjectRepository.create(
        tmp_path / name, name=name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )


@pytest.mark.parametrize("gone", ["project", "person"])
def test_only_what_is_gone_is_left_out(tmp_path: Path, gone: str) -> None:
    (who, _), repo = _someone(), _somewhere(tmp_path)
    table, key = (project, repo.project_id) if gone == "project" else (users, who)
    with transaction() as conn:
        conn.execute(delete(table).where(table.c.id == key))
    where = Where(user_id=who, project_id=repo.project_id)
    found = record_exception("job", _failed("later"), culprit=_culprit(), where=where)
    with transaction() as conn:
        event = conn.execute(
            select(incident_event.c.user_id, incident_event.c.project_id).where(
                incident_event.c.incident_id == found
            )
        ).one()
    assert tuple(event) == ((who, None) if gone == "project" else (None, repo.project_id))


def test_half_a_character_in_what_places_an_event() -> None:
    where = Where(context={"file": "\ud83d.png", "more": ["\udcff"]})
    found = get_incident(record_exception("job", _failed("odd"), culprit=_culprit(), where=where))
    assert found.latest is not None
    assert (found.latest.context["file"], found.latest.context["more"]) == ("?.png", ["?"])
    assert "\ud83d" not in found.model_dump_json()


def test_two_that_meet_a_new_incident_at_once_are_both_counted_with_who_and_where(tmp_path: Path) -> None:
    (first, _), (second, _), culprit = _someone(), _someone(), _culprit()
    failed, project_id = _failed("both"), _somewhere(tmp_path).project_id

    def meets(who: int) -> str:
        where = Where(user_id=who, project_id=project_id)
        return record_exception("job", failed, culprit=culprit, where=where)

    one, other = between(lambda: meets(first), "FROM incident WHERE", lambda: meets(second))
    assert one == other and get_incident(one).count == 2
    with transaction() as conn:
        met = conn.execute(
            select(incident_event.c.user_id, incident_event.c.project_id).where(
                incident_event.c.incident_id == one
            )
        )
        assert set(map(tuple, met)) == {(first, project_id), (second, project_id)}
