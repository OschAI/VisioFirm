"""What the admin console reads, and the actions it takes on accounts.

Every number here is counted from the database, the disk or the job backend
at the moment it is asked for: nothing is estimated or kept on the side. The
console, the API, the SDK, the CLI and the agent tools all read through these
functions, behind :func:`visiofirm.accounts.administrators.require_admin`.

An administrator sees which projects exist and how big they are, never what
is in them: opening a project still needs membership of its organisation.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from visiofirm import events
from visiofirm.accounts import administrators, sessions, tokens, twofactor
from visiofirm.core.days import Period, today, zone
from visiofirm.db import audit, installed, work_done
from visiofirm.db.incident_lists import open_count
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.users import Account, get_account_store
from visiofirm.db.work_done import Work
from visiofirm.errors import Conflict, NotFound
from visiofirm.schemas.administration import (
    AdminOrg,
    AdminProject,
    AdminToken,
    AdminUser,
    AuditOut,
    ConnectedAgent,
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
from visiofirm.services import disk
from visiofirm.services.click_segment import SEGMENTER
from visiofirm.services.jobs import JobBackend

ACTIVE_DAYS = 7
USAGE_NOTE = (
    "People: images and video frames a person marked finished, on the day of their last review. "
    "Accepted / rejected: suggestions accepted or discarded that day; accuracy is "
    "accepted over both. Active time: seconds the editor reported working on images (idle gaps "
    "above a minute are not counted)."
)


def _since(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


# ------------------------------------------------------------------- reads
def _accuracy(work: Work) -> float | None:
    total = work.accepted + work.rejected
    return round(work.accepted / total, 4) if total else None


def usage(days: int = 30, org: str | None = None, tz: str | None = None) -> Usage:
    """Work done per day, by people and suggestions, with active time and accuracy, per organisation.

    The days are those of ``tz`` and end today.
    """
    clock = zone(tz)
    last = today(clock)
    period = Period(last - timedelta(days=days - 1), last, clock)
    org_id = get_organisation_store().organisation_by_slug(org).org_id if org else None
    done = work_done.by_day(period, org_id)
    series = [_usage_day(day, done.get(day, Work())) for day in map(str, period.days())]
    by_org = [
        OrgUsage(
            org=one.slug,
            name=one.name,
            people=one.work.people,
            accepted=one.work.accepted,
            rejected=one.work.rejected,
            seconds=round(one.work.seconds, 2),
            accuracy=_accuracy(one.work),
        )
        for one in work_done.by_organisation(period.start, org_id)
    ]
    by_org.sort(key=lambda o: (o.people + o.accepted + o.rejected, o.seconds), reverse=True)
    return Usage(days=days, tz=str(clock), series=series, by_org=by_org, note=USAGE_NOTE)


def _usage_day(day: str, work: Work) -> UsageDay:
    return UsageDay(
        day=day,
        people=work.people,
        accepted=work.accepted,
        rejected=work.rejected,
        seconds=round(work.seconds, 2),
        accuracy=_accuracy(work),
    )


def _largest_first(items: list[StorageItem]) -> list[StorageItem]:
    return sorted(items, key=lambda item: item.bytes, reverse=True)


def _sizes_by_org(sizes: Mapping[str, int], folders: list[installed.ProjectFolder]) -> list[StorageItem]:
    totals: defaultdict[tuple[str, str], int] = defaultdict(int)
    for one in folders:
        totals[one.org, one.org_name] += sizes.get(one.folder, 0)
    return _largest_first(
        [StorageItem(name=name, org=slug, bytes=size) for (slug, name), size in totals.items()]
    )


def storage() -> Storage:
    sizes = disk.project_sizes()
    folders = installed.project_folders()
    weights = disk.weights_bytes()
    projects = sum(sizes.values())
    return Storage(
        total_bytes=projects + weights + disk.other_bytes(),
        free_bytes=disk.free_bytes(),
        projects_bytes=projects,
        weights_bytes=weights,
        database_bytes=disk.database_bytes(),
        by_org=_sizes_by_org(sizes, folders),
        by_project=_largest_first(
            [StorageItem(name=one.folder, org=one.org, bytes=sizes.get(one.folder, 0)) for one in folders]
        ),
    )


def live(jobs: JobBackend) -> Live:
    usernames = {account.id: account.username for account in get_account_store().users()}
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
        sessions=installed.sessions_signed_in(),
        segmenter_loaded=SEGMENTER.loaded,
        weights=_largest_first(
            [StorageItem(name=name, bytes=size) for name, size in disk.weight_sizes().items()]
        ),
        agent_sessions=installed.agents_working(),
        agents=[
            ConnectedAgent(
                name=token.name, owner=usernames.get(token.user_id, "?"), last_used_at=token.last_used_at
            )
            for token in installed.agent_tokens()
        ],
    )


def _attention() -> list[str]:
    """Plain facts an administrator may act on, each counted, none guessed."""
    notes: list[str] = []
    policy, admins = administrators.signup_policy(), administrators.admins()
    if len(admins) == 1:
        notes.append("There is one administrator; a second one keeps the install manageable if they leave.")
    if policy.require_two_factor:
        without = installed.accounts_without_two_factor()
        if without:
            notes.append(f"{without} account(s) have not set up the two-step sign-in this install requires.")
    elif policy.mode == "open":
        notes.append("Anyone who can reach this server may sign up, without two-step sign-in.")
    endless = installed.endless_admin_tokens(admins)
    if endless:
        notes.append(f"{endless} administrator token(s) never expire.")
    return notes


def audit_entries(
    *, days: int | None = None, channel: str | None = None, search: str | None = None, limit: int = 200
) -> list[AuditOut]:
    since = _since(days) if days else None
    found = audit.entries(since=since, channel=channel, search=search, limit=limit)
    return [AuditOut.model_validate(entry, from_attributes=True) for entry in found]


def overview(jobs: JobBackend, days: int = 30, tz: str | None = None) -> Overview:
    sizes = disk.project_sizes()
    return Overview(
        kpis=Kpis(
            **asdict(installed.holdings(active_since=_since(ACTIVE_DAYS))),
            storage_bytes=sum(sizes.values()),
            free_bytes=disk.free_bytes(),
            open_incidents=open_count(),
        ),
        usage=usage(days, tz=tz),
        storage_by_org=_sizes_by_org(sizes, installed.project_folders()),
        projects_by_type=installed.projects_by_type(),
        live=live(jobs),
        attention=_attention(),
        recent=audit_entries(limit=8),
    )


def list_users(search: str | None = None) -> list[AdminUser]:
    admins, use = administrators.admins(), installed.account_use()
    needle = (search or "").strip().lower()
    return [
        AdminUser(
            id=account.id,
            username=account.username,
            email=account.email,
            name=_full_name(account),
            created_at=account.created_at,
            last_seen_at=use.last_seen.get(account.id),
            admin=account.id in admins,
            disabled=account.disabled,
            two_factor=account.id in use.two_factor,
            organisations=use.organisations.get(account.id, 0),
            projects=use.projects.get(account.id, 0),
        )
        for account in get_account_store().users()
        if needle in f"{account.username} {account.email} {_full_name(account)}".lower()
    ]


def _full_name(account: Account) -> str:
    return f"{account.first_name} {account.last_name}".strip()


def list_orgs(*, include_bytes: bool = True) -> list[AdminOrg]:
    """Every organisation; without ``include_bytes`` their sizes are 0 and no folder is walked."""
    return installed.organisations(disk.project_sizes() if include_bytes else {})


def list_projects() -> list[AdminProject]:
    return installed.projects(disk.project_sizes())


# ----------------------------------------------------------------- actions
def act_on_user(user_id: int, action: UserAction, *, by: int) -> AdminUser:
    """Disable, enable, reset two-step sign-in, change administrators, or sign out everywhere."""
    account = get_account_store().by_id(user_id)
    if account is None:
        raise NotFound("No such account", user_id=user_id)
    match action.action:
        case "disable":
            if user_id == by:
                raise Conflict("You cannot disable your own account")
            with administrators.keeping_one():
                get_account_store().set_disabled(user_id, True)
                sessions.revoke_all(user_id)
        case "enable":
            get_account_store().set_disabled(user_id, False)
        case "reset_two_factor":
            twofactor.disable(user_id)
        case "make_admin":
            administrators.set_admin(user_id, True)
        case "remove_admin":
            administrators.set_admin(user_id, False)
        case "sign_out_everywhere":
            sessions.revoke_all(user_id)
    # Who is an administrator is told of by administrators.set_admins.
    if action.action not in ("make_admin", "remove_admin"):
        events.emit(f"user.{action.action}", target=account.username)
    return next(u for u in list_users() if u.id == user_id)


def admin_tokens() -> list[AdminToken]:
    """Live tokens with the admin scope held by administrators: the keys to this console."""
    usernames = {a.id: a.username for a in get_account_store().users()}
    return [
        AdminToken(owner=usernames.get(token.user_id, "?"), **token.public().model_dump())
        for user_id in administrators.admins()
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
