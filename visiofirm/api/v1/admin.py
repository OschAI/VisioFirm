"""Install-wide settings an administrator changes at runtime."""

from __future__ import annotations

from fastapi import APIRouter

from visiofirm import events, settings_store
from visiofirm.admin import admins, require_admin, set_admins
from visiofirm.agent.switch import KEY, install_enabled
from visiofirm.api.deps import CurrentUser
from visiofirm.errors import ValidationFailed
from visiofirm.schemas import Schema

router = APIRouter(prefix="/admin", tags=["admin"])


class AgentsSwitch(Schema):
    enabled: bool


class Admins(Schema):
    user_ids: list[int]


class AgentsState(Schema):
    agents_enabled: bool


class AdminList(Schema):
    install_admins: list[int]


class InstallSettings(AgentsState, AdminList):
    pass


@router.get("/settings", response_model=InstallSettings, summary="Install settings")
async def get_settings_(user: CurrentUser) -> InstallSettings:
    require_admin(user.id)
    return InstallSettings(agents_enabled=install_enabled(), install_admins=admins())


@router.put(
    "/settings/agents",
    response_model=AgentsState,
    summary="Turn agents (chat and MCP) on or off for the whole install",
)
async def put_agents(body: AgentsSwitch, user: CurrentUser) -> AgentsState:
    require_admin(user.id)
    settings_store.install_put(KEY, body.enabled)
    events.emit("settings.agents", enabled=body.enabled)
    return AgentsState(agents_enabled=body.enabled)


@router.put("/settings/admins", response_model=AdminList, summary="Choose the install administrators")
async def put_admins(body: Admins, user: CurrentUser) -> AdminList:
    require_admin(user.id)
    if not body.user_ids:
        raise ValidationFailed("Keep at least one administrator")
    set_admins(body.user_ids)
    return AdminList(install_admins=admins())
