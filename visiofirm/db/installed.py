"""What an install holds and who uses it: the counts and the lists an administrator reads."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, func, select

from visiofirm.db.engine import among, connection
from visiofirm.db.scope import AnyTable
from visiofirm.db.tables import (
    access_token,
    agent_session,
    annotation,
    image,
    membership,
    organisation,
    project,
    user_session,
    user_totp,
    users,
)
from visiofirm.schemas.administration import AdminOrg, AdminProject, Count


# ------------------------------------------------------------------ counts
@dataclass(frozen=True, slots=True)
class Holdings:
    users: int
    active_users: int
    disabled_users: int
    organisations: int
    projects: int
    archived_projects: int
    images: int
    annotations: int
    pending_predictions: int


def _number(table: AnyTable, *where: ColumnElement[bool]) -> int:
    with connection() as conn:
        return conn.execute(select(func.count()).select_from(table).where(*where)).scalar_one()


def _people_active(since: datetime) -> int:
    people = select(func.count(func.distinct(user_session.c.user_id)))
    with connection() as conn:
        return conn.execute(people.where(user_session.c.last_seen_at >= since)).scalar_one()


def holdings(*, active_since: datetime) -> Holdings:
    """Organisations are the shared ones; ``active_users`` had a session in use since that moment."""
    return Holdings(
        users=_number(users),
        active_users=_people_active(active_since),
        disabled_users=_number(users, users.c.disabled_at.is_not(None)),
        organisations=_number(organisation, organisation.c.personal.is_(False)),
        projects=_number(project),
        archived_projects=_number(project, project.c.archived_at.is_not(None)),
        images=_number(image),
        annotations=_number(annotation, annotation.c.confidence.is_(None)),
        pending_predictions=_number(annotation, annotation.c.confidence.is_not(None)),
    )


def projects_by_type() -> list[Count]:
    """The most frequent first."""
    number = func.count()
    query = select(project.c.setup_type, number).group_by(project.c.setup_type).order_by(number.desc())
    with connection() as conn:
        return [Count(key=key, count=count) for key, count in conn.execute(query)]


def sessions_signed_in() -> int:
    return _number(
        user_session, user_session.c.revoked_at.is_(None), user_session.c.expires_at > datetime.now(UTC)
    )


def agents_working() -> int:
    return _number(agent_session, agent_session.c.status == "running")


def accounts_without_two_factor() -> int:
    """Of those that may sign in."""
    protected = select(user_totp.c.user_id).where(user_totp.c.confirmed_at.is_not(None))
    return _number(users, users.c.disabled_at.is_(None), users.c.id.not_in(protected))


def endless_admin_tokens(admins: Collection[int]) -> int:
    """The live tokens of ``admins`` that hold the admin scope and never expire."""
    return _number(
        access_token,
        access_token.c.revoked_at.is_(None),
        access_token.c.expires_at.is_(None),
        access_token.c.scopes.like('%"admin"%'),
        among(access_token.c.user_id, admins),
    )


# ------------------------------------------------------------------- lists
@dataclass(frozen=True, slots=True)
class AgentToken:
    name: str
    user_id: int
    last_used_at: datetime | None


def agent_tokens() -> list[AgentToken]:
    """The live tokens of MCP clients, the last used first."""
    query = (
        select(access_token.c.name, access_token.c.user_id, access_token.c.last_used_at)
        .where(access_token.c.client_id.like("mcp:%"), access_token.c.revoked_at.is_(None))
        .order_by(access_token.c.last_used_at.desc().nulls_last())
    )
    with connection() as conn:
        rows = conn.execute(query).all()
    return [AgentToken(name, owner, used) for name, owner, used in rows]


@dataclass(frozen=True, slots=True)
class ProjectFolder:
    folder: str
    org: str
    org_name: str


def project_folders() -> list[ProjectFolder]:
    owned = project.join(organisation, organisation.c.id == project.c.org_id)
    query = select(project.c.folder, organisation.c.slug, organisation.c.name).select_from(owned)
    with connection() as conn:
        return [ProjectFolder(*row) for row in conn.execute(query)]


@dataclass(frozen=True, slots=True)
class AccountUse:
    """By account id. One that is not in a mapping has none."""

    last_seen: Mapping[int, datetime]
    two_factor: Collection[int]
    organisations: Mapping[int, int]
    projects: Mapping[int, int]  # those the account created


def account_use() -> AccountUse:
    seen = select(user_session.c.user_id, func.max(user_session.c.last_seen_at))
    protected = select(user_totp.c.user_id).where(user_totp.c.confirmed_at.is_not(None))
    joined = select(membership.c.user_id, func.count())
    created = select(project.c.created_by, func.count()).where(project.c.created_by.is_not(None))
    with connection() as conn:
        return AccountUse(
            last_seen={user: moment for user, moment in conn.execute(seen.group_by(user_session.c.user_id))},
            two_factor=set(conn.execute(protected).scalars()),
            organisations={user: n for user, n in conn.execute(joined.group_by(membership.c.user_id))},
            projects={user: n for user, n in conn.execute(created.group_by(project.c.created_by))},
        )


def organisations(sizes: Mapping[str, int]) -> list[AdminOrg]:
    """``sizes`` is each project folder's bytes."""
    belonging = select(membership.c.org_id, membership.c.role, users.c.username).select_from(
        membership.join(users, users.c.id == membership.c.user_id)
    )
    members: defaultdict[int, int] = defaultdict(int)
    owners: defaultdict[int, list[str]] = defaultdict(list)
    folders: defaultdict[int, list[str]] = defaultdict(list)
    with connection() as conn:
        rows = conn.execute(select(organisation).order_by(organisation.c.id)).mappings().all()
        for org_id, role, username in conn.execute(belonging):
            members[org_id] += 1
            if role == "owner":
                owners[org_id].append(username)
        for org_id, folder in conn.execute(select(project.c.org_id, project.c.folder)):
            folders[org_id].append(folder)
    return [
        AdminOrg(
            slug=row["slug"],
            name=row["name"],
            personal=row["personal"],
            owners=sorted(owners[row["id"]]),
            members=members[row["id"]],
            projects=len(folders[row["id"]]),
            bytes=sum(sizes.get(folder, 0) for folder in folders[row["id"]]),
            created_at=row["created_at"],
        )
        for row in rows
    ]


def projects(sizes: Mapping[str, int]) -> list[AdminProject]:
    """``sizes`` is each project folder's bytes."""
    owned = project.join(organisation, organisation.c.id == project.c.org_id)
    query = (
        select(project, organisation.c.slug, users.c.username)
        .select_from(owned.outerjoin(users, users.c.id == project.c.created_by))
        .order_by(project.c.id)
    )
    per_project = select(image.c.project_id, func.count()).group_by(image.c.project_id)
    with connection() as conn:
        images = {project_id: count for project_id, count in conn.execute(per_project)}
        rows = conn.execute(query).mappings().all()
    return [
        AdminProject(
            name=row["folder"],
            title=row["name"],
            org=row["slug"],
            setup_type=row["setup_type"],
            images=images.get(row["id"], 0),
            bytes=sizes.get(row["folder"], 0),
            created_by=row["username"],
            created_at=row["created_at"],
            archived=row["archived_at"] is not None,
        )
        for row in rows
    ]
