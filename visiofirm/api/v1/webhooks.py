"""Webhooks: project- or workspace-scoped subscriptions and their delivery log.

Project-scoped subscriptions are managed by the project's editors and owners;
workspace-scoped ones by the workspace's owners and install
administrators. The signing secret is returned once, on creation or when it is
replaced. Delivery and retry run as background jobs; ``POST /webhooks/{id}/test``
sends one synthetic ``webhook.test`` event at once and returns its delivery row.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Response, status

from visiofirm.api.deps import CurrentUser, Organisations
from visiofirm.schemas.webhooks import (
    DeliveryStatus,
    WebhookCreate,
    WebhookCreated,
    WebhookDelivery,
    WebhookEvents,
    WebhookOut,
    WebhookUpdate,
)
from visiofirm.services.webhooks import catalogue, endpoints, queueing
from visiofirm.services.webhooks.access import accessible, delivery_log, owner_of, subscriptions

router = APIRouter(tags=["webhooks"])


# ------------------------------------------------------------------ catalogue
@router.get(
    "/webhooks/events",
    response_model=WebhookEvents,
    summary="The events a webhook can subscribe to",
)
def list_webhook_events(user: CurrentUser) -> WebhookEvents:
    """The documented event names; a subscription may name them, or a glob such as
    ``annotations.*`` or ``*`` for every one of them."""
    return WebhookEvents(events=list(catalogue.EVENTS))


# ------------------------------------------------------------------ subscriptions
@router.get("/webhooks", response_model=list[WebhookOut], summary="List webhook subscriptions")
def list_webhooks(
    user: CurrentUser,
    orgs: Organisations,
    project: str | None = Query(
        default=None, description="Only those that hear this project: its own, and its workspace's."
    ),
    org: str | None = Query(default=None, description="Only this workspace's subscriptions."),
) -> list[WebhookOut]:
    return subscriptions(orgs, user.id, project=project, org=org)


@router.post(
    "/webhooks",
    response_model=WebhookCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create a webhook subscription",
)
def create_webhook(body: WebhookCreate, user: CurrentUser, orgs: Organisations) -> WebhookCreated:
    """Project-scoped when ``project`` is given, else workspace-scoped (``org``, or the
    caller's personal workspace). The answer carries the signing ``secret`` once."""
    org_id, project_id = owner_of(body, user, orgs)
    return endpoints.create_webhook(body, org_id=org_id, project_id=project_id)


@router.get("/webhooks/{webhook_id}", response_model=WebhookOut, summary="One webhook subscription")
def get_webhook(webhook_id: int, user: CurrentUser, orgs: Organisations) -> WebhookOut:
    return accessible(webhook_id, user.id, orgs, write=False)


@router.patch("/webhooks/{webhook_id}", response_model=WebhookOut, summary="Change a webhook subscription")
def update_webhook(
    webhook_id: int, body: WebhookUpdate, user: CurrentUser, orgs: Organisations
) -> WebhookOut:
    accessible(webhook_id, user.id, orgs, write=True)
    return endpoints.update_webhook(webhook_id, body)


@router.post(
    "/webhooks/{webhook_id}/secret",
    response_model=WebhookCreated,
    summary="Replace a webhook's signing secret",
)
def rotate_webhook_secret(webhook_id: int, user: CurrentUser, orgs: Organisations) -> WebhookCreated:
    """For a secret that was lost or leaked. The new one is in this answer and nowhere else;
    the old one stops signing at once."""
    accessible(webhook_id, user.id, orgs, write=True)
    return endpoints.rotate_secret(webhook_id)


@router.delete(
    "/webhooks/{webhook_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a webhook subscription and its delivery log",
)
def delete_webhook(webhook_id: int, user: CurrentUser, orgs: Organisations) -> Response:
    accessible(webhook_id, user.id, orgs, write=True)
    endpoints.delete_webhook(webhook_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/webhooks/{webhook_id}/test",
    response_model=WebhookDelivery,
    summary="Send a test delivery",
)
def send_test(webhook_id: int, user: CurrentUser, orgs: Organisations) -> WebhookDelivery:
    """POSTs a synthetic ``webhook.test`` event once, synchronously, and returns its log row."""
    accessible(webhook_id, user.id, orgs, write=True)
    return queueing.send_test(webhook_id)


# ------------------------------------------------------------------ deliveries
@router.get(
    "/webhooks/{webhook_id}/deliveries",
    response_model=list[WebhookDelivery],
    summary="A subscription's delivery log, newest first",
)
def list_webhook_deliveries(
    webhook_id: int,
    user: CurrentUser,
    orgs: Organisations,
    status_filter: DeliveryStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=1000),
) -> list[WebhookDelivery]:
    return delivery_log(orgs, user.id, webhook_id=webhook_id, status=status_filter, limit=limit)


@router.post(
    "/webhooks/{webhook_id}/deliveries/{delivery_id}/redeliver",
    response_model=WebhookDelivery,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Deliver a past event again",
)
def redeliver(webhook_id: int, delivery_id: int, user: CurrentUser, orgs: Organisations) -> WebhookDelivery:
    """Creates a new delivery with the same payload and schedules it."""
    accessible(webhook_id, user.id, orgs, write=True)
    return queueing.redeliver(webhook_id, delivery_id)


@router.get("/deliveries", response_model=list[WebhookDelivery], summary="Delivery log across subscriptions")
def list_deliveries(
    user: CurrentUser,
    orgs: Organisations,
    webhook_id: int | None = Query(default=None, description="Only this subscription's deliveries."),
    project: str | None = Query(default=None, description="Only subscriptions of this project."),
    org: str | None = Query(default=None, description="Only subscriptions of this workspace."),
    status_filter: DeliveryStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=1000),
) -> list[WebhookDelivery]:
    return delivery_log(
        orgs,
        user.id,
        webhook_id=webhook_id,
        project=project,
        org=org,
        status=status_filter,
        limit=limit,
    )
