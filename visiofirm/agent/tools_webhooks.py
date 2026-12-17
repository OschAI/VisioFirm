"""Webhook tools for agents: subscriptions, the event catalogue, the delivery log and changes to them.

A change goes through the API's own functions, with their permissions and their
checks of where a webhook may point, and shows what it would do until it is
confirmed. No answer carries a signing secret: a person who needs it makes a
new one (``POST /webhooks/{id}/secret``, ``visiofirm webhooks secret``).
"""

from __future__ import annotations

from typing import get_args

from visiofirm.agent.switch import require_enabled
from visiofirm.agent.tools import JSON, PROJECT, Tool, ToolContext, ToolResult, _confirm, _obj
from visiofirm.db.accounts import get_account_store
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas_webhooks import DeliveryStatus, WebhookCreate, WebhookOut, WebhookUpdate
from visiofirm.services import webhooks

ORG = {"type": "string", "description": "Organisation slug, instead of a project: its own and its projects'."}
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


def _scope(ctx: ToolContext, args: JSON) -> tuple[str | None, str | None]:
    """The project's folder or the organisation's slug a call is about, once agents are known to be let in."""
    from visiofirm.api.v1.webhooks import organisation_id

    if args.get("org"):
        if args.get("project"):
            raise ValidationFailed("Name a project or an org, not both")
        slug = str(args["org"])
        require_enabled(organisation_id(get_account_store(), slug, ctx.user.id, administer=False))
        return None, slug
    return ctx.project({"project": args.get("project")}).folder, None


def list_webhooks(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1.webhooks import subscriptions

    project, org = _scope(ctx, args)
    found = subscriptions(get_account_store(), ctx.user.id, project=project, org=org)
    return ToolResult(
        data={
            "webhooks": [_shown(item) for item in found],
            "events": list(webhooks.EVENTS),
        }
    )


def list_webhook_deliveries(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1.webhooks import accessible, delivery_log

    status = args.get("status")
    if status is not None and status not in get_args(DeliveryStatus):
        raise ValidationFailed(
            "status must be pending, success or failed", status=status, known=list(get_args(DeliveryStatus))
        )
    webhook_id = int(args["webhook_id"]) if args.get("webhook_id") is not None else None
    project: str | None = None
    org: str | None = None
    if webhook_id is None or args.get("project") or args.get("org"):
        project, org = _scope(ctx, args)
    if webhook_id is not None:
        subscription = accessible(webhook_id, ctx.user.id, get_account_store(), write=False)
        if project is None and org is None:  # its id says where it belongs
            require_enabled(get_account_store().organisation_by_slug(subscription.org).org_id)
        elif (subscription.org != org) if project is None else (subscription.project != project):
            raise NotFound("Webhook not found", webhook_id=webhook_id)
    found = delivery_log(
        get_account_store(),
        ctx.user.id,
        webhook_id=webhook_id,
        project=project,
        org=org,
        status=status,
        limit=int(args.get("limit") or 50),
    )
    return ToolResult(data={"deliveries": [item.model_dump(mode="json") for item in found]})


def _shown(found: WebhookOut) -> JSON:
    """A subscription for an agent, which has no use for a token its address carries."""
    return {
        **found.model_dump(mode="json", exclude={"secret"}),
        "url": webhooks.shown_url(found.url),
    }


def _managed(ctx: ToolContext, args: JSON) -> WebhookOut:
    """The subscription a change is about, if the caller may manage it and its organisation lets agents in."""
    from visiofirm.api.v1.webhooks import accessible

    found = accessible(int(args["webhook_id"]), ctx.user.id, get_account_store(), write=True)
    require_enabled(get_account_store().organisation_by_slug(found.org).org_id)
    return found


def create_webhook(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1 import webhooks as api

    project, org = _scope(ctx, args)
    given = {k: args[k] for k in ("url", "events", "name", "enabled") if k in args}
    body = WebhookCreate(project=project, org=org, **given)

    def preview() -> JSON:
        api.owner_of(body, ctx.user, get_account_store())
        return {
            "would_create": {
                **body.model_dump(exclude_none=True),
                "url": webhooks.validate_url(body.url),
                "events": webhooks.validate_events(body.events),
            }
        }

    def act() -> JSON:
        made = api.create_webhook(body, ctx.user, get_account_store())
        return {**_shown(made), "note": NO_SECRET}

    return _confirm(args, preview, act, "send events to an outside address")


def update_webhook(ctx: ToolContext, args: JSON) -> ToolResult:
    current = _managed(ctx, args)
    body = WebhookUpdate.model_validate(
        {k: args[k] for k in ("url", "events", "name", "enabled") if k in args}
    )
    if not body.model_fields_set:
        raise ValidationFailed("Give url, events, name or enabled to change")

    def preview() -> JSON:
        changes = body.model_dump(exclude_unset=True)
        if body.url is not None:
            changes["url"] = webhooks.validate_url(body.url)
        if body.events is not None:
            changes["events"] = webhooks.validate_events(body.events)
        return {"webhook": _shown(current), "would_change": changes}

    return _confirm(
        args,
        preview,
        lambda: _shown(webhooks.update_webhook(current.id, body)),
        "change a webhook",
    )


def delete_webhook(ctx: ToolContext, args: JSON) -> ToolResult:
    current = _managed(ctx, args)

    def act() -> JSON:
        webhooks.delete_webhook(current.id)
        return {"deleted_webhook": current.id}

    return _confirm(
        args,
        lambda: {"would_delete": _shown(current)},
        act,
        "delete a webhook and its delivery log",
    )


def send_webhook(ctx: ToolContext, args: JSON) -> ToolResult:
    current = _managed(ctx, args)
    delivery_id = int(args["delivery_id"]) if args.get("delivery_id") is not None else None

    def preview() -> JSON:
        webhooks.validate_url(current.url)
        what = "a webhook.test event"
        if delivery_id is not None:
            past = webhooks.past_delivery(current.id, delivery_id)
            what = f"delivery {delivery_id} ({past['event']}) again"
        return {"would_send": what, "to": webhooks.shown_url(current.url)}

    def act() -> JSON:
        sent = (
            webhooks.send_test(current.id)
            if delivery_id is None
            else webhooks.redeliver(current.id, delivery_id)
        )
        return sent.model_dump(mode="json")

    return _confirm(args, preview, act, "POST to a webhook's address", rehearsed=False)


WEBHOOK_TOOLS: list[Tool] = [
    Tool(
        "list_webhooks",
        "A project's or organisation's webhook subscriptions (where events are POSTed, which events, enabled or not, "
        "last delivery result) and the documented event names a subscription can use.",
        _obj(project=PROJECT, org=ORG),
        list_webhooks,
    ),
    Tool(
        "list_webhook_deliveries",
        "The delivery log of a project's or organisation's webhooks, newest first: event, status, attempts, response "
        "status and an excerpt, error, latency and when it is next retried.",
        _obj(
            project=PROJECT,
            org=ORG,
            webhook_id={
                "type": "integer",
                "minimum": 1,
                "description": "Only this subscription's deliveries; needs no project or org.",
            },
            status={"type": "string", "enum": list(get_args(DeliveryStatus))},
            limit={"type": "integer", "minimum": 1, "maximum": 500},
        ),
        list_webhook_deliveries,
    ),
    Tool(
        "create_webhook",
        "Subscribe an http(s) address to a project's or organisation's events. Needs the editor role on the "
        "project, or an owner of the organisation. The signing secret is never shown to you.",
        _obj(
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
        _obj(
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
        _obj(["webhook_id"], webhook_id=WEBHOOK_ID),
        delete_webhook,
        scope="write",
        destructive=True,
    ),
    Tool(
        "send_webhook",
        "POST a test event to a webhook's address now and return what it answered; with delivery_id, deliver "
        "that past event again instead (list_webhook_deliveries has the result).",
        _obj(
            ["webhook_id"],
            webhook_id=WEBHOOK_ID,
            delivery_id={"type": "integer", "minimum": 1, "description": "A delivery to send again."},
        ),
        send_webhook,
        scope="write",
        destructive=True,
    ),
]
