"""What the admin console reads, and the actions it takes on accounts.

Every number here is counted from the database, the disk or the job backend
at the moment it is asked for: nothing is estimated or kept on the side. The
console, the API, the SDK, the CLI and the agent tools all read through these
functions, behind :func:`visiofirm.admin.require_admin`.

An administrator sees which projects exist and how big they are, never what
is in them: opening a project still needs membership of its organisation.
"""

from __future__ import annotations

import os
import shutil
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import ColumnElement, Select, func, select

from visiofirm import admin, audit, events, sessions, tokens, twofactor
from visiofirm.config import get_settings
from visiofirm.days import day_start, local_day, today, zone
from visiofirm.db.accounts import get_account_store
from visiofirm.db.engine import connection
from visiofirm.db.tables import (
    access_token,
    agent_session,
    annotation,
    annotation_time,
    as_utc,
    image,
    membership,
    organisation,
    prediction_decision,
    project,
    user_session,
    user_totp,
    users,
)
from visiofirm.errors import Conflict, NotFound
from visiofirm.observability.incidents import open_count
from visiofirm.schemas import (
    AdminOrg,
    AdminProject,
    AdminToken,
    AdminUser,
    AuditOut,
    ConnectedAgent,
    Count,
    Kpis,
    Live,
    LiveJob,
    OrgUsage,
    Overview,
    Storage,
    StorageItem,
    Usage,
    UsageDay,
    UserAction,
)
from visiofirm.services.jobs import JobBackend

ACTIVE_DAYS = 7
USAGE_NOTE = (
    "People: images and video frames a person marked finished, on the day of their last review. "
    "Accepted / rejected: model and agent predictions accepted or discarded that day; accuracy is "
    "accepted over both. Active time: seconds the editor reported working on images (idle gaps "
    "above a minute are not counted)."
)


def _folder_bytes(folder: Path, skip: tuple[Path, ...] = ()) -> int:
    """Bytes under ``folder`` but not under ``skip``, without following links; 0 when it does not exist."""
    total = 0
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if Path(root, d) not in skip]
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                continue
    return total


def _project_bytes() -> dict[str, int]:
    root = get_settings().projects_dir
    if not root.is_dir():
        return {}
    return {entry.name: _folder_bytes(entry) for entry in root.iterdir() if entry.is_dir()}


def _by_day(query: Select) -> dict[str, int]:
    with connection() as conn:
        return {str(day): count for day, count in conn.execute(query).all()}


def _since(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


def _people_query(
    since: datetime, group: ColumnElement[int] | ColumnElement[str], *where: ColumnElement[bool]
) -> Select:
    """Images and frames people marked finished since ``since``, counted by ``group``."""
    return (
        select(group, func.count())
        .select_from(image.join(project, project.c.id == image.c.project_id))
        .where(image.c.reviewed_at >= since, image.c.reviewed_by.is_not(None), *where)
        .group_by(group)
    )


def _decisions_query(
    since: datetime,
    group: ColumnElement[int] | ColumnElement[str],
    accepted: bool,
    *where: ColumnElement[bool],
) -> Select:
    """Predictions accepted or rejected since ``since``, counted by ``group``."""
    return (
        select(group, func.count())
        .select_from(prediction_decision.join(project, project.c.id == prediction_decision.c.project_id))
        .where(prediction_decision.c.ts >= since, prediction_decision.c.accepted.is_(accepted), *where)
        .group_by(group)
    )


def _accepted_query(
    since: datetime, group: ColumnElement[int] | ColumnElement[str], *where: ColumnElement[bool]
) -> Select:
    """Predictions accepted since ``since``, counted by ``group``."""
    return _decisions_query(since, group, True, *where)


def _time_query(
    since: datetime, group: ColumnElement[int] | ColumnElement[str], *where: ColumnElement[bool]
) -> Select:
    """Active annotation seconds since ``since``, summed by ``group``."""
    return (
        select(group, func.sum(annotation_time.c.seconds))
        .select_from(annotation_time.join(project, project.c.id == annotation_time.c.project_id))
        .where(annotation_time.c.started_at >= since, *where)
        .group_by(group)
    )


def _accuracy(accepted: int, rejected: int) -> float | None:
    total = accepted + rejected
    return round(accepted / total, 4) if total else None


def _seconds_grouped(query: Select) -> dict[str, float]:
    with connection() as conn:
        return {str(key): float(value or 0.0) for key, value in conn.execute(query).all()}


def usage(days: int = 30, org: str | None = None, tz: str | None = None) -> Usage:
    """Work done per day, by people and predictions, with active time and accuracy, per organisation.

    The days are those of ``tz`` and end today.
    """
    clock = zone(tz)
    last = today(clock)
    first = last - timedelta(days=days - 1)
    since, end = day_start(first, clock), day_start(last + timedelta(days=1), clock)

    def day_of(column: ColumnElement[datetime]) -> ColumnElement[str]:
        return local_day(column, since, end, clock)

    narrowed = [project.c.org_id == get_account_store().organisation_by_slug(org).org_id] if org else []
    people = _by_day(_people_query(since, day_of(image.c.reviewed_at), *narrowed))
    accepted = _by_day(_accepted_query(since, day_of(prediction_decision.c.ts), *narrowed))
    rejected = _by_day(_decisions_query(since, day_of(prediction_decision.c.ts), False, *narrowed))
    seconds = _seconds_grouped(_time_query(since, day_of(annotation_time.c.started_at), *narrowed))
    series = []
    for d in (first + timedelta(days=i) for i in range(days)):
        key = str(d)
        day_accepted = int(accepted.get(key, 0))
        day_rejected = int(rejected.get(key, 0))
        series.append(
            UsageDay(
                day=key,
                people=int(people.get(key, 0)),
                accepted=day_accepted,
                rejected=day_rejected,
                seconds=round(float(seconds.get(key, 0.0)), 2),
                accuracy=_accuracy(day_accepted, day_rejected),
            )
        )
    people_by_org = _grouped(_people_query(since, project.c.org_id, *narrowed))
    accepted_by_org = _grouped(_accepted_query(since, project.c.org_id, *narrowed))
    rejected_by_org = _grouped(_decisions_query(since, project.c.org_id, False, *narrowed))
    seconds_by_org = _seconds_grouped(_time_query(since, project.c.org_id, *narrowed))
    with connection() as conn:
        orgs = conn.execute(select(organisation.c.id, organisation.c.slug, organisation.c.name)).all()
    by_org = [
        OrgUsage(
            org=slug,
            name=name,
            people=int(people_by_org.get(org_id, 0)),
            accepted=int(accepted_by_org.get(org_id, 0)),
            rejected=int(rejected_by_org.get(org_id, 0)),
            seconds=round(float(seconds_by_org.get(str(org_id), 0.0)), 2),
            accuracy=_accuracy(int(accepted_by_org.get(org_id, 0)), int(rejected_by_org.get(org_id, 0))),
        )
        for org_id, slug, name in orgs
        if people_by_org.get(org_id)
        or accepted_by_org.get(org_id)
        or rejected_by_org.get(org_id)
        or seconds_by_org.get(str(org_id))
    ]
    by_org.sort(key=lambda o: (o.people + o.accepted + o.rejected, o.seconds), reverse=True)
    return Usage(days=days, tz=str(clock), series=series, by_org=by_org, note=USAGE_NOTE)


def _sizes_by_org(sizes: dict[str, int]) -> list[StorageItem]:
    with connection() as conn:
        rows = conn.execute(
            select(project.c.folder, organisation.c.slug, organisation.c.name).select_from(
                project.join(organisation, organisation.c.id == project.c.org_id)
            )
        ).all()
    totals: dict[tuple[str, str], int] = defaultdict(int)
    for folder, slug, name in rows:
        totals[(slug, name)] += sizes.get(folder, 0)
    items = [StorageItem(name=name, org=slug, bytes=size) for (slug, name), size in totals.items()]
    return sorted(items, key=lambda i: i.bytes, reverse=True)


def storage() -> Storage:
    settings = get_settings()
    sizes = _project_bytes()
    weights = _folder_bytes(settings.weights_dir)
    with connection() as conn:
        rows = conn.execute(
            select(project.c.folder, organisation.c.slug).select_from(
                project.join(organisation, organisation.c.id == project.c.org_id)
            )
        ).all()
    by_project = sorted(
        (StorageItem(name=folder, org=slug, bytes=sizes.get(folder, 0)) for folder, slug in rows),
        key=lambda i: i.bytes,
        reverse=True,
    )
    database = settings.database_file
    return Storage(
        total_bytes=sum(sizes.values())
        + weights
        + _folder_bytes(settings.cache_dir, skip=(settings.projects_dir, settings.weights_dir)),
        free_bytes=shutil.disk_usage(settings.cache_dir).free,
        projects_bytes=sum(sizes.values()),
        weights_bytes=weights,
        database_bytes=None
        if settings.database_url_override
        else (database.stat().st_size if database.is_file() else 0),
        by_org=_sizes_by_org(sizes),
        by_project=by_project,
    )


def _weights() -> list[StorageItem]:
    folder = get_settings().weights_dir
    if not folder.is_dir():
        return []
    items = [
        StorageItem(name=entry.name, bytes=_folder_bytes(entry) if entry.is_dir() else entry.stat().st_size)
        for entry in folder.iterdir()
    ]
    return sorted(items, key=lambda i: i.bytes, reverse=True)


def live(jobs: JobBackend) -> Live:
    from visiofirm.services.click_segment import SEGMENTER

    usernames = {a.id: a.username for a in get_account_store().users()}
    now = datetime.now(UTC)
    with connection() as conn:
        working = conn.execute(
            select(func.count()).select_from(agent_session).where(agent_session.c.status == "running")
        ).scalar_one()
        signed_in = conn.execute(
            select(func.count())
            .select_from(user_session)
            .where(user_session.c.revoked_at.is_(None), user_session.c.expires_at > now)
        ).scalar_one()
        agents = conn.execute(
            select(access_token.c.name, access_token.c.user_id, access_token.c.last_used_at)
            .where(access_token.c.client_id.like("mcp:%"), access_token.c.revoked_at.is_(None))
            .order_by(access_token.c.last_used_at.desc())
        ).all()
    return Live(
        jobs=[
            LiveJob(
                id=job.id,
                kind=job.kind,
                state=str(job.state),
                progress=round(job.progress, 2),
                owner=usernames.get(job.owner_id) if job.owner_id is not None else None,
            )
            for job in jobs.active()
        ],
        sessions=signed_in,
        segmenter_loaded=SEGMENTER.loaded,
        weights=_weights(),
        agent_sessions=working,
        agents=[
            ConnectedAgent(
                name=name, owner=usernames.get(owner, "?"), last_used_at=as_utc(used) if used else None
            )
            for name, owner, used in agents
        ],
    )


def _count(query: Select) -> int:
    with connection() as conn:
        return conn.execute(query).scalar_one()


def kpis(sizes: dict[str, int]) -> Kpis:
    """The headline counts; ``sizes`` is each project folder's bytes."""
    active_since = _since(ACTIVE_DAYS)
    settings = get_settings()
    return Kpis(
        users=_count(select(func.count()).select_from(users)),
        active_users=_count(
            select(func.count(func.distinct(user_session.c.user_id))).where(
                user_session.c.last_seen_at >= active_since
            )
        ),
        disabled_users=_count(
            select(func.count()).select_from(users).where(users.c.disabled_at.is_not(None))
        ),
        organisations=_count(
            select(func.count()).select_from(organisation).where(organisation.c.personal.is_(False))
        ),
        projects=_count(select(func.count()).select_from(project)),
        archived_projects=_count(
            select(func.count()).select_from(project).where(project.c.archived_at.is_not(None))
        ),
        images=_count(select(func.count()).select_from(image)),
        annotations=_count(
            select(func.count()).select_from(annotation).where(annotation.c.confidence.is_(None))
        ),
        pending_predictions=_count(
            select(func.count()).select_from(annotation).where(annotation.c.confidence.is_not(None))
        ),
        storage_bytes=sum(sizes.values()),
        free_bytes=shutil.disk_usage(settings.cache_dir).free,
        open_incidents=open_count(),
    )


def _projects_by_type() -> list[Count]:
    with connection() as conn:
        rows = conn.execute(
            select(project.c.setup_type, func.count())
            .group_by(project.c.setup_type)
            .order_by(func.count().desc())
        ).all()
    return [Count(key=key, count=count) for key, count in rows]


def _attention() -> list[str]:
    """Plain facts an administrator may act on, each counted, none guessed."""
    notes: list[str] = []
    policy = admin.signup_policy()
    if len(admin.admins()) == 1:
        notes.append("There is one administrator; a second one keeps the install manageable if they leave.")
    if policy.require_two_factor:
        with connection() as conn:
            without = conn.execute(
                select(func.count())
                .select_from(users)
                .where(
                    users.c.disabled_at.is_(None),
                    users.c.id.not_in(
                        select(user_totp.c.user_id).where(user_totp.c.confirmed_at.is_not(None))
                    ),
                )
            ).scalar_one()
        if without:
            notes.append(f"{without} account(s) have not set up the two-step sign-in this install requires.")
    elif policy.mode == "open":
        notes.append("Anyone who can reach this server may sign up, without two-step sign-in.")
    with connection() as conn:
        stale = conn.execute(
            select(func.count())
            .select_from(access_token)
            .where(
                access_token.c.revoked_at.is_(None),
                access_token.c.expires_at.is_(None),
                access_token.c.scopes.like('%"admin"%'),
                access_token.c.user_id.in_(admin.admins()),
            )
        ).scalar_one()
    if stale:
        notes.append(f"{stale} administrator token(s) never expire.")
    return notes


def audit_entries(
    *, days: int | None = None, channel: str | None = None, search: str | None = None, limit: int = 200
) -> list[AuditOut]:
    return [
        AuditOut.model_validate(e, from_attributes=True)
        for e in audit.entries(
            since=_since(days) if days else None, channel=channel, search=search, limit=limit
        )
    ]


def overview(jobs: JobBackend, days: int = 30, tz: str | None = None) -> Overview:
    sizes = _project_bytes()
    return Overview(
        kpis=kpis(sizes),
        usage=usage(days, tz=tz),
        storage_by_org=_sizes_by_org(sizes),
        projects_by_type=_projects_by_type(),
        live=live(jobs),
        attention=_attention(),
        recent=audit_entries(limit=8),
    )


# ---------------------------------------------------------------- listings
def _grouped(query: Select) -> dict[int, int]:
    with connection() as conn:
        return dict(conn.execute(query).all())


def list_users(search: str | None = None) -> list[AdminUser]:
    admins = set(admin.admins())
    with connection() as conn:
        last_seen: dict[int, datetime] = dict(
            conn.execute(
                select(user_session.c.user_id, func.max(user_session.c.last_seen_at)).group_by(
                    user_session.c.user_id
                )
            ).all()
        )
    two_factor = set(
        _grouped(
            select(user_totp.c.user_id, func.count())
            .where(user_totp.c.confirmed_at.is_not(None))
            .group_by(user_totp.c.user_id)
        )
    )
    orgs = _grouped(select(membership.c.user_id, func.count()).group_by(membership.c.user_id))
    created = _grouped(
        select(project.c.created_by, func.count())
        .where(project.c.created_by.is_not(None))
        .group_by(project.c.created_by)
    )
    needle = (search or "").strip().lower()
    out: list[AdminUser] = []
    for account in get_account_store().users():
        name = f"{account.first_name} {account.last_name}".strip()
        if needle and needle not in f"{account.username} {account.email} {name}".lower():
            continue
        seen = last_seen.get(account.id)
        out.append(
            AdminUser(
                id=account.id,
                username=account.username,
                email=account.email,
                name=name,
                created_at=account.created_at,
                last_seen_at=as_utc(seen) if seen is not None else None,
                admin=account.id in admins,
                disabled=account.disabled,
                two_factor=account.id in two_factor,
                organisations=orgs.get(account.id, 0),
                projects=created.get(account.id, 0),
            )
        )
    return out


def list_orgs(*, include_bytes: bool = True) -> list[AdminOrg]:
    """Every organisation; without ``include_bytes`` their sizes are 0 and no folder is walked."""
    sizes = _project_bytes() if include_bytes else {}
    with connection() as conn:
        orgs = conn.execute(select(organisation).order_by(organisation.c.id)).mappings().all()
        owners_rows = conn.execute(
            select(membership.c.org_id, users.c.username)
            .select_from(membership.join(users, users.c.id == membership.c.user_id))
            .where(membership.c.role == "owner")
        ).all()
        folders = conn.execute(select(project.c.org_id, project.c.folder)).all()
    owners: dict[int, list[str]] = defaultdict(list)
    for org_id, username in owners_rows:
        owners[org_id].append(username)
    org_bytes: dict[int, int] = defaultdict(int)
    org_projects: dict[int, int] = defaultdict(int)
    for org_id, folder in folders:
        org_bytes[org_id] += sizes.get(folder, 0)
        org_projects[org_id] += 1
    members = _grouped(select(membership.c.org_id, func.count()).group_by(membership.c.org_id))
    return [
        AdminOrg(
            slug=row["slug"],
            name=row["name"],
            personal=row["personal"],
            owners=sorted(owners[row["id"]]),
            members=members.get(row["id"], 0),
            projects=org_projects[row["id"]],
            bytes=org_bytes[row["id"]],
            created_at=as_utc(row["created_at"]),
        )
        for row in orgs
    ]


def list_projects() -> list[AdminProject]:
    sizes = _project_bytes()
    images = _grouped(select(image.c.project_id, func.count()).group_by(image.c.project_id))
    creator = users.alias("creator")
    with connection() as conn:
        rows = (
            conn.execute(
                select(project, organisation.c.slug, creator.c.username)
                .select_from(
                    project.join(organisation, organisation.c.id == project.c.org_id).outerjoin(
                        creator, creator.c.id == project.c.created_by
                    )
                )
                .order_by(project.c.id)
            )
            .mappings()
            .all()
        )
    return [
        AdminProject(
            name=row["folder"],
            title=row["name"],
            org=row["slug"],
            setup_type=row["setup_type"],
            images=images.get(row["id"], 0),
            bytes=sizes.get(row["folder"], 0),
            created_by=row["username"],
            created_at=as_utc(row["created_at"]),
            archived=row["archived_at"] is not None,
        )
        for row in rows
    ]


# ----------------------------------------------------------------- actions
def act_on_user(user_id: int, action: UserAction, *, by: int) -> AdminUser:
    """Disable, enable, reset two-step sign-in, change administrators, or sign out everywhere."""
    store = get_account_store()
    account = store.by_id(user_id)
    if account is None:
        raise NotFound("No such account", user_id=user_id)
    match action.action:
        case "disable":
            if user_id == by:
                raise Conflict("You cannot disable your own account")
            if admin.is_admin(user_id) and len(admin.admins()) == 1:
                raise Conflict("Keep at least one administrator who can sign in")
            store.set_disabled(user_id, True)
            sessions.revoke_all(user_id)
        case "enable":
            store.set_disabled(user_id, False)
        case "reset_two_factor":
            twofactor.disable(user_id)
        case "make_admin":
            admin.set_admin(user_id, True)
        case "remove_admin":
            admin.set_admin(user_id, False)
        case "sign_out_everywhere":
            sessions.revoke_all(user_id)
    # Administrator changes are audited by set_admins with the same names.
    if action.action not in ("make_admin", "remove_admin"):
        events.emit(f"user.{action.action}", target=account.username)
    return next(u for u in list_users() if u.id == user_id)


def admin_tokens() -> list[AdminToken]:
    """Live tokens with the admin scope held by administrators: the keys to this console."""
    usernames = {a.id: a.username for a in get_account_store().users()}
    return [
        AdminToken(owner=usernames.get(token.user_id, "?"), **token.public().model_dump())
        for user_id in admin.admins()
        for token in tokens.of_user(user_id)
        if "admin" in token.scopes and token.revoked_at is None
    ]


def create_admin_token(user_id: int, name: str, expires_in_days: int | None) -> tuple[str, tokens.Token]:
    raw, token = tokens.create(user_id, name, scopes=list(tokens.ALL_SCOPES), expires_in_days=expires_in_days)
    events.emit("token.created", target=str(token.id), name=token.name, scopes=list(token.scopes))
    return raw, token


def revoke_admin_token(token_id: int) -> AdminToken:
    token = tokens.get(token_id)
    if "admin" not in token.scopes:
        raise NotFound("No such admin token", token_id=token_id)
    revoked = tokens.revoke(token_id, token.user_id)
    events.emit("token.revoked", target=str(token_id))
    owner = get_account_store().by_id(token.user_id)
    return AdminToken(owner=owner.username if owner else "?", **revoked.public().model_dump())
