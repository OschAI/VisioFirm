"""A job that waited looks again, as it starts, whether who asked for it may still do it."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import delete

from tests.test_jobs import _settle
from visiofirm.accounts import tokens
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.core.actor import Actor, acting_as
from visiofirm.db.engine import transaction
from visiofirm.db.organisations import Role, get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import access_token
from visiofirm.db.users import get_account_store
from visiofirm.domain import SetupType
from visiofirm.plugins import Refused, registry
from visiofirm.services.jobs import Job, JobHandle, JobState
from visiofirm.services.local_jobs import InProcessJobs


@dataclass
class Waiting:
    """One worker, kept busy, so that what is submitted waits."""

    jobs: InProcessJobs
    folder: str
    org_id: int
    editor: int
    go: threading.Event

    def submit(self, ran: list[str], **more: object) -> Job:
        def work(handle: JobHandle) -> None:
            ran.append("ran")

        with acting_as(Actor(user_id=self.editor)):
            return self.jobs.submit("bulk", f"right:{uuid.uuid4().hex}", work, project=self.folder, **more)

    def outcome(self, job: Job) -> Job:
        self.go.set()
        return _settle(self.jobs, job.id)


@pytest.fixture
def waiting() -> Iterator[Waiting]:
    init_db()
    ids = []
    for role in ("owner", "editor"):
        name = f"right-{role}-{uuid.uuid4().hex[:6]}"
        create_user(role, "Right", name, f"{name}@right.test", "pw-long-enough", "acme")
        ids.append(get_user_by_username(name).id)
    store = get_organisation_store()
    org = store.create_organisation(f"Right {uuid.uuid4().hex[:6]}", owner_id=ids[0])
    store.add_member(org.org_id, ids[1], Role.EDITOR)
    root = project_root(f"Right-{uuid.uuid4().hex[:8]}")
    ProjectRepository.create(root, name=root.name, setup_type=SetupType.BOUNDING_BOX, org_id=org.org_id)
    jobs, go = InProcessJobs(max_workers=1), threading.Event()
    jobs.submit("test", "right:busy", lambda handle: go.wait(20) and {})
    yield Waiting(jobs, root.name, org.org_id, ids[1], go)
    go.set()
    jobs.shutdown()


def test_who_still_may_is_served(waiting) -> None:
    ran: list[str] = []
    assert waiting.outcome(waiting.submit(ran)).state is JobState.COMPLETED and ran


LOST: dict[str, tuple[Callable[[Waiting], object], str]] = {
    "no longer a member": (
        lambda site: get_organisation_store().remove_member(site.org_id, site.editor),
        "Project not found",
    ),
    "a viewer now": (
        lambda site: get_organisation_store().add_member(site.org_id, site.editor, Role.VIEWER),
        "role",
    ),
    "a disabled account": (
        lambda site: get_account_store().set_disabled(site.editor, True),
        "disabled",
    ),
}


@pytest.mark.parametrize("how", LOST)
def test_who_lost_the_right_is_refused_with_the_reason(waiting, how) -> None:
    take, reason = LOST[how]
    ran: list[str] = []
    job = waiting.submit(ran)
    take(waiting)
    ended = waiting.outcome(job)
    assert not ran and ended.state is JobState.FAILED
    assert ended.error_code == "forbidden" and ended.incident is None
    assert reason in ended.detail


def test_a_plugins_rule_on_the_action_is_asked_again(waiting, monkeypatch) -> None:
    def no_reviews(folder: str, user_id: int, write: bool, action: str | None) -> Refused | None:
        return Refused("Reviewers only") if action == "review" else None

    ran: list[str] = []
    plain, review = waiting.submit(ran), waiting.submit(ran, right="review")
    monkeypatch.setattr(registry, "project_authorizers", [no_reviews])
    waiting.go.set()
    assert waiting.outcome(plain).state is JobState.COMPLETED
    ended = waiting.outcome(review)
    assert "Reviewers only" in ended.detail and len(ran) == 1


@pytest.mark.parametrize("name", ["media", "export", "settings"])
def test_a_deletion_or_an_export_that_waited_is_asked_by_its_name(waiting, monkeypatch, name) -> None:
    ran: list[str] = []
    job = waiting.submit(ran, right=name)
    refuse = [lambda folder, user_id, write, action: Refused("Not for you") if action == name else None]
    monkeypatch.setattr(registry, "project_authorizers", refuse)
    ended = waiting.outcome(job)
    assert not ran and ended.state is JobState.FAILED and "Not for you" in ended.detail


def test_upkeep_of_the_project_is_nobodys_right(waiting) -> None:
    ran: list[str] = []
    job = waiting.submit(ran, right=None)
    get_organisation_store().remove_member(waiting.org_id, waiting.editor)
    assert waiting.outcome(job).state is JobState.COMPLETED and ran


def _sent_with_a_token(waiting: Waiting, ran: list[str], **more: object) -> tuple[Job, int]:
    _, token = tokens.create(waiting.editor, "leaked")
    who = Actor(user_id=waiting.editor, channel="api", extra={"token_id": token.id})

    def work(handle: JobHandle) -> None:
        ran.append("ran")

    with acting_as(who):
        job = waiting.jobs.submit("bulk", f"right:{uuid.uuid4().hex}", work, project=waiting.folder, **more)
    return job, token.id


def test_a_job_sent_with_a_token_does_not_start_once_that_is_revoked(waiting) -> None:
    ran: list[str] = []
    job, token_id = _sent_with_a_token(waiting, ran)
    tokens.revoke(token_id)
    ended = waiting.outcome(job)
    assert not ran and (ended.state, ended.error_code) == (JobState.FAILED, "forbidden")
    assert "token" in ended.detail and "revoked" in ended.detail


def test_nor_when_the_token_is_gone(waiting) -> None:
    ran: list[str] = []
    job, token_id = _sent_with_a_token(waiting, ran)
    with transaction() as conn:
        conn.execute(delete(access_token).where(access_token.c.id == token_id))
    assert waiting.outcome(job).state is JobState.FAILED and not ran


@pytest.mark.parametrize("upkeep", [False, True])
def test_a_token_that_holds_or_the_projects_upkeep_starts(waiting, upkeep) -> None:
    ran: list[str] = []
    job, token_id = _sent_with_a_token(waiting, ran, **({"right": None} if upkeep else {}))
    if upkeep:
        tokens.revoke(token_id)
    assert waiting.outcome(job).state is JobState.COMPLETED and ran


def test_a_queued_job_keeps_the_token_it_was_sent_with() -> None:
    from visiofirm.services.job_records import dump_job, load_job

    with acting_as(Actor(user_id=1, extra={"token_id": 7})):
        job = Job(id="1", kind="bulk", key="k")
    assert load_job(dump_job(job)).token_id == 7
    older = dump_job(Job(id="1", kind="bulk", key="k"))
    assert load_job(older).token_id is None
    del older["token_id"]
    assert load_job(older).token_id is None


def test_a_queued_job_is_put_there_with_its_right(monkeypatch) -> None:
    redis = pytest.importorskip("redis")
    from visiofirm.services.queue import QueueJobs

    monkeypatch.setattr(redis.Redis, "ping", lambda _self: True)
    monkeypatch.setattr(QueueJobs, "_take_in_unlisted", lambda self: None)
    jobs, put = QueueJobs("redis://nowhere.test:6379/0"), []
    jobs.shutdown()
    monkeypatch.setattr(jobs, "_put", lambda job, record, **how: put.append(job.right))
    for right in ("write", "review", "media", "export", "settings", None):
        jobs.submit("bulk", "k", payload={"project": "p"}, right=right)
    assert put == ["write", "review", "media", "export", "settings", None]


def test_a_queued_job_carries_the_right_it_needs() -> None:
    from visiofirm.services.job_records import dump_job, load_job

    for right in ("write", "review", "media", "export", "settings", None):
        assert load_job(dump_job(Job(id="1", kind="bulk", key="k", right=right))).right == right
    older = dump_job(Job(id="1", kind="bulk", key="k"))
    del older["right"]
    assert load_job(older).right == "write"
