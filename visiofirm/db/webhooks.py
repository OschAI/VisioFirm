"""The webhooks of projects and organisations, as they are kept."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, delete, insert, or_, select, update
from sqlalchemy.engine import RowMapping

from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import _now, organisation, project, webhook, webhook_delivery
from visiofirm.errors import NotFound


@dataclass(frozen=True, slots=True)
class Webhook:
    id: int
    name: str
    url: str
    events: list[str]
    enabled: bool
    org_id: int
    org: str
    project_id: int | None
    project: str | None
    created_at: datetime
    last_status: str | None
    last_delivery_at: datetime | None


@dataclass(frozen=True, slots=True)
class NewWebhook:
    org_id: int
    project_id: int | None
    name: str
    url: str
    inside: bool | None
    events: list[str]
    secret: str  # sealed
    enabled: bool


@dataclass(frozen=True, slots=True)
class Reach:
    """Which webhooks are meant: those that fit all that is given.

    ``visible_projects`` leaves out the webhooks of other projects, and keeps those of an organisation.
    """

    ids: Collection[int] | None = None
    project_id: int | None = None
    org_id: int | None = None
    visible_projects: Collection[str] | None = None

    def conditions(self) -> list[ColumnElement[bool]]:
        """For a query that has the project joined."""
        found: list[ColumnElement[bool]] = []
        if self.ids is not None:
            found.append(webhook.c.id.in_(self.ids))
        if self.project_id is not None:
            found.append(webhook.c.project_id == self.project_id)
        if self.org_id is not None:
            found.append(webhook.c.org_id == self.org_id)
        if self.visible_projects is not None:
            found.append(or_(webhook.c.project_id.is_(None), project.c.folder.in_(self.visible_projects)))
        return found


_WEBHOOKS = (
    select(webhook, organisation.c.slug.label("org_slug"), project.c.folder.label("project_folder"))
    .select_from(
        webhook.join(organisation, organisation.c.id == webhook.c.org_id).outerjoin(
            project, project.c.id == webhook.c.project_id
        )
    )
    .order_by(webhook.c.id.desc())
)


def _events(kept: str) -> list[str]:
    try:
        parsed = json.loads(kept)
    except json.JSONDecodeError:
        return ["*"]
    names = parsed if isinstance(parsed, list) else []
    return [name for name in names if isinstance(name, str)] or ["*"]


def kept_events(events: list[str]) -> str:
    return json.dumps(events)


def _webhook(row: RowMapping) -> Webhook:
    return Webhook(
        id=row["id"],
        name=row["name"],
        url=row["url"],
        events=_events(row["events"]),
        enabled=row["enabled"],
        org_id=row["org_id"],
        org=row["org_slug"],
        project_id=row["project_id"],
        project=row["project_folder"],
        created_at=row["created_at"],
        last_status=row["last_status"],
        last_delivery_at=row["last_delivery_at"],
    )


def get(webhook_id: int) -> Webhook:
    with connection() as conn:
        row = conn.execute(_WEBHOOKS.where(webhook.c.id == webhook_id)).mappings().first()
    if row is None:
        raise NotFound("Webhook not found", webhook_id=webhook_id)
    return _webhook(row)


def within(reach: Reach) -> list[Webhook]:
    """The newest first."""
    with connection() as conn:
        rows = conn.execute(_WEBHOOKS.where(*reach.conditions())).mappings()
        return [_webhook(row) for row in rows]


def listening(org_id: int, project_id: int | None) -> list[tuple[int, list[str]]]:
    """The enabled webhooks something in the organisation is told to, and the events each asks for."""
    of_organisation = webhook.c.project_id.is_(None)
    scope = (
        of_organisation if project_id is None else or_(webhook.c.project_id == project_id, of_organisation)
    )
    asked = select(webhook.c.id, webhook.c.events).where(
        webhook.c.enabled.is_(True), webhook.c.org_id == org_id, scope
    )
    with connection() as conn:
        return [(row.id, _events(row.events)) for row in conn.execute(asked)]


def add(made: NewWebhook) -> int:
    """Its id. Refused when its project was deleted meanwhile."""
    named = select(project.c.id).where(project.c.id == made.project_id)
    new = insert(webhook).values(
        org_id=made.org_id,
        project_id=made.project_id,
        name=made.name,
        url=made.url,
        inside=made.inside,
        events=kept_events(made.events),
        secret=made.secret,
        enabled=made.enabled,
        created_at=_now(),
    )
    with transaction() as conn:
        held = conn.execute(named.with_for_update(read=True, key_share=True)).first()
        if made.project_id is not None and held is None:
            raise NotFound("Project not found", project_id=made.project_id)
        made_id: int = conn.execute(new.returning(webhook.c.id)).scalar_one()
    return made_id


def change(webhook_id: int, values: Mapping[str, object]) -> None:
    with transaction() as conn:
        conn.execute(update(webhook).where(webhook.c.id == webhook_id).values(**values))


def remove(webhook_id: int) -> None:
    """With the log of its deliveries."""
    with transaction() as conn:
        conn.execute(delete(webhook_delivery).where(webhook_delivery.c.webhook_id == webhook_id))
        conn.execute(delete(webhook).where(webhook.c.id == webhook_id))
