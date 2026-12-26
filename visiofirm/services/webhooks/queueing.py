"""What happens becomes deliveries, one for each webhook that asked for it."""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Mapping
from contextlib import suppress
from datetime import UTC, datetime, timedelta

from visiofirm import events
from visiofirm.db import projects, webhook_deliveries, webhooks
from visiofirm.db.engine import after_commit, atomic
from visiofirm.db.tables import _now
from visiofirm.errors import NotFound
from visiofirm.schemas.webhooks import WebhookDelivery
from visiofirm.services.webhooks import dispatching
from visiofirm.services.webhooks.attempting import claim, make
from visiofirm.services.webhooks.catalogue import EVENT_SET, event_matches
from visiofirm.services.webhooks.endpoints import shown_url

TEST_EVENT = "webhook.test"
SAVED = "annotations.saved"
# An editor saves a draft after each edit: those of one image or video in this time are told as one, the last.
DRAFTS_TOLD_AFTER = timedelta(seconds=30)


def event_payload(event: events.Event) -> dict[str, object]:
    """The JSON document POSTed to receivers.

    They get one of the drafts that go on from each other, the last, so ``goes_on`` would say nothing to them.
    """
    folder = None if event.project_id is None else projects.folder_of(event.project_id)
    return {
        "id": secrets.token_hex(16),
        "event": event.action,
        "timestamp": event.ts.astimezone(UTC).isoformat(),
        "project_id": event.project_id,
        "project": folder or event.details.get("project_folder"),
        "org_id": event.org_id,
        "target": event.target,
        "actor": {
            "user_id": event.user_id,
            "kind": event.actor,
            "session_id": event.session_id,
            "ip": event.ip,
            "channel": event.channel,
        },
        "data": {key: value for key, value in event.details.items() if key != "goes_on"},
    }


def _body(payload: Mapping[str, object]) -> str:
    return json.dumps(payload, separators=(",", ":"), default=str)


def _queue(webhook_id: int, event_name: str, payload: Mapping[str, object]) -> int:
    event_id = str(payload["id"])
    return webhook_deliveries.queue(webhook_id, event=event_name, event_id=event_id, payload=_body(payload))


def queue_delivery(webhook_id: int, event_name: str, payload: Mapping[str, object]) -> int:
    """Have ``payload``, as :func:`event_payload` makes it, sent to one webhook, signed, retried and
    logged as any other, once the caller's changes are saved; the delivery's id. For plugins too."""
    made = _queue(webhook_id, event_name, payload)
    after_commit(dispatching.wake)
    return made


def _queue_saved(webhook_id: int, event: events.Event, payload: Mapping[str, object]) -> list[int]:
    """A draft waits for the ones after it, and what is saved for good is told in its place. The new delivery's id.

    Those of one target know each other by how their event ids begin.
    """
    kin = hashlib.sha256(f"{event.project_id}/{event.target}".encode()).hexdigest()[:16]
    if event.details.get("reviewed") is not False:
        webhook_deliveries.drop_put_off(webhook_id, kin)
        return [queue_delivery(webhook_id, event.action, payload)]
    event_id = kin + secrets.token_hex(8)
    body = _body({**payload, "id": event_id})
    if webhook_deliveries.replace_put_off(webhook_id, kin, event_id=event_id, payload=body):
        return []
    made = webhook_deliveries.queue(
        webhook_id, event=event.action, event_id=event_id, payload=body, not_before=_now() + DRAFTS_TOLD_AFTER
    )
    after_commit(dispatching.wake)
    return [made]


def on_event(event: events.Event) -> list[int]:
    """Create a delivery for every enabled webhook that asks for it, to be sent at once, or a draft's soon; their ids."""
    if event.action not in EVENT_SET or event.org_id is None:
        return []
    listening = webhooks.listening(event.org_id, event.project_id)
    targets = [webhook_id for webhook_id, asked in listening if event_matches(event.action, asked)]
    payload = event_payload(event) if targets else {}
    queued = []
    for webhook_id in targets:
        with suppress(NotFound):  # deleted since it was asked
            if event.action == SAVED:
                queued.extend(_queue_saved(webhook_id, event, payload))
            else:
                queued.append(queue_delivery(webhook_id, event.action, payload))
    return queued


def send_test(webhook_id: int) -> WebhookDelivery:
    """Deliver a synthetic ``webhook.test`` event once, synchronously, and return the log row."""
    webhook = webhooks.get(webhook_id)
    payload = {
        "id": secrets.token_hex(16),
        "event": TEST_EVENT,
        "timestamp": datetime.now(UTC).isoformat(),
        "project_id": webhook.project_id,
        "project": webhook.project,
        "org_id": webhook.org_id,
        "target": None,
        "actor": {"user_id": None, "kind": "system", "session_id": None, "ip": None, "channel": "test"},
        "data": {
            "message": "Test delivery from VisioFirm",
            "webhook": webhook.name or shown_url(webhook.url),
        },
    }
    with atomic():  # claimed before anyone else can see it
        attempt = claim(_queue(webhook_id, TEST_EVENT, payload))
    if attempt is None:
        raise NotFound("Webhook not found", webhook_id=webhook_id)
    make(attempt, limit=1)
    return webhook_deliveries.get(attempt.delivery_id)


def redeliver(webhook_id: int, delivery_id: int) -> WebhookDelivery:
    """Deliver a past event again, keeping its payload and id, as a new delivery."""
    old = webhook_deliveries.sent(webhook_id, delivery_id)
    again = webhook_deliveries.queue(webhook_id, event=old.event, event_id=old.event_id, payload=old.payload)
    after_commit(dispatching.wake)
    return webhook_deliveries.get(again)
