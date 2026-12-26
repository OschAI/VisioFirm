"""Webhook tools for agents: subscriptions, the event catalogue, the delivery log and changes to them.

A change goes through the services that the API uses, with their permissions and their
checks of where a webhook may point, and shows what it would do until it is
confirmed. No answer carries a signing secret: a person who needs it makes a
new one (``POST /webhooks/{id}/secret``, ``visiofirm webhooks secret``).
"""

from __future__ import annotations

from typing import get_args

from visiofirm.agent.switch import require_enabled
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import PROJECT, parameters
from visiofirm.db import webhook_deliveries
from visiofirm.db.organisations import get_organisation_store
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas.webhooks import DeliveryStatus, WebhookCreate, WebhookOut, WebhookUpdate
from visiofirm.services.webhooks import access, catalogue, endpoints, queueing

STATUSES: tuple[DeliveryStatus, ...] = get_args(DeliveryStatus)

ORG = {"type": "string", "description": "Workspace slug, instead of a project: its own and its projects'."}
WEBHOOK_ID = {"type": "integer", "minimum": 1, "description": "Webhook id, as list_webhooks returns it."}
URL = {"type": "string", "description": "The http(s) address VisioFirm POSTs each signed event to."}
EVENTS = {
    "type": "array",
    "items": {"type": "string"},
    "description": "Event names or globs such as annotations.*, from list_webhooks; every event when omitted.",
}
NO_SECRET = (
    "Agents are not shown the signing secret. A person who needs it to check signatures runs "
    "'visiofirm webhooks secret <id>', which replaces it and prints the new one."
)


def _scope(ctx: ToolContext, args: Arguments) -> tuple[str | None, str | None]:
    """The project's folder or the workspace's slug a call is about, once agents are known to be let in."""
    if args.maybe_text("org"):
        if args.maybe_text("project"):
            raise ValidationFailed("Name a project or an org, not both")
        slug = args.text("org")
        require_enabled(access.organisation_id(get_organisation_store(), slug, ctx.user.id, administer=False))
        return None, slug
    return ctx.project(args.only("project")).folder, None


def list_webhooks(ctx: ToolContext, args: Arguments) -> ToolResult:
    project, org = _scope(ctx, args)
    found = access.subscriptions(get_organisation_store(), ctx.user.id, project=project, org=org)
    return ToolResult(
        data={
            "webhooks": [_shown(item) for item in found],
            "events": list(catalogue.EVENTS),
        }
    )


def list_webhook_deliveries(ctx: ToolContext, args: Arguments) -> ToolResult:
    said = args.maybe_text("status")
    status = next((known for known in STATUSES if known == said), None)
    if said is not None and status is None:
        raise ValidationFailed("status must be pending, success or failed", status=said, known=list(STATUSES))
    webhook_id = args.maybe_integer("webhook_id")
    project: str | None = None
    org: str | None = None
    if webhook_id is None or args.maybe_text("project") or args.maybe_text("org"):
        project, org = _scope(ctx, args)
    if webhook_id is not None:
        subscription = access.accessible(webhook_id, ctx.user.id, get_organisation_store(), write=False)
        if project is None and org is None:  # its id says where it belongs
            require_enabled(get_organisation_store().organisation_by_slug(subscription.org).org_id)
        elif (subscription.org != org) if project is None else (subscription.project != project):
            raise NotFound("Webhook not found", webhook_id=webhook_id)
    found = access.delivery_log(
        get_organisation_store(),
        ctx.user.id,
        webhook_id=webhook_id,
        project=project,
        org=org,
        status=status,
        limit=(args.maybe_integer("limit") or 50),
    )
    return ToolResult(data={"deliveries": [item.model_dump(mode="json") for item in found]})


def _shown(found: WebhookOut) -> JSON:
    """A subscription for an agent, which has no use for a token its address carries."""
    return {
        **found.model_dump(mode="json", exclude={"secret"}),
        "url": endpoints.shown_url(found.url),
    }


def _managed(ctx: ToolContext, args: Arguments) -> WebhookOut:
    """The subscription a change is about, if the caller may manage it and its workspace lets agents in."""
    found = access.accessible(args.integer("webhook_id"), ctx.user.id, get_organisation_store(), write=True)
    require_enabled(get_organisation_store().organisation_by_slug(found.org).org_id)
    return found


def create_webhook(ctx: ToolContext, args: Arguments) -> ToolResult:
    project, org = _scope(ctx, args)
    given = args.only("url", "events", "name", "enabled")
    body = WebhookCreate.model_validate({"project": project, "org": org, **given})

    def preview() -> JSON:
        access.owner_of(body, ctx.user, get_organisation_store())
        return {
            "would_create": {
                **body.model_dump(exclude_none=True),
                "url": endpoints.validate_url(body.url),
                "events": catalogue.validate_events(body.events),
            }
        }

    def act() -> JSON:
        org_id, project_id = access.owner_of(body, ctx.user, get_organisation_store())
        made = endpoints.create_webhook(body, org_id=org_id, project_id=project_id)
        return {**_shown(made), "note": NO_SECRET}

    return confirm(args, preview, act, "send events to an outside address")


def update_webhook(ctx: ToolContext, args: Arguments) -> ToolResult:
    current = _managed(ctx, args)
    body = WebhookUpdate.model_validate(args.only("url", "events", "name", "enabled"))
    if not body.model_fields_set:
        raise ValidationFailed("Give url, events, name or enabled to change")

    def preview() -> JSON:
        changes = body.model_dump(exclude_unset=True)
        if body.url is not None:
            changes["url"] = endpoints.validate_url(body.url)
        if body.events is not None:
            changes["events"] = catalogue.validate_events(body.events)
        return {"webhook": _shown(current), "would_change": changes}

    return confirm(
        args,
        preview,
        lambda: _shown(endpoints.update_webhook(current.id, body)),
        "change a webhook",
    )


def delete_webhook(ctx: ToolContext, args: Arguments) -> ToolResult:
    current = _managed(ctx, args)

    def act() -> JSON:
        endpoints.delete_webhook(current.id)
        return {"deleted_webhook": current.id}

    return confirm(
        args,
        lambda: {"would_delete": _shown(current)},
        act,
        "delete a webhook and its delivery log",
    )


def send_webhook(ctx: ToolContext, args: Arguments) -> ToolResult:
    current = _managed(ctx, args)
    delivery_id = args.maybe_integer("delivery_id")

    def preview() -> JSON:
        endpoints.validate_url(current.url)
        what = "a webhook.test event"
        if delivery_id is not None:
            past = webhook_deliveries.sent(current.id, delivery_id)
            what = f"delivery {delivery_id} ({past.event}) again"
        return {"would_send": what, "to": endpoints.shown_url(current.url)}

    def act() -> JSON:
        sent = (
            queueing.send_test(current.id)
            if delivery_id is None
            else queueing.redeliver(current.id, delivery_id)
        )
        return sent.model_dump(mode="json")

    return confirm(args, preview, act, "POST to a webhook's address", rehearsed=False)


TOOLS: list[Tool] = [
    Tool(
        "list_webhooks",
        "A project's or workspace's webhook subscriptions (where events are POSTed, which events, enabled or not, "
        "last delivery result) and the documented event names a subscription can use. A project's list has its "
        "workspace's too (scope org).",
        parameters(project=PROJECT, org=ORG),
        list_webhooks,
    ),
    Tool(
        "list_webhook_deliveries",
        "The delivery log of a project's or workspace's webhooks, newest first: event, status, attempts, response "
        "status and an excerpt, error, latency and when it is next retried.",
        parameters(
            project=PROJECT,
            org=ORG,
            webhook_id={
                "type": "integer",
                "minimum": 1,
                "description": "Only this subscription's deliveries; needs no project or org.",
            },
            status={"type": "string", "enum": list(STATUSES)},
            limit={"type": "integer", "minimum": 1, "maximum": 500},
        ),
        list_webhook_deliveries,
    ),
    Tool(
        "create_webhook",
        "Subscribe an http(s) address to a project's or workspace's events. Needs the editor role on the "
        "project, or an owner of the workspace. The signing secret is never shown to you.",
        parameters(
            ["url"],
            project=PROJECT,
            org=ORG,
            url=URL,
            events=EVENTS,
            name={"type": "string", "description": "A label for the subscription."},
            enabled={"type": "boolean", "default": True},
        ),
        create_webhook,
        scope="write",
        destructive=True,
    ),
    Tool(
        "update_webhook",
        "Change a webhook's address, events or name, or turn it off and on (enabled).",
        parameters(
            ["webhook_id"],
            webhook_id=WEBHOOK_ID,
            url=URL,
            events={**EVENTS, "description": "The events it receives from now on, replacing its list."},
            name={"type": "string"},
            enabled={"type": "boolean"},
        ),
        update_webhook,
        scope="write",
        destructive=True,
    ),
    Tool(
        "delete_webhook",
        "Delete a webhook and its delivery log.",
        parameters(["webhook_id"], webhook_id=WEBHOOK_ID),
        delete_webhook,
        scope="write",
        destructive=True,
    ),
    Tool(
        "send_webhook",
        "POST a test event to a webhook's address now and return what it answered; with delivery_id, deliver "
        "that past event again instead (list_webhook_deliveries has the result).",
        parameters(
            ["webhook_id"],
            webhook_id=WEBHOOK_ID,
            delivery_id={"type": "integer", "minimum": 1, "description": "A delivery to send again."},
        ),
        send_webhook,
        scope="write",
        destructive=True,
    ),
]
