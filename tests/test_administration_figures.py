"""What the administrator reads, figure by figure, of an organisation whose numbers are known."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from conftest import ensure_organisation
from sqlalchemy import insert, update

from visiofirm import audit, events
from visiofirm.accounts import administrators, tokens
from visiofirm.config import get_settings
from visiofirm.db.engine import transaction
from visiofirm.db.organisations import Role, get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import (
    access_token,
    agent_session,
    annotation,
    annotation_time,
    image,
    membership,
    prediction_decision,
    project,
    user_session,
    user_totp,
    users,
)
from visiofirm.db.users import get_account_store
from visiofirm.domain import SetupType
from visiofirm.errors import Conflict
from visiofirm.schemas.administration import AdminOrg, AdminProject, OrgUsage, StorageItem, UserAction
from visiofirm.services import administration
from visiofirm.services.jobs import JobHandle
from visiofirm.services.local_jobs import InProcessJobs

NOW = datetime.now(UTC)
YESTERDAY = NOW - timedelta(days=1)
LONG_AGO = NOW - timedelta(days=60)


@dataclass(frozen=True)
class Known:
    """Two people, one shared organisation, a project with three images and one that is archived."""

    ann: int
    ben: int
    names: tuple[str, str]
    org: str
    org_id: int
    folder: str
    archived: str


def _account(name: str) -> int:
    return get_account_store().create_user(
        first_name="Ann", last_name=name, username=name, email=f"{name}@t.test", password_hash="x"
    )


@pytest.fixture
def jobs() -> Iterator[InProcessJobs]:
    backend = InProcessJobs()
    yield backend
    backend.shutdown()


@pytest.fixture
def before(jobs: InProcessJobs) -> administration.Overview:
    ensure_organisation()
    return administration.overview(jobs)


@pytest.fixture
def known(before: administration.Overview) -> Known:
    tag = uuid.uuid4().hex[:8]
    names = (f"ann{tag}", f"ben{tag}")
    ann, ben = map(_account, names)
    store = get_organisation_store()
    made = store.create_organisation(f"Figures {tag}", owner_id=ann)
    store.add_member(made.org_id, ben, Role.VIEWER)
    folders = (f"Figures{tag}", f"Archived{tag}")
    repos = [
        ProjectRepository.create(
            get_settings().projects_dir / folder,
            name=f"{folder} title",
            setup_type=SetupType.BOUNDING_BOX,
            org_id=made.org_id,
            created_by=ann,
        )
        for folder in folders
    ]
    repos[0].images.add([(str(repos[0].images.path(f"{n}.png")), 64, 48) for n in range(3)])
    (repos[0].root / "extra.bin").write_bytes(b"x" * 1000)
    ids, task = [found.image_id for found in repos[0].images.all()], repos[0].tasks.current().task_id
    ours, box = repos[0].project_id, {"kind": "rect", "label": "car", "task_id": task}
    with transaction() as conn:
        conn.execute(update(project).where(project.c.id == repos[1].project_id).values(archived_at=NOW))
        for image_id, when in zip(ids, (NOW, YESTERDAY, LONG_AGO), strict=True):
            conn.execute(
                update(image).where(image.c.id == image_id).values(reviewed_at=when, reviewed_by=ann)
            )
        for sure in (None, None, 0.5):
            conn.execute(insert(annotation).values(image_id=ids[0], confidence=sure, **box))
        for accepted, when in ((True, NOW), (True, NOW), (False, NOW), (True, YESTERDAY), (False, LONG_AGO)):
            conn.execute(
                insert(prediction_decision).values(project_id=ours, label="car", accepted=accepted, ts=when)
            )
        for seconds, when in ((12.5, NOW), (30, YESTERDAY), (99, LONG_AGO)):
            conn.execute(
                insert(annotation_time).values(
                    project_id=ours, image_id=ids[0], user_id=ann, seconds=seconds, started_at=when
                )
            )
        later = NOW + timedelta(days=9)
        for number, (person, seen, revoked) in enumerate(
            ((ann, NOW, None), (ann, YESTERDAY, None), (ben, LONG_AGO, None), (ben, YESTERDAY, NOW))
        ):
            conn.execute(
                insert(user_session).values(
                    sid=f"{tag}{number}",
                    user_id=person,
                    method="password",
                    last_seen_at=seen,
                    expires_at=later,
                    revoked_at=revoked,
                )
            )
        conn.execute(insert(user_totp).values(user_id=ann, secret="s", confirmed_at=NOW))
        conn.execute(insert(user_totp).values(user_id=ben, secret="s"))
        conn.execute(insert(agent_session).values(id=uuid.uuid4().hex, user_id=ann, status="running"))
        for name, client, used, revoked in (
            ("Claude", "mcp:a", NOW, None),
            ("Older", "mcp:b", YESTERDAY, None),
            ("Never used", "mcp:n", None, None),
            ("Gone", "mcp:c", NOW, NOW),
            ("No agent", None, NOW, None),
        ):
            conn.execute(
                insert(access_token).values(
                    user_id=ben,
                    kind="oauth",
                    name=f"{name} {tag}",
                    token_hash=uuid.uuid4().hex,
                    client_id=client,
                    last_used_at=used,
                    revoked_at=revoked,
                )
            )
        conn.execute(update(users).where(users.c.id == ben).values(disabled_at=NOW))
    return Known(ann, ben, names, made.slug, made.org_id, *folders)


def _bytes(folder: str) -> int:
    root = get_settings().projects_dir / folder
    return sum(path.lstat().st_size for path in root.rglob("*") if path.is_file())


def test_the_headline_counts(before, known: Known, jobs: InProcessJobs) -> None:
    now, was = administration.overview(jobs).kpis, before.kpis
    more = {name: value - getattr(was, name) for name, value in now.model_dump().items()}
    del more["free_bytes"]
    assert more == {
        "users": 2,
        "active_users": 2,  # a session that was ended was used all the same
        "disabled_users": 1,
        "organisations": 1,
        "projects": 2,
        "archived_projects": 1,
        "images": 3,
        "annotations": 2,
        "pending_predictions": 1,
        "storage_bytes": _bytes(known.folder) + _bytes(known.archived),
        "open_incidents": 0,
    }


def test_the_work_of_an_organisation(known: Known, monkeypatch: pytest.MonkeyPatch) -> None:
    # The day may have ended since the numbers were made.
    monkeypatch.setattr(administration, "today", lambda _zone: NOW.date())
    found = administration.usage(7, known.org)
    assert (found.days, found.tz, len(found.series)) == (7, "UTC", 7)
    assert [day.model_dump() for day in found.series[-2:]] == [
        {
            "day": str(YESTERDAY.date()),
            "people": 1,
            "accepted": 1,
            "rejected": 0,
            "seconds": 30.0,
            "accuracy": 1.0,
        },
        {
            "day": str(NOW.date()),
            "people": 1,
            "accepted": 2,
            "rejected": 1,
            "seconds": 12.5,
            "accuracy": 0.6667,
        },
    ]
    assert not any(day.people or day.accepted or day.rejected or day.seconds for day in found.series[:-2])
    row = OrgUsage(
        org=known.org,
        name=get_organisation_store().organisation_by_slug(known.org).name,
        people=2,
        accepted=3,
        rejected=1,
        seconds=42.5,
        accuracy=0.75,
    )
    assert found.by_org == [row]
    of_all = administration.usage(7).by_org
    assert row in of_all
    assert of_all == sorted(
        of_all, key=lambda one: (one.people + one.accepted + one.rejected, one.seconds), reverse=True
    )
    assert administration.usage(90, known.org).by_org[0].people == 3


def test_the_disk(known: Known, before, jobs: InProcessJobs) -> None:
    weight = get_settings().weights_dir / f"{known.folder}.pt"
    weight.parent.mkdir(parents=True, exist_ok=True)
    weight.write_bytes(b"w" * 4321)
    try:
        found, weights = administration.storage(), administration.live(jobs).weights
    finally:
        weight.unlink()
    ours = StorageItem(name=known.folder, org=known.org, bytes=_bytes(known.folder))
    assert ours in found.by_project and ours.bytes >= 1000
    sizes = [item.bytes for item in found.by_project]
    assert sizes == sorted(sizes, reverse=True)
    whole = ours.bytes + _bytes(known.archived)
    of_org = next(item for item in found.by_org if item.org == known.org)
    assert of_org.bytes == whole and of_org.name.startswith("Figures ")
    assert of_org in administration.overview(jobs).storage_by_org
    assert found.weights_bytes >= 4321 and found.projects_bytes >= whole
    assert found.total_bytes >= found.projects_bytes + found.weights_bytes
    assert (found.database_bytes is None) == bool(get_settings().database_url_override)
    assert StorageItem(name=weight.name, bytes=4321) in weights


def test_what_happens_now(before, known: Known, jobs: InProcessJobs) -> None:
    ended = threading.Event()

    def work(handle: JobHandle) -> None:
        handle.progress(12.344)
        ended.wait(30)

    job = jobs.submit("demo", "demo:1", work)
    job.owner_id = known.ann
    while job.progress == 0:
        ended.wait(0.01)
    try:
        found = administration.live(jobs)
    finally:
        ended.set()
    assert [one.model_dump() for one in found.jobs] == [
        {"id": job.id, "kind": "demo", "state": "running", "progress": 12.34, "owner": known.names[0]}
    ]
    assert found.sessions - before.live.sessions == 3
    assert found.agent_sessions - before.live.agent_sessions == 1
    mine = [agent for agent in found.agents if agent.owner == known.names[1]]
    assert [agent.name.split()[0] for agent in mine] == ["Claude", "Older", "Never"]
    assert mine[0].last_used_at == NOW


def test_the_kinds_of_project(before, known: Known, jobs: InProcessJobs) -> None:
    kind = SetupType.BOUNDING_BOX.value
    was, now = (
        {count.key: count.count for count in found.projects_by_type}
        for found in (before, administration.overview(jobs))
    )
    assert now[kind] - was.get(kind, 0) == 2
    counts = [count.count for count in administration.overview(jobs).projects_by_type]
    assert counts == sorted(counts, reverse=True)


def test_the_accounts(known: Known) -> None:
    found = {user.id: user for user in administration.list_users()}
    ann, ben = found[known.ann], found[known.ben]
    assert (ann.username, ann.name, ann.email) == (
        known.names[0],
        f"Ann {known.names[0]}",
        f"{known.names[0]}@t.test",
    )
    assert (ann.last_seen_at, ann.disabled, ann.two_factor, ann.projects) == (NOW, False, True, 2)
    assert (ben.last_seen_at, ben.disabled, ben.two_factor, ben.projects) == (YESTERDAY, True, False, 0)
    with transaction() as conn:
        rows = conn.execute(membership.select().where(membership.c.user_id == known.ann)).all()
    assert ann.organisations == len(rows)
    assert administration.list_users(f"  {known.names[1].upper()}@T ") == [ben]
    assert ann.admin == (known.ann in administrators.admins())


def test_the_organisations(known: Known) -> None:
    made = get_organisation_store().organisation_by_slug(known.org)
    [mine] = [org for org in administration.list_orgs() if org.slug == known.org]
    size = _bytes(known.folder) + _bytes(known.archived)
    assert mine == AdminOrg(
        slug=known.org,
        name=made.name,
        personal=False,
        owners=[known.names[0]],
        members=2,
        projects=2,
        bytes=size,
        created_at=mine.created_at,
    )
    [unwalked] = [org for org in administration.list_orgs(include_bytes=False) if org.slug == known.org]
    assert unwalked == mine.model_copy(update={"bytes": 0})


def test_the_projects(known: Known) -> None:
    found = {one.name: one for one in administration.list_projects()}
    first = found[known.folder]
    assert first == AdminProject(
        name=known.folder,
        title=f"{known.folder} title",
        org=known.org,
        setup_type="Bounding Box",
        images=3,
        bytes=_bytes(known.folder),
        created_by=known.names[0],
        created_at=first.created_at,
        archived=False,
    )
    assert (found[known.archived].archived, found[known.archived].images) == (True, 0)


def test_what_needs_attention(known: Known, jobs: InProcessJobs, monkeypatch) -> None:
    had = administrators.admins()
    policy = administrators.signup_policy()
    raw, token = tokens.create(had[0], "for ever", scopes=list(tokens.ALL_SCOPES), expires_in_days=None)
    try:
        administrators.set_signup_policy("open", False)
        notes = administration.overview(jobs).attention
        assert any("Anyone who can reach this server may sign up" in note for note in notes)
        assert any("administrator token(s) never expire" in note for note in notes)
        assert any("There is one administrator" in note for note in notes) == (len(had) == 1)
        administrators.set_signup_policy("open", True)
        notes = administration.overview(jobs).attention
        assert any("have not set up the two-step sign-in this install requires" in note for note in notes)
    finally:
        administrators.set_signup_policy(policy.mode, policy.require_two_factor)
        tokens.revoke(token.id, had[0])


def test_the_audit_trail(known: Known) -> None:
    target = f"trail_{known.org}"
    for days, channel in ((0, "web"), (1, "cli"), (40, "web")):
        audit.record(
            events.Event(
                action="org.renamed",
                org_id=known.org_id,
                user_id=known.ann,
                target=target,
                details={"days": days},
                channel=channel,
                ts=NOW - timedelta(days=days),
            )
        )

    def found(**asked: object) -> list[object]:
        return [entry.details["days"] for entry in administration.audit_entries(**asked)]

    assert found(search=target) == [40, 1, 0]
    assert found(search=f" {target.upper()} ", limit=2) == [40, 1]
    assert found(search=target, days=30) == [1, 0]
    assert found(search=target, channel="web") == [40, 0]
    [newest, *_rest] = administration.audit_entries(search=known.names[0])
    assert (newest.username, newest.actor, newest.channel, newest.action) == (
        known.names[0],
        "human",
        "web",
        "org.renamed",
    )
    assert newest.ts == NOW - timedelta(days=40)


def test_a_search_of_the_audit_trail_takes_every_character_as_it_is(known: Known) -> None:
    for target in (f"50%_{known.org}", f"50xx{known.org}"):
        audit.record(events.Event(action="org.renamed", org_id=known.org_id, target=target))
    found = administration.audit_entries(search=f"50%_{known.org}")
    assert [entry.target for entry in found] == [f"50%_{known.org}"]


def test_an_administrator_who_can_sign_in_is_kept(known: Known) -> None:
    """Ben is disabled: with Ann gone, nobody could open the console."""
    had = administrators.admins()
    try:
        administrators.set_admins([known.ann, known.ben])
        for action in ("remove_admin", "disable"):
            with pytest.raises(Conflict, match="administrator who can sign in"):
                administration.act_on_user(known.ann, UserAction(action=action), by=known.ben)
        assert administrators.admins() == sorted([known.ann, known.ben])
        assert not administration.act_on_user(
            known.ben, UserAction(action="remove_admin"), by=known.ann
        ).admin
    finally:
        administrators.set_admins(had)
