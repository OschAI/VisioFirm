"""The deliveries of webhooks: a queue of what is to be sent, and a log of what was."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, delete, func, insert, or_, select, update
from sqlalchemy.engine import RowMapping

from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import _now, project, webhook, webhook_delivery
from visiofirm.db.webhooks import Reach
from visiofirm.errors import NotFound
from visiofirm.schemas.webhooks import DeliveryStatus, WebhookDelivery

# Rows written by earlier versions may hold a signature that the receiver repeated.
_SIGNATURE = re.compile(r"sha256=[0-9a-fA-F]{64}")


# -------------------------------------------------------------------- the log
def _delivery(row: RowMapping) -> WebhookDelivery:
    return WebhookDelivery(
        id=row["id"],
        webhook_id=row["webhook_id"],
        event=row["event"],
        event_id=row["event_id"],
        status=row["status"],
        attempts=row["attempts"],
        response_status=row["response_status"],
        response_excerpt=_SIGNATURE.sub("***", row["response_excerpt"] or "") or None,
        error=row["error"],
        duration_ms=row["duration_ms"],
        created_at=row["created_at"],
        completed_at=row["completed_at"],
        next_attempt_at=row["next_attempt_at"],
    )


def get(delivery_id: int) -> WebhookDelivery:
    with connection() as conn:
        asked = select(webhook_delivery).where(webhook_delivery.c.id == delivery_id)
        row = conn.execute(asked).mappings().first()
    if row is None:
        raise NotFound("Delivery not found", delivery_id=delivery_id)
    return _delivery(row)


def newest(reach: Reach, *, status: DeliveryStatus | None = None, limit: int) -> list[WebhookDelivery]:
    """The deliveries of those webhooks, the newest first, a thousand at most."""
    asked = select(webhook_delivery).order_by(
        webhook_delivery.c.created_at.desc(), webhook_delivery.c.id.desc()
    )
    conditions = reach.conditions()
    if conditions:
        joined = webhook_delivery.join(webhook, webhook.c.id == webhook_delivery.c.webhook_id)
        asked = asked.select_from(joined.outerjoin(project, project.c.id == webhook.c.project_id))
        asked = asked.where(*conditions)
    if status is not None:
        asked = asked.where(webhook_delivery.c.status == status)
    with connection() as conn:
        return [_delivery(row) for row in conn.execute(asked.limit(max(1, min(limit, 1000)))).mappings()]


@dataclass(frozen=True, slots=True)
class Sent:
    """What a delivery told, to be told again."""

    event: str
    event_id: str
    payload: str


def sent(webhook_id: int, delivery_id: int) -> Sent:
    """Of the webhook's own delivery of that id."""
    asked = select(webhook_delivery.c.event, webhook_delivery.c.event_id, webhook_delivery.c.payload).where(
        webhook_delivery.c.id == delivery_id, webhook_delivery.c.webhook_id == webhook_id
    )
    with connection() as conn:
        row = conn.execute(asked).one_or_none()
    if row is None:
        raise NotFound("Delivery not found", webhook_id=webhook_id, delivery_id=delivery_id)
    return Sent(row.event, row.event_id, row.payload)


# ------------------------------------------------------------------ the queue
# A webhook as whoever sends knows it: with when it was made, as SQLite gives a deleted one's id to the next.
Receiver = tuple[int, datetime]


@dataclass(frozen=True, slots=True)
class Attempt:
    """One attempt at a delivery, that this process alone may make."""

    delivery_id: int
    webhook_id: int
    event: str
    event_id: str
    payload: str
    number: int


@dataclass(frozen=True, slots=True)
class Target:
    url: str
    inside: bool | None
    secret: str  # sealed
    enabled: bool


def queue(
    webhook_id: int, *, event: str, event_id: str, payload: str, not_before: datetime | None = None
) -> int:
    """Its id. Refused when the webhook was deleted meanwhile; whoever deletes it now waits."""
    named = select(webhook.c.id).where(webhook.c.id == webhook_id)
    new = insert(webhook_delivery).values(
        webhook_id=webhook_id,
        event=event,
        event_id=event_id,
        payload=payload,
        status="pending",
        attempts=0,
        created_at=_now(),
        next_attempt_at=not_before,
    )
    with transaction() as conn:
        if conn.execute(named.with_for_update(read=True, key_share=True)).first() is None:
            raise NotFound("Webhook not found", webhook_id=webhook_id)
        made_id: int = conn.execute(new.returning(webhook_delivery.c.id)).scalar_one()
    return made_id


def _put_off(webhook_id: int, kin: str) -> tuple[ColumnElement[bool], ...]:
    """The webhook's deliveries whose event ids begin with ``kin``, never tried and not due yet."""
    of = webhook_delivery.c
    unsent = (of.status == "pending", of.attempts == 0, of.next_attempt_at > _now())
    return (of.webhook_id == webhook_id, of.event_id.startswith(kin), *unsent)


def replace_put_off(webhook_id: int, kin: str, *, event_id: str, payload: str) -> bool:
    """Have the one that waits tell this instead, when it falls due; False when none waits."""
    newer = update(webhook_delivery).where(*_put_off(webhook_id, kin))
    with transaction() as conn:
        return conn.execute(newer.values(event_id=event_id, payload=payload)).rowcount > 0


def drop_put_off(webhook_id: int, kin: str) -> None:
    with transaction() as conn:
        conn.execute(delete(webhook_delivery).where(*_put_off(webhook_id, kin)))


def _is_due(now: datetime) -> ColumnElement[bool]:
    return or_(webhook_delivery.c.next_attempt_at.is_(None), webhook_delivery.c.next_attempt_at <= now)


def due(now: datetime) -> list[tuple[int, Receiver]]:
    """The delivery each webhook has waited longest with, if one is due; the longest wait first."""
    due_at = func.coalesce(webhook_delivery.c.next_attempt_at, webhook_delivery.c.created_at)
    place = func.row_number().over(
        partition_by=webhook_delivery.c.webhook_id, order_by=(due_at, webhook_delivery.c.id)
    )
    waiting = (
        select(
            webhook_delivery.c.id,
            webhook_delivery.c.webhook_id,
            webhook.c.created_at,
            due_at.label("due_at"),
            place.label("place"),
        )
        .join(webhook, webhook.c.id == webhook_delivery.c.webhook_id)
        .where(webhook_delivery.c.status == "pending", _is_due(now))
        .subquery()
    )
    first = (
        select(waiting.c.id, waiting.c.webhook_id, waiting.c.created_at)
        .where(waiting.c.place == 1)
        .order_by(waiting.c.due_at, waiting.c.id)
    )
    with connection() as conn:
        return [(row.id, (row.webhook_id, row.created_at)) for row in conn.execute(first)]


def next_due(after: datetime) -> datetime | None:
    """When the next delivery that is put off falls due."""
    soonest = select(func.min(webhook_delivery.c.next_attempt_at)).where(
        webhook_delivery.c.status == "pending", webhook_delivery.c.next_attempt_at > after
    )
    with connection() as conn:
        found: datetime | None = conn.execute(soonest).scalar_one()
    return found


def claim(delivery_id: int, *, now: datetime, until: datetime) -> Attempt | None:
    """Take the delivery's next attempt, or None when it is not due: finished, put off or taken.

    ``until`` is when others may take it up again. One statement: of two processes the
    second finds the time moved on.
    """
    of = webhook_delivery.c
    taken = (
        update(webhook_delivery)
        .where(of.id == delivery_id, of.status == "pending", _is_due(now))
        .values(attempts=of.attempts + 1, next_attempt_at=until)
        .returning(of.id, of.webhook_id, of.event, of.event_id, of.payload, of.attempts)
    )
    with transaction() as conn:
        row = conn.execute(taken).one_or_none()
    return None if row is None else Attempt(*row)


def _still(attempt: Attempt) -> tuple[ColumnElement[bool], ...]:
    """The attempt's own row, while it is the latest one. SQLite gives a deleted delivery's id to the
    next, so the id alone may be another's: the event tells them apart."""
    return (
        webhook_delivery.c.id == attempt.delivery_id,
        webhook_delivery.c.event_id == attempt.event_id,
        webhook_delivery.c.status == "pending",
        webhook_delivery.c.attempts == attempt.number,
    )


def target(attempt: Attempt) -> Target | None:
    """Where the attempt goes; None when the webhook is deleted, its deliveries with it."""
    asked = (
        select(webhook.c.url, webhook.c.inside, webhook.c.secret, webhook.c.enabled)
        .join(webhook_delivery, webhook_delivery.c.webhook_id == webhook.c.id)
        .where(*_still(attempt))
    )
    with connection() as conn:
        row = conn.execute(asked).one_or_none()
    return None if row is None else Target(*row)


def record(attempt: Attempt, values: Mapping[str, object], label: str | None = None) -> None:
    """Store how the attempt ended, and as the webhook's last status when there is a ``label``.

    Nothing is stored when the delivery is gone or was taken up again since.
    """
    with transaction() as conn:
        stored = conn.execute(update(webhook_delivery).where(*_still(attempt)).values(**values))
        if stored.rowcount and label is not None:
            last = {"last_status": label[:120], "last_delivery_at": _now()}
            conn.execute(update(webhook).where(webhook.c.id == attempt.webhook_id).values(**last))
