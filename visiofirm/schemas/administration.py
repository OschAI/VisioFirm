"""Wire contracts for the admin console."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field, JsonValue

from visiofirm.domain import SignupMode, UserActionName
from visiofirm.schemas.base import Schema
from visiofirm.schemas.security import TokenOut


class Kpis(Schema):
    users: int
    active_users: int = Field(description="Signed in during the last seven days.")
    disabled_users: int
    organisations: int = Field(description="Shared workspaces; personal workspaces are left out.")
    projects: int
    archived_projects: int
    images: int
    annotations: int
    pending_predictions: int
    storage_bytes: int
    free_bytes: int
    open_incidents: int = Field(description="Unexpected errors waiting for an administrator (Incidents).")


class UsageDay(Schema):
    day: str = Field(description="YYYY-MM-DD, in the report's time zone.")
    people: int = Field(description="Images or frames a person finished (marked reviewed) that day.")
    accepted: int = Field(description="Suggestions accepted that day.")
    rejected: int = Field(default=0, description="Suggestions rejected that day.")
    seconds: float = Field(default=0.0, description="Active annotation seconds reported that day.")
    accuracy: float | None = Field(
        default=None, description="Accepted / (accepted + rejected) that day; null without decisions."
    )


class OrgUsage(Schema):
    org: str
    name: str
    people: int
    accepted: int
    rejected: int = 0
    seconds: float = 0.0
    accuracy: float | None = None


class Usage(Schema):
    days: int
    tz: str = Field(default="UTC", description="The time zone the days are in.")
    series: list[UsageDay]
    by_org: list[OrgUsage]
    note: str = Field(
        description="What the numbers count. A frame counts on the day it was last reviewed; a "
        "prediction a person kept by saving the frame counts as that person's frame."
    )


class Count(Schema):
    key: str
    count: int


class StorageItem(Schema):
    name: str
    org: str | None = None
    bytes: int


class Storage(Schema):
    total_bytes: int = Field(description="Everything under the cache folder.")
    free_bytes: int
    projects_bytes: int
    weights_bytes: int
    database_bytes: int | None = Field(description="The SQLite file; None on PostgreSQL.")
    by_org: list[StorageItem]
    by_project: list[StorageItem]


class LiveJob(Schema):
    id: str
    kind: str
    state: str
    progress: float
    owner: str | None


class ConnectedAgent(Schema):
    name: str = Field(description="The MCP client the token was made for.")
    owner: str
    last_used_at: datetime | None


class Live(Schema):
    jobs: list[LiveJob]
    sessions: int = Field(description="Browser sessions signed in and not expired.")
    segmenter_loaded: bool
    weights: list[StorageItem] = Field(description="Model weights downloaded on this host.")
    agent_sessions: int = Field(description="Assistant and MCP sessions working right now.")
    agents: list[ConnectedAgent] = Field(description="MCP clients holding a live token, last used first.")


class AuditOut(Schema):
    id: int
    ts: datetime
    username: str | None
    actor: str
    channel: str = Field(description="web, api, mcp, agent, cli or system.")
    action: str
    target: str | None
    details: dict[str, JsonValue]


class Overview(Schema):
    kpis: Kpis
    usage: Usage
    storage_by_org: list[StorageItem]
    projects_by_type: list[Count]
    live: Live
    attention: list[str] = Field(description="Things an administrator may want to act on.")
    recent: list[AuditOut]


class AdminUser(Schema):
    id: int
    username: str
    email: str
    name: str
    created_at: datetime | None
    last_seen_at: datetime | None
    admin: bool
    disabled: bool
    two_factor: bool
    organisations: int
    projects: int = Field(description="Projects this account created.")


class AdminOrg(Schema):
    slug: str
    name: str
    personal: bool
    owners: list[str]
    members: int
    projects: int
    bytes: int
    created_at: datetime


class AdminProject(Schema):
    name: str = Field(description="The folder, as the API names projects.")
    title: str
    org: str
    setup_type: str
    images: int
    bytes: int
    created_by: str | None
    created_at: datetime
    archived: bool


class UserAction(Schema):
    action: UserActionName


class SignupSettings(Schema):
    mode: SignupMode = Field(
        description="open: anyone may sign up; invite: only with an invitation; closed: nobody."
    )
    require_two_factor: bool = Field(
        description="Everyone must set up two-step sign-in before using the app, from a browser, "
        "an API key or a token; service accounts are exempt.",
    )


class SignupIn(Schema):
    mode: SignupMode
    require_two_factor: bool | None = Field(
        default=None, description="Whether two-step sign-in is required; left out, that stays as it is."
    )


class AdminSettings(Schema):
    agents_enabled: bool
    agents_may_administer: bool = Field(
        description="Whether MCP agents and the assistant may use administrator tools."
    )
    install_admins: list[int]
    signup: SignupSettings


class AdminTokenIn(Schema):
    name: str = Field(min_length=1, max_length=120)
    expires_in_days: int | None = Field(default=90, ge=1, le=365)


class AdminToken(TokenOut):
    owner: str
