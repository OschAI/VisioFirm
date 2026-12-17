"""Webhooks: project- or organisation-scoped subscriptions and their delivery log.

Project-scoped subscriptions are managed by the project's editors and owners;
organisation-scoped ones by the organisation's owners and install
administrators. The signing secret is returned once, on creation or when it is
replaced. Delivery and retry run as background jobs; ``POST /webhooks/{id}/test``
sends one synthetic ``webhook.test`` event at once and returns its delivery row.
"""

from __future__ import annotations

from collections.abc import Iterable

from fastapi import APIRouter, Query, Response, status

from visiofirm.actor import require_every_project, require_scope
from visiofirm.admin import may_administer
from visiofirm.api.deps import Accounts, CurrentUser, authorise_project, project_root
from visiofirm.errors import AuthorizationFailed, NotFound, ValidationFailed, VisioFirmError
from visiofirm.models.user import User
from visiofirm.schemas import (
    DeliveryStatus,
    WebhookCreate,
    WebhookCreated,
    WebhookDelivery,
    WebhookEvents,
    WebhookOut,
    WebhookUpdate,
)
from visiofirm.services import webhooks

router = APIRouter(tags=["webhooks"])


# ------------------------------------------------------------------ access
def _no_project_limit() -> None:
    """A token limited to some projects cannot see or manage organisation-wide subscriptions."""
    require_every_project("This token is limited to some projects; use the project's webhooks instead")


def organisation_id(accounts: Accounts, slug: str, user_id: int, *, administer: bool) -> int:
    _no_project_limit()
    found = accounts.organisation_by_slug(slug)
    role = accounts.role_in(found.org_id, user_id)
    admin = may_administer(user_id)
    if role is None and not admin:
        raise NotFound("Organisation not found", org=slug)
    if administer:
        require_scope("admin")
        if not (admin or (role is not None and role.can_administer)):
            raise AuthorizationFailed(
                "Only an owner can manage this organisation's webhooks",
                role=str(role) if role else None,
            )
    return found.org_id


def _project(accounts: Accounts, name: str, user_id: int, *, write: bool) -> tuple[int, int, str]:
    root = project_root(name)
    authorise_project(root.name, user_id, write=write)
    record = accounts.project_record(root.name)
    if record is None:
        raise NotFound("Project not found", project=name)
    project_id = webhooks.project_id_for(record.name)
    if project_id is None:
        raise NotFound("Project not found", project=name)
    org_slug = accounts.organisation(record.org_id).slug
    return project_id, record.org_id, org_slug


def _visible_projects(accounts: Accounts, user_id: int) -> list[str]:
    """The project folders this account may see; hidden projects' hooks stay hidden."""
    return [record.name for record in accounts.projects_visible_to(user_id)]


def _require(accounts: Accounts, found: WebhookOut, user_id: int, *, write: bool) -> None:
    """Refuse an account that may not see the subscription, or with ``write`` not manage it."""
    if found.project is not None:
        _project(accounts, found.project, user_id, write=write)
        return
    if write:
        require_scope("write")
    organisation_id(accounts, found.org, user_id, administer=write)


def _managed(accounts: Accounts, found: Iterable[WebhookOut], user_id: int) -> set[int]:
    """Those of the subscriptions that this account may change."""
    manages: dict[tuple[str, str | None], bool] = {}
    for where, item in {(item.org, item.project): item for item in found}.items():
        try:
            _require(accounts, item, user_id, write=True)
            manages[where] = True
        except VisioFirmError:
            manages[where] = False
    return {item.id for item in found if manages[(item.org, item.project)]}


def _shown(accounts: Accounts, found: list[WebhookOut], user_id: int) -> list[WebhookOut]:
    """The subscriptions as this account may read them.

    An address often carries its receiver's token, in the path or the query
    string, so it is whole only for those who may change the subscription.
    """
    managed = _managed(accounts, found, user_id)
    return [
        item if item.id in managed else item.model_copy(update={"url": webhooks.shown_url(item.url)})
        for item in found
    ]


def _shown_deliveries(
    accounts: Accounts, found: list[WebhookDelivery], user_id: int
) -> list[WebhookDelivery]:
    """The same for a log: a receiver's answer may repeat the address it was sent to."""
    ids = {item.webhook_id for item in found}
    managed = _managed(accounts, webhooks.list_webhooks(ids=ids), user_id)
    return [
        item if item.webhook_id in managed else item.model_copy(update={"response_excerpt": None})
        for item in found
    ]


def accessible(webhook_id: int, user_id: int, accounts: Accounts, *, write: bool) -> WebhookOut:
    """The subscription, if this account may see it, or with ``write`` manage it.

    One of a project or organisation the caller may not see answers as one
    that does not exist: an id must not tell their names.
    """
    found = webhooks.get_webhook(webhook_id)
    try:
        _require(accounts, found, user_id, write=False)
    except (NotFound, AuthorizationFailed):
        raise NotFound("Webhook not found", webhook_id=webhook_id) from None
    if write:
        _require(accounts, found, user_id, write=True)
        return found
    return _shown(accounts, [found], user_id)[0]


def subscriptions(
    accounts: Accounts, user_id: int, *, project: str | None, org: str | None
) -> list[WebhookOut]:
    """The subscriptions of a project, of an organisation, or of all this account may see."""
    if project is not None:
        project_id, _org_id, _slug = _project(accounts, project, user_id, write=False)
        return _shown(accounts, webhooks.list_webhooks(project_id=project_id), user_id)
    admin = may_administer(user_id)
    if org is not None:
        org_id = organisation_id(accounts, org, user_id, administer=False)
        visible = None if admin else _visible_projects(accounts, user_id)
        found = webhooks.list_webhooks(org_id=org_id, visible_projects=visible)
        return _shown(accounts, found, user_id)
    _no_project_limit()
    if admin:
        return _shown(accounts, webhooks.list_webhooks(), user_id)
    visible = _visible_projects(accounts, user_id)
    merged: dict[int, WebhookOut] = {}
    for organisation, _role in accounts.organisations_for(user_id):
        for item in webhooks.list_webhooks(org_id=organisation.org_id, visible_projects=visible):
            merged[item.id] = item
    newest_first = sorted(merged.values(), key=lambda item: item.id, reverse=True)
    return _shown(accounts, newest_first, user_id)


def _deliveries(
    accounts: Accounts,
    user_id: int,
    *,
    webhook_id: int | None,
    project: str | None,
    org: str | None,
    status: DeliveryStatus | None,
    limit: int,
) -> list[WebhookDelivery]:
    if webhook_id is not None:
        accessible(webhook_id, user_id, accounts, write=False)
        return webhooks.list_deliveries(webhook_id=webhook_id, status=status, limit=limit)
    if project is not None:
        project_id, _org_id, _slug = _project(accounts, project, user_id, write=False)
        return webhooks.list_deliveries(project_id=project_id, status=status, limit=limit)
    admin = may_administer(user_id)
    if org is not None:
        org_id = organisation_id(accounts, org, user_id, administer=False)
        visible = None if admin else _visible_projects(accounts, user_id)
        return webhooks.list_deliveries(org_id=org_id, visible_projects=visible, status=status, limit=limit)
    _no_project_limit()
    if admin:
        return webhooks.list_deliveries(status=status, limit=limit)
    visible = _visible_projects(accounts, user_id)
    merged: dict[int, WebhookDelivery] = {}
    for organisation, _role in accounts.organisations_for(user_id):
        for delivery in webhooks.list_deliveries(
            org_id=organisation.org_id, visible_projects=visible, status=status, limit=limit
        ):
            merged[delivery.id] = delivery
    return sorted(merged.values(), key=lambda item: (item.created_at, item.id), reverse=True)[:limit]


def delivery_log(
    accounts: Accounts,
    user_id: int,
    *,
    webhook_id: int | None = None,
    project: str | None = None,
    org: str | None = None,
    status: DeliveryStatus | None,
    limit: int,
) -> list[WebhookDelivery]:
    """Deliveries of one subscription, a project, an organisation, or all this account may see."""
    found = _deliveries(
        accounts, user_id, webhook_id=webhook_id, project=project, org=org, status=status, limit=limit
    )
    return _shown_deliveries(accounts, found, user_id)


# ------------------------------------------------------------------ catalogue
@router.get(
    "/webhooks/events",
    response_model=WebhookEvents,
    summary="The events a webhook can subscribe to",
)
async def list_webhook_events(user: CurrentUser) -> WebhookEvents:
    """The documented event names; a subscription may name them, or a glob such as
    ``annotations.*`` or ``*`` for every one of them."""
    return WebhookEvents(events=list(webhooks.EVENTS))


# ------------------------------------------------------------------ subscriptions
@router.get("/webhooks", response_model=list[WebhookOut], summary="List webhook subscriptions")
async def list_webhooks(
    user: CurrentUser,
    accounts: Accounts,
    project: str | None = Query(default=None, description="Only this project's subscriptions."),
    org: str | None = Query(default=None, description="Only this organisation's subscriptions."),
) -> list[WebhookOut]:
    return subscriptions(accounts, user.id, project=project, org=org)


def owner_of(body: WebhookCreate, user: User, accounts: Accounts) -> tuple[int, int | None]:
    """The organisation and project a new subscription belongs to, if this account may add it there."""
    if body.project is not None:
        project_id, org_id, org_slug = _project(accounts, body.project, user.id, write=True)
        if body.org is not None and body.org != org_slug:
            raise ValidationFailed(
                "The project belongs to another organisation", project=body.project, org=body.org
            )
    else:
        _no_project_limit()
        require_scope("admin")
        if body.org is not None:
            org_id = organisation_id(accounts, body.org, user.id, administer=True)
        else:
            personal = accounts.personal_organisation(user.id, user.username)
            org_id = personal.org_id
            role = accounts.role_in(org_id, user.id)
            if not may_administer(user.id) and (role is None or not role.can_administer):
                raise AuthorizationFailed("Only an owner can create organisation webhooks")
        project_id = None
    return org_id, project_id


@router.post(
    "/webhooks",
    response_model=WebhookCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create a webhook subscription",
)
def create_webhook(body: WebhookCreate, user: CurrentUser, accounts: Accounts) -> WebhookCreated:
    """Project-scoped when ``project`` is given, else organisation-scoped (``org``, or the
    caller's personal workspace). The answer carries the signing ``secret`` once."""
    org_id, project_id = owner_of(body, user, accounts)
    return webhooks.create_webhook(
        org_id=org_id,
        project_id=project_id,
        name=body.name,
        url=body.url,
        events=body.events,
        enabled=body.enabled,
    )


@router.get("/webhooks/{webhook_id}", response_model=WebhookOut, summary="One webhook subscription")
async def get_webhook(webhook_id: int, user: CurrentUser, accounts: Accounts) -> WebhookOut:
    return accessible(webhook_id, user.id, accounts, write=False)


@router.patch("/webhooks/{webhook_id}", response_model=WebhookOut, summary="Change a webhook subscription")
def update_webhook(webhook_id: int, body: WebhookUpdate, user: CurrentUser, accounts: Accounts) -> WebhookOut:
    accessible(webhook_id, user.id, accounts, write=True)
    return webhooks.update_webhook(webhook_id, body)


@router.post(
    "/webhooks/{webhook_id}/secret",
    response_model=WebhookCreated,
    summary="Replace a webhook's signing secret",
)
def rotate_webhook_secret(webhook_id: int, user: CurrentUser, accounts: Accounts) -> WebhookCreated:
    """For a secret that was lost or leaked. The new one is in this answer and nowhere else;
    the old one stops signing at once."""
    accessible(webhook_id, user.id, accounts, write=True)
    return webhooks.rotate_secret(webhook_id)


@router.delete(
    "/webhooks/{webhook_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a webhook subscription and its delivery log",
)
def delete_webhook(webhook_id: int, user: CurrentUser, accounts: Accounts) -> Response:
    accessible(webhook_id, user.id, accounts, write=True)
    webhooks.delete_webhook(webhook_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/webhooks/{webhook_id}/test",
    response_model=WebhookDelivery,
    summary="Send a test delivery",
)
def send_test(webhook_id: int, user: CurrentUser, accounts: Accounts) -> WebhookDelivery:
    """POSTs a synthetic ``webhook.test`` event once, synchronously, and returns its log row."""
    accessible(webhook_id, user.id, accounts, write=True)
    return webhooks.send_test(webhook_id)


# ------------------------------------------------------------------ deliveries
@router.get(
    "/webhooks/{webhook_id}/deliveries",
    response_model=list[WebhookDelivery],
    summary="A subscription's delivery log, newest first",
)
async def list_webhook_deliveries(
    webhook_id: int,
    user: CurrentUser,
    accounts: Accounts,
    status_filter: DeliveryStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=1000),
) -> list[WebhookDelivery]:
    return delivery_log(accounts, user.id, webhook_id=webhook_id, status=status_filter, limit=limit)


@router.post(
    "/webhooks/{webhook_id}/deliveries/{delivery_id}/redeliver",
    response_model=WebhookDelivery,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Deliver a past event again",
)
def redeliver(webhook_id: int, delivery_id: int, user: CurrentUser, accounts: Accounts) -> WebhookDelivery:
    """Creates a new delivery with the same payload and schedules it."""
    accessible(webhook_id, user.id, accounts, write=True)
    return webhooks.redeliver(webhook_id, delivery_id)


@router.get("/deliveries", response_model=list[WebhookDelivery], summary="Delivery log across subscriptions")
async def list_deliveries(
    user: CurrentUser,
    accounts: Accounts,
    webhook_id: int | None = Query(default=None, description="Only this subscription's deliveries."),
    project: str | None = Query(default=None, description="Only subscriptions of this project."),
    org: str | None = Query(default=None, description="Only subscriptions of this organisation."),
    status_filter: DeliveryStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=1000),
) -> list[WebhookDelivery]:
    return delivery_log(
        accounts,
        user.id,
        webhook_id=webhook_id,
        project=project,
        org=org,
        status=status_filter,
        limit=limit,
    )
