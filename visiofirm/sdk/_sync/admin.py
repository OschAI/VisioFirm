# Written by tools/sync_sdk.py from visiofirm/sdk/_async/admin.py: edit that file, then run the script again.
"""The admin console: ``client.admin``."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from visiofirm.core.actor import Via
from visiofirm.domain import IncidentSource, IncidentStatus, SignupMode, UserActionName
from visiofirm.schemas.administration import (
    AdminOrg,
    AdminProject,
    AdminSettings,
    AdminToken,
    AdminUser,
    AuditOut,
    Live,
    Overview,
    Storage,
    Usage,
)
from visiofirm.schemas.incidents import GithubIssue, IncidentEvent, IncidentSettings, IncidentSummary
from visiofirm.schemas.security import TokenCreated
from visiofirm.sdk._sync.records import Incident
from visiofirm.sdk.models import AgentsState, many, one

if TYPE_CHECKING:
    from visiofirm.sdk._sync.client import Client


class Admin:
    """The admin console, for install administrators: ``client.admin.overview()``.

    Anyone else gets :class:`~visiofirm.errors.AdminRequired` (a subclass of
    ``AuthorizationFailed``) whose ``context["reason"]`` is ``not_admin``,
    ``token_scope`` (the token lacks the ``admin`` scope), ``token_projects`` (it
    is limited to some projects) or ``agents_off``.
    """

    def __init__(self, client: Client) -> None:
        self.client = client

    def settings(self) -> AdminSettings:
        return one(AdminSettings, self.client._call("GET", "/admin/settings"))

    def overview(self, *, days: int = 30, tz: str | None = None) -> Overview:
        """Counts, usage per day, storage per workspace, live jobs, and what needs attention."""
        return one(Overview, self.client._call("GET", "/admin/overview", params={"days": days, "tz": tz}))

    def usage(self, *, days: int = 30, org: str | None = None, tz: str | None = None) -> Usage:
        """Work per day, the days being those of ``tz`` (an IANA name; UTC by default)."""
        params = {"days": days, "org": org, "tz": tz}
        return one(Usage, self.client._call("GET", "/admin/usage", params=params))

    def storage(self) -> Storage:
        return one(Storage, self.client._call("GET", "/admin/storage"))

    def live(self) -> Live:
        return one(Live, self.client._call("GET", "/admin/live"))

    def users(self, search: str | None = None) -> list[AdminUser]:
        return many(AdminUser, self.client._call("GET", "/admin/users", params={"q": search}))

    def orgs(self, *, include_bytes: bool = True) -> list[AdminOrg]:
        """Every workspace, with its members and, unless left out, its size on disk."""
        return many(
            AdminOrg,
            self.client._call("GET", "/admin/orgs", params={"include_bytes": include_bytes}),
        )

    def projects(self) -> list[AdminProject]:
        """Every project's name, workspace, type and size; opening one still needs membership."""
        return many(AdminProject, self.client._call("GET", "/admin/projects"))

    def audit(
        self,
        *,
        days: int | None = None,
        channel: Via | None = None,
        search: str | None = None,
        limit: int = 200,
    ) -> list[AuditOut]:
        params = {"days": days, "channel": channel, "q": search, "limit": limit}
        return many(AuditOut, self.client._call("GET", "/admin/audit", params=params))

    def act(self, user_id: int, action: UserActionName) -> AdminUser:
        """Disable or enable an account, reset its two-step sign-in, change administrators, or sign it out."""
        return one(
            AdminUser,
            self.client._call(
                "POST", "/admin/users/{user_id}", {"user_id": user_id}, json={"action": action}
            ),
        )

    def set_admins(self, user_ids: Iterable[int]) -> list[int]:
        """Choose the install administrators (at least one); returns who they are now."""
        found = self.client._call("PUT", "/admin/settings/admins", json={"user_ids": list(user_ids)})
        admins = found.get("install_admins") if isinstance(found, dict) else None
        return [int(i) for i in admins if isinstance(i, int)] if isinstance(admins, list) else []

    def set_signup(self, mode: SignupMode, *, require_two_factor: bool | None = None) -> AdminSettings:
        """Who may sign up. Two-step sign-in stays required, or not, unless ``require_two_factor`` says."""
        body = {"mode": mode, "require_two_factor": require_two_factor}
        return one(AdminSettings, self.client._call("PUT", "/admin/signup", json=body))

    def set_agents(self, enabled: bool) -> AgentsState:
        """Turn the assistant and MCP on or off for the whole install."""
        return one(AgentsState, self.client._call("PUT", "/admin/settings/agents", json={"enabled": enabled}))

    def set_agents_may_administer(self, allowed: bool) -> AdminSettings:
        """Whether agents may use administrator tools; off by default."""
        return one(
            AdminSettings,
            self.client._call("PUT", "/admin/settings/agents-administer", json={"enabled": allowed}),
        )

    def tokens(self) -> list[AdminToken]:
        """Live tokens with the admin scope; one stops working for the console when its owner stops being an admin."""
        return many(AdminToken, self.client._call("GET", "/admin/tokens"))

    def create_token(self, name: str, *, expires_in_days: int | None = 90) -> TokenCreated:
        """Make yourself a token with the ``admin`` scope, shown this once; needs :meth:`Client.sign_in`."""
        body = {"name": name, "expires_in_days": expires_in_days}
        return one(TokenCreated, self.client._call("POST", "/admin/tokens", json=body))

    def revoke_token(self, token_id: int) -> AdminToken:
        return one(
            AdminToken, self.client._call("DELETE", "/admin/tokens/{token_id}", {"token_id": token_id})
        )

    # -------------------------------------------------------------- incidents
    def incidents(
        self,
        *,
        status: IncidentStatus | None = None,
        source: IncidentSource | None = None,
        since: datetime | None = None,
        search: str | None = None,
        release: str | None = None,
        project: str | None = None,
        limit: int = 200,
    ) -> list[Incident]:
        """Unexpected errors from the server, jobs, agents and browsers, most recently seen first."""
        params = {
            "status": status,
            "source": source,
            "since": since.isoformat() if since else None,
            "q": search,
            "release": release,
            "project": project,
            "limit": limit,
        }
        found = many(Incident, self.client._call("GET", "/admin/incidents", params=params))
        return [incident.bind(self) for incident in found]

    def incident(self, incident_id: str) -> Incident:
        """One incident, with its latest event in ``latest``."""
        path = {"incident_id": incident_id}
        found = self.client._call("GET", "/admin/incidents/{incident_id}", path)
        return one(Incident, found).bind(self)

    def incident_events(self, incident_id: str, *, limit: int = 50) -> list[IncidentEvent]:
        path, params = {"incident_id": incident_id}, {"limit": limit}
        return many(
            IncidentEvent,
            self.client._call("GET", "/admin/incidents/{incident_id}/events", path, params=params),
        )

    def set_incident_status(self, incident_id: str, status: IncidentStatus) -> Incident:
        path, body = {"incident_id": incident_id}, {"status": status}
        found = self.client._call("PATCH", "/admin/incidents/{incident_id}", path, json=body)
        return one(Incident, found).bind(self)

    def incidents_summary(self) -> IncidentSummary:
        """Open incidents, events and people in 24 hours, browser and job errors, the error rate."""
        return one(IncidentSummary, self.client._call("GET", "/admin/incidents/summary"))

    def incident_settings(self) -> IncidentSettings:
        return one(IncidentSettings, self.client._call("GET", "/admin/incidents/settings"))

    def set_incident_settings(
        self, *, retention_days: int | None = None, max_events: int | None = None
    ) -> IncidentSettings:
        """Change how long incidents are kept, and how many events of each; one left out stays."""
        body = {"retention_days": retention_days, "max_events": max_events}
        return one(IncidentSettings, self.client._call("PUT", "/admin/incidents/settings", json=body))

    def github_issue(self, incident_id: str) -> GithubIssue:
        """A redacted bug report: ``title``, ``body`` and a new-issue ``url``."""
        path = {"incident_id": incident_id}
        return one(GithubIssue, self.client._call("GET", "/admin/incidents/{incident_id}/github-issue", path))

    def support_bundle(self, to: str | Path) -> Path:
        """Save the server's redacted support zip (versions, settings, open incidents, logs) to ``to``."""
        return self.client._download("GET", "/admin/support-bundle", {}, to=to)
