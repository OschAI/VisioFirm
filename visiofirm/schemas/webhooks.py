"""Wire contracts for webhooks: subscriptions, event catalogue and delivery log.

A subscription is either project-scoped (``project`` is the project folder
name) or workspace-scoped (``project`` is null). Its signing secret is
returned once, when it is created, and stored sealed at rest.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from visiofirm.schemas.base import Kept, Schema

WebhookScope = Literal["project", "org"]
DeliveryStatus = Literal["pending", "success", "failed"]


class WebhookCreate(Schema):
    url: str = Field(
        min_length=1,
        max_length=1000,
        description="The http(s) URL VisioFirm POSTs signed event payloads to.",
    )
    events: list[str] = Field(
        default_factory=lambda: ["*"],
        max_length=100,
        description="Event names or globs (e.g. 'annotations.*'); '*' subscribes to every documented event. "
        "GET /webhooks/events lists them.",
    )
    name: str = Field(default="", max_length=120, description="A label for the subscription.")
    enabled: bool = True
    project: str | None = Field(
        default=None,
        max_length=255,
        description="Project folder name for a project-scoped subscription; omit for a workspace one.",
    )
    org: str | None = Field(
        default=None,
        max_length=64,
        description="Workspace slug; defaults to the project's workspace or the caller's personal one.",
    )


class WebhookUpdate(Schema):
    url: Kept[Annotated[str, Field(min_length=1, max_length=1000)]] = None
    events: Kept[Annotated[list[str], Field(max_length=100)]] = None
    name: Kept[Annotated[str, Field(max_length=120)]] = None
    enabled: Kept[bool] = None


class WebhookOut(Schema):
    id: int
    name: str
    url: str
    events: list[str]
    enabled: bool
    scope: WebhookScope = Field(description="project or org.")
    project: str | None = Field(description="The project folder name, for a project-scoped subscription.")
    org: str = Field(description="The workspace's slug.")
    created_at: datetime
    last_status: str | None = Field(description="The last delivery result, e.g. '200 OK'.")
    last_delivery_at: datetime | None


class WebhookCreated(WebhookOut):
    secret: str = Field(
        description="The HMAC-SHA256 signing secret. Shown once; store it safely for verifying X-VisioFirm-Signature."
    )


class WebhookDelivery(Schema):
    id: int
    webhook_id: int
    event: str
    event_id: str
    status: DeliveryStatus
    attempts: int
    response_status: int | None
    response_excerpt: str | None = Field(
        default=None,
        description="The first 1000 characters of the receiver's answer, for who may change the webhook.",
    )
    error: str | None = Field(
        default=None, description="The transport error, when the request did not complete."
    )
    duration_ms: int | None
    created_at: datetime
    completed_at: datetime | None
    next_attempt_at: datetime | None


class WebhookEvents(Schema):
    events: list[str] = Field(description="Every documented event a subscription can name.")


__all__ = [
    "DeliveryStatus",
    "WebhookCreate",
    "WebhookCreated",
    "WebhookDelivery",
    "WebhookEvents",
    "WebhookOut",
    "WebhookScope",
    "WebhookUpdate",
]
