"""Who is told of what: the webhooks of a project, or of an organisation and all of its projects."""

from __future__ import annotations

from urllib.parse import SplitResult, urlsplit, urlunsplit

from visiofirm.accounts import administrators
from visiofirm.core import netguard
from visiofirm.core.addresses import shown
from visiofirm.db import webhooks
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.webhooks import WebhookCreate, WebhookCreated, WebhookOut, WebhookUpdate
from visiofirm.services.webhooks.catalogue import validate_events
from visiofirm.services.webhooks.signing import new_secret


def validate_url(url: str) -> str:
    """An http(s) URL a webhook may POST to, without credentials or link-local targets.

    Loopback and private-network receivers are allowed: VisioFirm is local-first
    and self-hosted receivers commonly live on localhost. Cloud metadata and
    other link-local, multicast or reserved addresses are refused, however they
    are spelled and also when a name resolves to one, and so is a private address where
    the name led elsewhere when it was saved. Each attempt at a delivery
    checks again, connects to the address it checked, and follows no redirects.
    """
    cleaned = url.strip()
    if not cleaned or len(cleaned) > 1000:
        raise ValidationFailed("A webhook URL is 1 to 1000 characters", url=shown(cleaned)[:120])
    if any(char.isspace() or ord(char) < 32 for char in cleaned):
        raise ValidationFailed("A webhook URL must not contain whitespace or control characters")
    try:
        parsed = urlsplit(cleaned)
    except ValueError:  # brackets with no IPv6 address in them
        raise ValidationFailed("A webhook URL needs a host", url=shown(cleaned)[:120]) from None
    _require_plain_address(parsed, cleaned)
    if netguard.refused(cleaned):
        raise ValidationFailed("That address is not allowed as a webhook target", host=parsed.hostname)
    return cleaned


def _require_plain_address(parsed: SplitResult, url: str) -> None:
    if parsed.scheme not in ("http", "https"):
        raise ValidationFailed("A webhook URL must use http or https", url=shown(url)[:120])
    if not parsed.hostname:
        raise ValidationFailed("A webhook URL needs a host", url=shown(url)[:120])
    if parsed.username is not None or parsed.password is not None:
        raise ValidationFailed("Put credentials in a header, not in the webhook URL")
    try:
        valid = parsed.port != 0
    except ValueError:  # no number, or above 65535
        valid = False
    if not valid:
        raise ValidationFailed("Invalid port in the webhook URL")


def shown_url(url: str) -> str:
    """The scheme and host alone: chat services put the receiver's token in the path, others in the query."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], "", "", ""))


def _out(found: webhooks.Webhook) -> WebhookOut:
    return WebhookOut(
        id=found.id,
        name=found.name,
        url=found.url,
        events=found.events,
        enabled=found.enabled,
        scope="org" if found.project_id is None else "project",
        project=found.project,
        org=found.org,
        created_at=found.created_at,
        last_status=found.last_status,
        last_delivery_at=found.last_delivery_at,
    )


def get_webhook(webhook_id: int) -> WebhookOut:
    return _out(webhooks.get(webhook_id))


def list_webhooks(reach: webhooks.Reach) -> list[WebhookOut]:
    """The newest first."""
    return [_out(found) for found in webhooks.within(reach)]


def create_webhook(body: WebhookCreate, *, org_id: int, project_id: int | None) -> WebhookCreated:
    url = validate_url(body.url)
    events = validate_events(body.events)
    secret, sealed = new_secret()
    made = webhooks.NewWebhook(
        org_id=org_id,
        project_id=project_id,
        name=body.name.strip(),
        url=url,
        inside=administrators.may_lead_inside(url),
        events=events,
        secret=sealed,
        enabled=body.enabled,
    )
    created = get_webhook(webhooks.add(made))
    return WebhookCreated(**created.model_dump(), secret=secret)


def update_webhook(webhook_id: int, body: WebhookUpdate) -> WebhookOut:
    webhooks.get(webhook_id)
    values: dict[str, object] = {}
    if body.url is not None:
        url = validate_url(body.url)
        values |= {"url": url, "inside": administrators.may_lead_inside(url)}
    if body.events is not None:
        values["events"] = webhooks.kept_events(validate_events(body.events))
    if body.name is not None:
        values["name"] = body.name.strip()
    if body.enabled is not None:
        values["enabled"] = body.enabled
    if values:
        webhooks.change(webhook_id, values)
    return get_webhook(webhook_id)


def rotate_secret(webhook_id: int) -> WebhookCreated:
    """Replace the signing secret; deliveries from now on, retries included, are signed with the new one."""
    webhooks.get(webhook_id)
    secret, sealed = new_secret()
    webhooks.change(webhook_id, {"secret": sealed})
    return WebhookCreated(**get_webhook(webhook_id).model_dump(), secret=secret)


def delete_webhook(webhook_id: int) -> None:
    webhooks.get(webhook_id)
    webhooks.remove(webhook_id)
