"""The admin console's API: install policy, accounts, usage, storage and the audit trail.

Every route answers 403 ``admin_required`` to anyone but an install
administrator, with ``context.reason`` saying why: ``not_admin``,
``token_scope`` (a token without the admin scope), ``token_projects`` (one
limited to some projects) or ``agents_off`` (an agent while agents may not
administer). The console page, the SDK's
``client.admin``, the CLI's ``visiofirm admin`` and the agent tools all call
these routes or the functions behind them.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status

from visiofirm import events
from visiofirm.accounts import administrators
from visiofirm.accounts.administrators import admins, require_admin, set_admins
from visiofirm.agent.switch import KEY, install_enabled
from visiofirm.api.deps import BrowserSession, CurrentUser, Jobs
from visiofirm.core.days import TZ_HELP
from visiofirm.db import settings as settings_store
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.administration import (
    AdminOrg,
    AdminProject,
    AdminSettings,
    AdminToken,
    AdminTokenIn,
    AdminUser,
    AuditOut,
    Live,
    Overview,
    SignupIn,
    SignupSettings,
    Storage,
    Usage,
    UserAction,
)
from visiofirm.schemas.base import Schema
from visiofirm.schemas.security import TokenCreated
from visiofirm.services import administration


def admin_only(user: CurrentUser) -> None:
    require_admin(user.id)


# Every route here is the administrators', checked once for all of them.
router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(admin_only)])

Days = Query(default=30, ge=1, le=365, description="How many days back, ending today.")
TimeZone = Query(default=None, max_length=64, description=TZ_HELP)


class AgentsSwitch(Schema):
    enabled: bool


class Admins(Schema):
    user_ids: list[int]


class AgentsState(Schema):
    agents_enabled: bool


class AdminList(Schema):
    install_admins: list[int]


def _settings() -> AdminSettings:
    policy = administrators.signup_policy()
    return AdminSettings(
        agents_enabled=install_enabled(),
        agents_may_administer=administrators.agents_may_administer(),
        install_admins=admins(),
        signup=SignupSettings(mode=policy.mode, require_two_factor=policy.require_two_factor),
    )


@router.get("/settings", response_model=AdminSettings, summary="Install settings")
def get_settings_() -> AdminSettings:
    return _settings()


@router.put(
    "/settings/agents",
    response_model=AgentsState,
    summary="Turn agents (chat and MCP) on or off for the whole install",
)
def put_agents(body: AgentsSwitch) -> AgentsState:
    settings_store.install_put(KEY, body.enabled)
    events.emit("settings.agents", enabled=body.enabled)
    return AgentsState(agents_enabled=body.enabled)


@router.put(
    "/settings/agents-administer",
    response_model=AdminSettings,
    summary="Let agents use administrator tools (off by default)",
)
def put_agents_administer(body: AgentsSwitch) -> AdminSettings:
    administrators.set_agents_may_administer(body.enabled)
    return _settings()


@router.put("/settings/admins", response_model=AdminList, summary="Choose the install administrators")
def put_admins(body: Admins) -> AdminList:
    if not body.user_ids:
        raise ValidationFailed("Keep at least one administrator")
    set_admins(body.user_ids)
    return AdminList(install_admins=admins())


@router.put(
    "/signup",
    response_model=AdminSettings,
    summary="Who may sign up, and whether two-step sign-in is required",
)
def put_signup(body: SignupIn) -> AdminSettings:
    administrators.set_signup_policy(body.mode, body.require_two_factor)
    return _settings()


# ------------------------------------------------------------------- reads
@router.get("/overview", response_model=Overview, summary="Everything on the console's first page")
def overview(jobs: Jobs, days: int = Days, tz: str | None = TimeZone) -> Overview:
    return administration.overview(jobs, days, tz)


@router.get("/usage", response_model=Usage, summary="Work per day: by people and by accepted predictions")
def usage(
    days: int = Days,
    org: str | None = Query(default=None, description="Only this workspace's projects (its slug)."),
    tz: str | None = TimeZone,
) -> Usage:
    return administration.usage(days, org, tz)


@router.get("/storage", response_model=Storage, summary="Disk use per workspace and project")
def storage() -> Storage:
    return administration.storage()


@router.get("/live", response_model=Live, summary="Jobs running, models loaded, agents working")
def live(jobs: Jobs) -> Live:
    return administration.live(jobs)


@router.get("/users", response_model=list[AdminUser], summary="Every account on the install")
def users(
    q: str | None = Query(default=None, description="Match username, email or name."),
) -> list[AdminUser]:
    return administration.list_users(q)


@router.get("/orgs", response_model=list[AdminOrg], summary="Every workspace, with members and size")
def orgs(
    include_bytes: bool = Query(
        default=True, description="Walk each workspace's project folders for its size."
    ),
) -> list[AdminOrg]:
    return administration.list_orgs(include_bytes=include_bytes)


@router.get(
    "/projects",
    response_model=list[AdminProject],
    summary="Every project's name, workspace and size (not its data)",
)
def projects() -> list[AdminProject]:
    return administration.list_projects()


@router.get("/audit", response_model=list[AuditOut], summary="The audit trail, newest first")
def audit(
    days: int | None = Query(default=None, ge=1, le=3650),
    channel: str | None = Query(default=None, description="web, api, mcp, agent, cli or system."),
    q: str | None = Query(default=None, description="Match the action, the target or the username."),
    limit: int = Query(default=200, ge=1, le=1000),
) -> list[AuditOut]:
    return administration.audit_entries(days=days, channel=channel, search=q, limit=limit)


# ----------------------------------------------------------------- actions
@router.post("/users/{user_id}", response_model=AdminUser, summary="Act on an account")
def act_on_user(user_id: int, body: UserAction, user: CurrentUser) -> AdminUser:
    return administration.act_on_user(user_id, body, by=user.id)


@router.get("/tokens", response_model=list[AdminToken], summary="Live tokens with the admin scope")
def admin_tokens() -> list[AdminToken]:
    return administration.admin_tokens()


@router.post(
    "/tokens",
    response_model=TokenCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create an admin token for yourself (shown once; from a browser session only)",
)
def create_admin_token(body: AdminTokenIn, browser: BrowserSession) -> TokenCreated:
    user, _ = browser
    raw, token = administration.create_admin_token(user.id, body.name, body.expires_in_days)
    return TokenCreated(token=raw, **token.public().model_dump())


@router.delete("/tokens/{token_id}", response_model=AdminToken, summary="Revoke an admin token")
def revoke_admin_token(token_id: int) -> AdminToken:
    return administration.revoke_admin_token(token_id)
