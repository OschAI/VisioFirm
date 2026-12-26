"""Columns that a change of many images left: found again while a server runs, by one server, and not without pause."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Any

import pytest
from conftest import ensure_organisation
from sqlalchemy import update

from visiofirm.config import get_settings
from visiofirm.db.columns import stale
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import _now, platform_setting
from visiofirm.domain import SetupType
from visiofirm.errors import Conflict
from visiofirm.observability.incidents.reading import list_incidents
from visiofirm.services import columns
from visiofirm.services.jobs import Job, JobHandle, JobWork, Right
from visiofirm.services.local_jobs import InProcessJobs
from visiofirm.services.webhooks import dispatching, running


class Away(Exception):
    """What a queue's server that cannot be reached raises."""


class Kept(InProcessJobs):
    """Jobs that are taken and not run, those of some projects refused."""

    unavailable = (Away,)

    def __init__(self, refused: Mapping[str, Exception] | None = None) -> None:
        super().__init__()
        self.taken: list[str | None] = []
        self._refused = refused or {}

    def submit(
        self,
        kind: str,
        key: str,
        work: JobWork | None = None,
        *,
        payload: Mapping[str, Any] | None = None,
        project: str | None = None,
        right: Right | None = "write",
    ) -> Job:
        self.taken.append(project)
        if project in self._refused:
            raise self._refused[project]
        return Job(id="1", kind=kind, key=key, project=project)


@pytest.fixture
def left() -> Iterator[Callable[[], ProjectRepository]]:
    """Makes projects whose columns were left, by a server that has gone since."""
    made: list[ProjectRepository] = []

    def make() -> ProjectRepository:
        folder = get_settings().projects_dir / f"Left{uuid.uuid4().hex[:8]}"
        repo = ProjectRepository.create(
            folder, name=folder.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
        )
        made.append(repo)
        repo.images.add([(str(repo.images_dir / "i.png"), 64, 48)])
        with stale.refreshed_by(lambda scope: None):
            stale.leave(repo.project_scope)
        _later(repo)
        return repo

    yield make
    for repo in made:
        if (token := stale.token(repo.project_scope)) is not None:
            stale.settle(repo.project_scope, token)


def _later(repo: ProjectRepository) -> None:
    """The time after which others may try has passed."""
    with transaction() as conn:
        conn.execute(
            update(platform_setting)
            .where(platform_setting.c.scope == "project", platform_setting.c.scope_id == repo.project_id)
            .values(updated_at=_now() - stale.PAUSE)
        )


def test_a_running_server_finds_what_was_left(left: Callable[[], ProjectRepository], monkeypatch) -> None:
    """With the thread that looks for webhook deliveries, which every server has."""
    repo, jobs = left(), InProcessJobs()
    running.stop()
    monkeypatch.setattr(dispatching, "LOOK_AGAIN_SECONDS", 0.05)
    monkeypatch.setattr(columns, "LOOK_AGAIN_SECONDS", 0.05)
    running.start(meanwhile=columns.looking_again(jobs))
    try:
        for _ in range(200):
            if stale.token(repo.project_scope) is None:
                break
            time.sleep(0.05)
        assert stale.token(repo.project_scope) is None
    finally:
        running.stop()
        jobs.shutdown()


def test_what_goes_wrong_meanwhile_does_not_stop_the_deliveries(monkeypatch) -> None:
    running.stop()
    monkeypatch.setattr(dispatching, "LOOK_AGAIN_SECONDS", 0.05)
    tried: list[int] = []
    said = f"on purpose {uuid.uuid4().hex[:8]}"

    def fail() -> None:
        tried.append(1)
        raise RuntimeError(said)

    running.start(meanwhile=fail)
    try:
        for _ in range(200):
            if len(tried) > 1:
                break
            time.sleep(0.05)
        assert len(tried) > 1
    finally:
        running.stop()
    [found] = list_incidents(search=said)
    assert (found.source, found.culprit) == ("server", "webhook deliveries")


def test_a_job_that_fails_is_tried_again_after_a_pause(left: Callable[[], ProjectRepository]) -> None:
    repo, jobs = left(), Kept()
    columns.refresh_left(jobs)
    columns.refresh_left(jobs)
    assert jobs.taken == [repo.folder]
    _later(repo)
    columns.refresh_left(jobs)
    assert jobs.taken == [repo.folder] * 2


def test_of_two_servers_one_refreshes(left: Callable[[], ProjectRepository], monkeypatch) -> None:
    """All of them have seen what is due before the first sets about it."""
    repo, servers = left(), [Kept() for _ in range(6)]
    look, seen = stale.due, Barrier(6)

    def due() -> list[tuple[int, str]]:
        found = look()
        seen.wait(timeout=10)
        return found

    monkeypatch.setattr(stale, "due", due)
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(columns.refresh_left, servers))
    assert [folder for server in servers for folder in server.taken] == [repo.folder]


def test_of_two_jobs_that_waited_the_second_has_nothing_to_do(left: Callable[[], ProjectRepository]) -> None:
    repo = left()
    handle = JobHandle(Job(id="1", kind="recompute_columns", key="columns"))
    columns.recompute_in_job(repo, [], handle)
    assert handle.job.total == 1
    handle = JobHandle(Job(id="2", kind="recompute_columns", key="columns"))
    columns.recompute_in_job(repo, [], handle)
    assert handle.job.total is None


def test_the_job_of_a_change_just_made_is_left_to_it(left: Callable[[], ProjectRepository]) -> None:
    repo, jobs = left(), Kept()
    with stale.refreshed_by(lambda scope: None):
        stale.leave(repo.project_scope)
    columns.refresh_left(jobs)
    assert jobs.taken == []


def test_a_long_refresh_keeps_others_away(left: Callable[[], ProjectRepository]) -> None:
    repo, jobs = left(), Kept()

    def halfway(done: int, total: int) -> None:
        if done < total:
            columns.refresh_left(jobs)

    stale.refresh_left(repo.project_scope, halfway)
    assert jobs.taken == []
    assert stale.token(repo.project_scope) is None


def test_one_project_that_fails_does_not_keep_the_others_waiting(
    left: Callable[[], ProjectRepository], monkeypatch, caplog
) -> None:
    refused, fine = left(), left()
    due = stale.due()
    monkeypatch.setattr(stale, "due", lambda: [(0, "DeletedSince"), *due])
    monkeypatch.setattr(stale, "claim", lambda project_id: True)
    jobs = Kept({refused.folder: Conflict("A job is already running")})
    with caplog.at_level(logging.WARNING):
        columns.refresh_left(jobs)
    assert jobs.taken == [refused.folder, fine.folder]
    assert [r.args for r in caplog.records if r.name == columns.__name__] == [
        ("DeletedSince",),
        (refused.folder,),
    ]


def test_a_queue_that_does_not_answer_is_asked_once(left: Callable[[], ProjectRepository], caplog) -> None:
    """Each time it may take half a minute, in the thread that looks for webhook deliveries."""
    first, second = left(), left()
    jobs = Kept({first.folder: Away("no answer"), second.folder: Away("no answer")})
    with caplog.at_level(logging.WARNING):
        columns.refresh_left(jobs)
    assert jobs.taken == [first.folder]
    assert [r.args for r in caplog.records if r.name == columns.__name__] == [(first.folder,)]

    answering = Kept()
    columns.refresh_left(answering)
    assert answering.taken == [second.folder]  # nobody had set about it
