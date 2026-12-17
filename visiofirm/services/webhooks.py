"""Webhooks: subscriptions to the event bus, signed deliveries, retries and a delivery log.

A subscription lives in ``webhook`` and is scoped to one project (``project_id``)
or to an organisation (``project_id`` is null). ``events.emit`` already raises
every action a subscription can name; :data:`EVENTS` is the curated, documented
list. Each matching event writes a ``webhook_delivery`` row carrying the JSON
payload. The :class:`_Dispatcher` sends what is due, on threads of its own: a
receiver that is down or slow takes no job worker. It POSTs the payload with
``X-VisioFirm-Signature: sha256=<hmac>`` (HMAC-SHA256 over the raw body with the
subscription's secret, sealed at rest with :mod:`visiofirm.secretbox`), puts a
5xx or a transport failure off with exponential backoff, and records the response
status, an excerpt, the error and the latency on the delivery row.

The rows are the queue. ``next_attempt_at`` says when one may be tried (null:
now), and trying it starts by moving that time ahead in one statement, so of
several processes only one makes an attempt. If that process dies, the row
falls due again once the time has passed.
"""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
from collections import Counter
from collections.abc import Collection, Mapping
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
from sqlalchemy import ColumnElement, delete, func, insert, or_, select, update
from sqlalchemy.exc import OperationalError

from visiofirm import events, netguard, secretbox
from visiofirm.db.engine import after_commit, atomic, connection, transaction
from visiofirm.db.tables import _now, as_utc, organisation, project, webhook, webhook_delivery
from visiofirm.errors import Conflict, DatabaseBusy, NotFound, ValidationFailed
from visiofirm.schemas import (
    DeliveryStatus,
    WebhookCreated,
    WebhookDelivery,
    WebhookOut,
    WebhookUpdate,
)

logger = logging.getLogger(__name__)

# The documented events a subscription may name (or match with a glob like
# ``annotations.*``). Keeping the list curated keeps ``*`` meaningful and lets
# the UI offer a picker.
EVENTS: tuple[str, ...] = (
    # Annotations and predictions
    "annotations.saved",
    "annotations.deleted",
    "annotations.relabelled",
    "annotation.updated",
    "annotation.deleted",
    "predictions.written",
    "predictions.accepted",
    "predictions.discarded",
    "flag.raised",
    "flag.resolved",
    # Items
    "images.added",
    "images.deleted",
    "image.assigned",
    "image.submitted",
    "image.accepted",
    "image.rejected",
    "image.skipped",
    # Comments and issues
    "comment.created",
    "comment.resolved",
    "comment.reopened",
    "issue.created",
    "issue.resolved",
    "issue.reopened",
    # Classes, tasks, schema, columns
    "class.schema_updated",
    "class.renamed",
    "class.merged",
    "class.deleted",
    "task.added",
    "task.updated",
    "task.archived",
    "task.removed",
    "schema.updated",
    "column.created",
    "column.updated",
    "column.deleted",
    "response.updated",
    "meta.updated",
    # Video tracks and OCR
    "track.created",
    "track.updated",
    "ocr.completed",
    # Projects and versions
    "project.archived",
    "project.unarchived",
    "project.visibility",
    "project.transferred",
    "project.deleted",
    "guide.updated",
    "commit.created",
    "branch.created",
    "branch.merged",
    "tag.created",
    "annotation_set.submitted",
    # Organisation
    "org.created",
    "org.logo_changed",
    "member.added",
    "member.role_changed",
    "member.removed",
    "invitation.created",
    "invitation.cancelled",
    "invitation.accepted",
)
EVENT_SET = frozenset(EVENTS)
PATTERN = re.compile(r"^(?:\*|[a-z0-9_]+(?:\.[a-z0-9_*]+)*)$")

# Delivery policy. Delays are between attempts; tests and e2e suites shorten
# them with VISIOFIRM_WEBHOOK_BACKOFF (comma-separated seconds).
MAX_ATTEMPTS = 4
DEFAULT_BACKOFF: tuple[float, ...] = (1.0, 5.0, 30.0)
REQUEST_TIMEOUT = 10.0  # for each step: connecting, sending, the next bytes of the answer
ATTEMPT_TIMEOUT = 20.0  # for all of one attempt, however slowly the answer drips in
LEASE = timedelta(seconds=90)  # longer than an attempt takes: past it, whoever was making one is gone
MAX_ANSWER_BYTES = 64 * 1024
MAX_EXCERPT = 1000
SENDERS = 16  # attempts at once
PER_WEBHOOK = 2  # of them for one webhook: a second only while half the senders are free
LOOK_AGAIN_SECONDS = 30.0  # for rows another process left behind
RECORD_SECONDS = 55.0  # to keep trying to store a result: with the attempt, less than the lease
TEST_EVENT = "webhook.test"
USER_AGENT = "visiofirm-webhook/1.0"


def backoff_seconds() -> tuple[float, ...]:
    """The delays between attempts, from the environment or the defaults."""
    import os

    raw = os.environ.get("VISIOFIRM_WEBHOOK_BACKOFF")
    if not raw:
        return DEFAULT_BACKOFF
    try:
        values = tuple(float(part) for part in raw.split(",") if part.strip())
    except ValueError:
        return DEFAULT_BACKOFF
    return values or DEFAULT_BACKOFF


# ------------------------------------------------------------------ delivery policy
def validate_url(url: str) -> str:
    """An http(s) URL a webhook may POST to, without credentials or link-local targets.

    Loopback and private-network receivers are allowed: VisioFirm is local-first
    and self-hosted receivers commonly live on localhost. Cloud metadata and
    other link-local, multicast or reserved addresses are refused, however they
    are spelled and also when a name resolves to one. Each attempt at a delivery
    checks again, connects to the address it checked, and follows no redirects.
    """
    cleaned = (url or "").strip()
    if not cleaned or len(cleaned) > 1000:
        raise ValidationFailed("A webhook URL is 1 to 1000 characters", url=cleaned[:120])
    if any(char.isspace() or ord(char) < 32 for char in cleaned):
        raise ValidationFailed("A webhook URL must not contain whitespace or control characters")
    parsed = urlsplit(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise ValidationFailed("A webhook URL must use http or https", url=cleaned[:120])
    if not parsed.hostname:
        raise ValidationFailed("A webhook URL needs a host", url=cleaned[:120])
    if parsed.username is not None or parsed.password is not None:
        raise ValidationFailed("Put credentials in a header, not in the webhook URL")
    try:
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValidationFailed("Invalid port in the webhook URL")
    except ValueError:
        raise ValidationFailed("Invalid port in the webhook URL") from None
    if netguard.refused(cleaned):
        raise ValidationFailed("That address is not allowed as a webhook target", host=parsed.hostname)
    return cleaned


def validate_events(names: list[str]) -> list[str]:
    """Check the event names or globs, keeping their order and dropping duplicates."""
    cleaned: list[str] = []
    for raw in names:
        name = str(raw).strip()
        if not name or not PATTERN.match(name):
            raise ValidationFailed("Invalid webhook event name", event=raw)
        if (
            name != "*"
            and name not in EVENT_SET
            and not any(fnmatch.fnmatchcase(event, name) for event in EVENTS)
        ):
            raise ValidationFailed("Unknown webhook event", event=name, known=list(EVENTS))
        if name not in cleaned:
            cleaned.append(name)
    if not cleaned:
        raise ValidationFailed("Name at least one event, or '*' for every event")
    return cleaned


def event_matches(action: str, patterns: list[str]) -> bool:
    """Whether a delivered event action matches a subscription's patterns."""
    if action not in EVENT_SET:
        return False
    return any(pattern == "*" or fnmatch.fnmatchcase(action, pattern) for pattern in patterns)


def sign_payload(secret: str, body: bytes) -> str:
    """``sha256=<hex>``: the HMAC-SHA256 a receiver verifies against the raw body."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


# ------------------------------------------------------------------ storage
def _parse_events(raw: str | None) -> list[str]:
    try:
        parsed = json.loads(raw or '["*"]')
    except json.JSONDecodeError:
        return ["*"]
    if not isinstance(parsed, list) or not parsed:
        return ["*"]
    return [item for item in parsed if isinstance(item, str)] or ["*"]


_SELECT = (
    select(
        webhook,
        organisation.c.slug.label("org_slug"),
        project.c.folder.label("project_folder"),
    )
    .select_from(
        webhook.join(organisation, organisation.c.id == webhook.c.org_id).outerjoin(
            project, project.c.id == webhook.c.project_id
        )
    )
    .order_by(webhook.c.id.desc())
)


def _out(row: Mapping[str, Any]) -> WebhookOut:
    return WebhookOut(
        id=row["id"],
        name=row["name"] or "",
        url=row["url"],
        events=_parse_events(row["events"]),
        enabled=bool(row["enabled"]),
        scope="project" if row["project_id"] is not None else "org",
        project=row["project_folder"],
        org=row["org_slug"],
        created_at=as_utc(row["created_at"]),
        last_status=row["last_status"],
        last_delivery_at=as_utc(row["last_delivery_at"]) if row["last_delivery_at"] else None,
    )


def _row(webhook_id: int) -> Mapping[str, Any]:
    with connection() as conn:
        found = conn.execute(_SELECT.where(webhook.c.id == webhook_id)).mappings().first()
    if found is None:
        raise NotFound("Webhook not found", webhook_id=webhook_id)
    return found


def get_webhook(webhook_id: int) -> WebhookOut:
    return _out(_row(webhook_id))


def project_id_for(folder: str) -> int | None:
    """The project id of a folder name, or ``None`` when no such project exists."""
    with connection() as conn:
        return conn.execute(select(project.c.id).where(project.c.folder == folder)).scalar_one_or_none()


def list_webhooks(
    *,
    ids: Collection[int] | None = None,
    project_id: int | None = None,
    org_id: int | None = None,
    visible_projects: Collection[str] | None = None,
) -> list[WebhookOut]:
    """Subscriptions, newest first; filtered by id, project or organisation when given.

    ``visible_projects`` limits an organisation listing to subscriptions of
    those projects (plus organisation-wide ones), so private projects' hooks
    stay hidden from other members.
    """
    statement = _SELECT
    if ids is not None:
        statement = statement.where(webhook.c.id.in_(ids))
    if project_id is not None:
        statement = statement.where(webhook.c.project_id == project_id)
    if org_id is not None:
        statement = statement.where(webhook.c.org_id == org_id)
    if visible_projects is not None:
        statement = statement.where(
            or_(webhook.c.project_id.is_(None), project.c.folder.in_(list(visible_projects)))
        )
    with connection() as conn:
        rows = conn.execute(statement).mappings().all()
    return [_out(row) for row in rows]


def _new_secret() -> tuple[str, str]:
    """A signing secret, and the sealed form that is stored."""
    secret = f"whsec_{secrets.token_urlsafe(32)}"
    sealed = secretbox.seal(secret)
    if sealed is None or len(sealed) > 512:
        raise ValidationFailed("Could not seal the webhook secret")
    return secret, sealed


def create_webhook(
    *, org_id: int, project_id: int | None, name: str, url: str, events: list[str], enabled: bool
) -> WebhookCreated:
    url = validate_url(url)
    names = validate_events(events)
    secret, sealed = _new_secret()
    with transaction() as conn:
        webhook_id = conn.execute(
            insert(webhook).values(
                org_id=org_id,
                project_id=project_id,
                name=(name or "").strip()[:120],
                url=url,
                events=json.dumps(names),
                secret=sealed,
                enabled=enabled,
                created_at=_now(),
            )
        ).inserted_primary_key[0]
    created = get_webhook(int(webhook_id))
    return WebhookCreated(**created.model_dump(), secret=secret)


def update_webhook(webhook_id: int, body: WebhookUpdate) -> WebhookOut:
    _row(webhook_id)
    values: dict[str, object] = {}
    if body.url is not None:
        values["url"] = validate_url(body.url)
    if body.events is not None:
        values["events"] = json.dumps(validate_events(body.events))
    if body.name is not None:
        values["name"] = body.name.strip()[:120]
    if body.enabled is not None:
        values["enabled"] = body.enabled
    if values:
        with transaction() as conn:
            conn.execute(update(webhook).where(webhook.c.id == webhook_id).values(**values))
    return get_webhook(webhook_id)


def rotate_secret(webhook_id: int) -> WebhookCreated:
    """Replace the signing secret; deliveries from now on, retries included, are signed with the new one."""
    _row(webhook_id)
    secret, sealed = _new_secret()
    with transaction() as conn:
        conn.execute(update(webhook).where(webhook.c.id == webhook_id).values(secret=sealed))
    return WebhookCreated(**get_webhook(webhook_id).model_dump(), secret=secret)


def delete_webhook(webhook_id: int) -> None:
    _row(webhook_id)
    with transaction() as conn:
        conn.execute(delete(webhook_delivery).where(webhook_delivery.c.webhook_id == webhook_id))
        conn.execute(delete(webhook).where(webhook.c.id == webhook_id))


# ------------------------------------------------------------------ deliveries log
def _delivery_out(row: Mapping[str, Any]) -> WebhookDelivery:
    return WebhookDelivery(
        id=row["id"],
        webhook_id=row["webhook_id"],
        event=row["event"],
        event_id=row["event_id"],
        status=row["status"],
        attempts=row["attempts"],
        response_status=row["response_status"],
        # Rows written by earlier versions may hold an echoed signature.
        response_excerpt=SIGNATURE.sub("***", row["response_excerpt"] or "") or None,
        error=row["error"],
        duration_ms=row["duration_ms"],
        created_at=as_utc(row["created_at"]),
        completed_at=as_utc(row["completed_at"]) if row["completed_at"] else None,
        next_attempt_at=as_utc(row["next_attempt_at"]) if row["next_attempt_at"] else None,
    )


def list_deliveries(
    *,
    webhook_id: int | None = None,
    project_id: int | None = None,
    org_id: int | None = None,
    visible_projects: Collection[str] | None = None,
    status: DeliveryStatus | None = None,
    limit: int = 100,
) -> list[WebhookDelivery]:
    statement = select(webhook_delivery).order_by(
        webhook_delivery.c.created_at.desc(), webhook_delivery.c.id.desc()
    )
    if webhook_id is not None:
        statement = statement.where(webhook_delivery.c.webhook_id == webhook_id)
    if status is not None:
        statement = statement.where(webhook_delivery.c.status == status)
    if project_id is not None or org_id is not None or visible_projects is not None:
        statement = statement.select_from(
            webhook_delivery.join(webhook, webhook.c.id == webhook_delivery.c.webhook_id).outerjoin(
                project, project.c.id == webhook.c.project_id
            )
        )
        if project_id is not None:
            statement = statement.where(webhook.c.project_id == project_id)
        if org_id is not None:
            statement = statement.where(webhook.c.org_id == org_id)
        if visible_projects is not None:
            statement = statement.where(
                or_(webhook.c.project_id.is_(None), project.c.folder.in_(list(visible_projects)))
            )
    with connection() as conn:
        rows = conn.execute(statement.limit(max(1, min(limit, 1000)))).mappings().all()
    return [_delivery_out(row) for row in rows]


def get_delivery(delivery_id: int) -> WebhookDelivery:
    with connection() as conn:
        found = (
            conn.execute(select(webhook_delivery).where(webhook_delivery.c.id == delivery_id))
            .mappings()
            .first()
        )
    if found is None:
        raise NotFound("Delivery not found", delivery_id=delivery_id)
    return _delivery_out(found)


# ------------------------------------------------------------------ event bus
_dispatcher: _Dispatcher | None = None


def start() -> None:
    """Listen to the bus and send what is due, what a restart left pending included (on startup)."""
    global _dispatcher
    if _dispatcher is None:
        events.subscribe("*", _on_event)
        _dispatcher = _Dispatcher()


def stop() -> None:
    """Stop listening and sending; what is still pending waits in its table (on shutdown)."""
    global _dispatcher
    if _dispatcher is not None:
        events.unsubscribe(_on_event)
        _dispatcher.stop()
        _dispatcher = None


def _wake() -> None:
    if _dispatcher is not None:
        _dispatcher.wake()


def _project_name(project_id: int | None) -> str | None:
    if project_id is None:
        return None
    with connection() as conn:
        return conn.execute(select(project.c.folder).where(project.c.id == project_id)).scalar_one_or_none()


def event_payload(event: events.Event) -> dict[str, Any]:
    """The JSON document POSTed to receivers."""
    return {
        "id": secrets.token_hex(16),
        "event": event.action,
        "timestamp": event.ts.astimezone(UTC).isoformat(),
        "project_id": event.project_id,
        "project": _project_name(event.project_id) or event.details.get("project_folder"),
        "org_id": event.org_id,
        "target": event.target,
        "actor": {
            "user_id": event.user_id,
            "kind": event.actor,
            "session_id": event.session_id,
            "ip": event.ip,
            "channel": event.channel,
        },
        "data": event.details,
    }


def _matching_webhooks(event: events.Event) -> list[Mapping[str, Any]]:
    if event.action not in EVENT_SET:
        return []
    scope = (
        or_(webhook.c.project_id == event.project_id, webhook.c.project_id.is_(None))
        if event.project_id is not None
        else webhook.c.project_id.is_(None)
    )
    with connection() as conn:
        rows = (
            conn.execute(
                select(webhook).where(
                    webhook.c.enabled.is_(True),
                    webhook.c.org_id == event.org_id,
                    scope,
                )
            )
            .mappings()
            .all()
        )
    return [row for row in rows if event_matches(event.action, _parse_events(row["events"]))]


def _insert_delivery(webhook_id: int, event_name: str, payload: dict[str, Any]) -> int:
    body = json.dumps(payload, separators=(",", ":"), default=str)
    with transaction() as conn:
        delivery_id = conn.execute(
            insert(webhook_delivery).values(
                webhook_id=webhook_id,
                event=event_name,
                event_id=str(payload["id"]),
                payload=body,
                status="pending",
                attempts=0,
                created_at=_now(),
            )
        ).inserted_primary_key[0]
    return int(delivery_id)


def handle_event(event: events.Event) -> list[int]:
    """Create a delivery for every matching enabled subscription, to be sent at once; their ids."""
    targets = _matching_webhooks(event)
    if not targets:
        return []
    payload = event_payload(event)
    made = [_insert_delivery(int(found["id"]), event.action, payload) for found in targets]
    after_commit(_wake)
    return made


def _on_event(event: events.Event) -> None:
    if event.action not in EVENT_SET:
        return
    try:
        handle_event(event)
    except Exception:  # noqa: BLE001 - a broken webhook table must not fail a save
        logger.exception("Could not dispatch webhook event %s", event.action)


def shown_url(url: str) -> str:
    """The scheme and host alone: chat services put the receiver's token in the path, others in the query."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], "", "", ""))


# ------------------------------------------------------------------ the HTTP attempt
SIGNATURE = re.compile(r"sha256=[0-9a-fA-F]{64}")
TOKEN_LENGTH = 8  # shorter parts of a path are words such as "hook"


def _without_echo(text: str, url: str, signature: str = "") -> str:
    """The text without the signature and what may be a token in the URL, should it repeat them."""
    parts = urlsplit(url)
    in_path = [part for part in (parts.path, *parts.path.split("/")) if len(part) >= TOKEN_LENGTH]
    for sent in filter(None, (signature, signature.partition("=")[2], parts.query, *in_path)):
        text = text.replace(sent, "***")
    return text


def _redact_error(exc: BaseException, url: str) -> str:
    text = f"{type(exc).__name__}: {exc}".replace(url, "<url>")
    return " ".join(_without_echo(text, url).split())[:500]


def _truncate(text: str | None) -> str | None:
    if text is None:
        return None
    cleaned = text.strip()
    return cleaned[:MAX_EXCERPT] if cleaned else None


def _retryable(status: int | None) -> bool:
    return status is None or status == 429 or status >= 500


def _post(url: str, *, content: bytes, headers: Mapping[str, str]) -> httpx.Response:
    """POST and read the start of the answer, within ``ATTEMPT_TIMEOUT`` in all; redirects are not followed."""

    async def send() -> httpx.Response:
        found: httpx.Response | None = None
        answer = bytearray()
        try:
            async with (
                asyncio.timeout(ATTEMPT_TIMEOUT),
                httpx.AsyncClient(
                    transport=netguard.AsyncCheckedTransport(url), timeout=REQUEST_TIMEOUT
                ) as client,
                client.stream("POST", url, content=content, headers=dict(headers)) as found,
            ):
                async for block in found.aiter_bytes():
                    answer += block
                    if len(answer) >= MAX_ANSWER_BYTES:
                        break
        except (TimeoutError, httpx.HTTPError) as exc:
            if found is None:
                if isinstance(exc, TimeoutError):
                    raise httpx.ReadTimeout(f"no answer within {ATTEMPT_TIMEOUT:g} s") from None
                raise
            # The status is the answer; what else it had to say is only for the log.
        kind = found.headers.get("content-type", "text/plain")
        return httpx.Response(found.status_code, content=bytes(answer), headers={"content-type": kind})

    return asyncio.run(send())


@dataclass(frozen=True)
class _Attempt:
    """One attempt at a delivery, that this process alone may make."""

    delivery_id: int
    webhook_id: int
    event: str
    event_id: str
    payload: str
    number: int


def _due(now: datetime) -> ColumnElement[bool]:
    return or_(webhook_delivery.c.next_attempt_at.is_(None), webhook_delivery.c.next_attempt_at <= now)


def _claim(delivery_id: int) -> _Attempt | None:
    """Take the delivery's next attempt, or None when it is not due: finished, put off or taken."""
    now = _now()
    table = webhook_delivery.c
    with transaction() as conn:
        # One statement: of two processes the second finds the time moved on.
        row = conn.execute(
            update(webhook_delivery)
            .where(table.id == delivery_id, table.status == "pending", _due(now))
            .values(attempts=table.attempts + 1, next_attempt_at=now + LEASE)
            .returning(table.id, table.webhook_id, table.event, table.event_id, table.payload, table.attempts)
        ).one_or_none()
    return None if row is None else _Attempt(*row)


def _still(attempt: _Attempt) -> tuple[ColumnElement[bool], ...]:
    """The attempt's own row, while it is the latest one. SQLite gives a deleted delivery's id to the
    next, so the id alone may be another's: the event tells them apart."""
    return (
        webhook_delivery.c.id == attempt.delivery_id,
        webhook_delivery.c.event_id == attempt.event_id,
        webhook_delivery.c.status == "pending",
        webhook_delivery.c.attempts == attempt.number,
    )


def _record(attempt: _Attempt, label: str | None = None, **values: object) -> None:
    """Store how an attempt ended, and as the webhook's last status when there is a ``label``.

    Nothing is stored when the delivery is gone or was taken up again since. A
    database that is busy or away is asked again: forgetting an answer would
    send the event a second time.
    """
    give_up = time.monotonic() + RECORD_SECONDS
    pause = 0.1
    while True:
        try:
            with transaction() as conn:
                stored = conn.execute(update(webhook_delivery).where(*_still(attempt)).values(**values))
                if stored.rowcount and label is not None:
                    conn.execute(
                        update(webhook)
                        .where(webhook.c.id == attempt.webhook_id)
                        .values(last_status=label[:120], last_delivery_at=_now())
                    )
            return
        except (Conflict, DatabaseBusy, OperationalError):  # locked, or away
            if time.monotonic() + pause > give_up:
                raise
            time.sleep(pause)
            pause = min(pause * 2, 2.0)


def _make(attempt: _Attempt, *, limit: int) -> None:
    """Send one claimed attempt and record it: done, failed for good, or put off until the next."""

    def end(status: DeliveryStatus, label: str, **values: object) -> None:
        _record(attempt, label, **values, status=status, completed_at=_now(), next_attempt_at=None)

    def unsent(error: str, label: str) -> None:
        end("failed", label, error=error, attempts=attempt.number - 1)

    with connection() as conn:
        subscription = (
            conn.execute(
                select(webhook.c.url, webhook.c.secret, webhook.c.enabled)
                .join(webhook_delivery, webhook_delivery.c.webhook_id == webhook.c.id)
                .where(*_still(attempt))
            )
            .mappings()
            .first()
        )
    if subscription is None:
        return  # deleted, its deliveries with it
    url = str(subscription["url"])
    secret = secretbox.open_(subscription["secret"]) or ""
    refusal: tuple[str, str] | None = None
    if attempt.number > limit:
        refusal = "Delivery attempts exhausted", "failed"
    elif not subscription["enabled"]:
        refusal = "The webhook is disabled", "disabled"
    elif not secret:
        refusal = "The webhook secret could not be decrypted", "secret error"
    if refusal is not None:
        unsent(*refusal)
        return

    body = attempt.payload.encode("utf-8")
    signature = sign_payload(secret, body)
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "X-VisioFirm-Signature": signature,
        "X-VisioFirm-Event": attempt.event,
        "X-VisioFirm-Delivery": attempt.event_id,
        "X-VisioFirm-Timestamp": str(int(datetime.now(UTC).timestamp())),
    }
    started = time.perf_counter()
    status_code: int | None = None
    excerpt: str | None = None
    error: str | None = None
    try:
        response = _post(url, content=body, headers=headers)
        status_code = response.status_code
        excerpt = _truncate(_without_echo(response.text, url, signature))
        if not 200 <= status_code < 300:
            error = f"HTTP {status_code}"
    except (netguard.AddressRefused, httpx.InvalidURL):
        unsent("The webhook URL resolves to a disallowed address", "blocked address")
        return
    except Exception as exc:  # noqa: BLE001 - recorded on the delivery row
        error = _redact_error(exc, url)
    found = {
        "response_status": status_code,
        "response_excerpt": excerpt,
        "error": error,
        "duration_ms": int((time.perf_counter() - started) * 1000),
    }
    if error is None:
        end("success", f"{status_code} OK", **found)
    elif attempt.number >= limit or not _retryable(status_code):
        label = f"{status_code} {response_label(status_code)}".strip() if status_code else "failed"
        end("failed", label, **found)
    else:
        delays = backoff_seconds()
        delay = delays[min(attempt.number, len(delays)) - 1]
        _record(attempt, **found, next_attempt_at=_now() + timedelta(seconds=delay))


# A webhook as the dispatcher knows it: with when it was made, as SQLite gives a deleted one's id to the next.
_Receiver = tuple[int, datetime]


class _Dispatcher:
    """Sends the deliveries that are due, each attempt on one of a few threads of its own.

    Webhooks take turns, the one that has waited longest first, whatever each has
    queued; one whose receiver hangs holds a thread for an attempt, then goes to
    the back.
    """

    def __init__(self) -> None:
        self._wakeup = threading.Event()
        self._stopping = False
        self._lock = threading.Lock()
        self._sending: Counter[_Receiver] = Counter()  # attempts being made
        self._turns: dict[_Receiver, int] = {}  # when each last had one, counted in attempts
        self._turn = 0
        self._running: set[Future[None]] = set()
        self._pool = ThreadPoolExecutor(max_workers=SENDERS, thread_name_prefix="visiofirm-webhook")
        self._thread = threading.Thread(target=self._run, name="visiofirm-webhooks", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        """Look for due deliveries now."""
        self._wakeup.set()

    def stop(self) -> None:
        """Start no more attempts, and give those being made a moment to be recorded."""
        self._stopping = True
        self.wake()
        self._thread.join()
        self._pool.shutdown(wait=False)
        wait(set(self._running), timeout=3)

    def _run(self) -> None:
        failures = 0
        while not self._stopping:
            self._wakeup.clear()
            try:
                pause = self._send_due()
                failures = 0
            except Exception:  # noqa: BLE001 - a database that is busy or away now may be back soon
                logger.exception("Could not look for webhook deliveries to send")
                pause = min(2.0**failures, LOOK_AGAIN_SECONDS)
                failures += 1
            self._wakeup.wait(pause)

    def _send_due(self) -> float:
        """Start every attempt that is due and has a thread; the seconds until there may be another."""
        while not self._stopping:
            now = _now()
            started = [self._start(delivery_id, receiver) for delivery_id, receiver in self._next(now)]
            if any(started):
                continue
            with connection() as conn:
                soonest = conn.execute(
                    select(func.min(webhook_delivery.c.next_attempt_at)).where(
                        webhook_delivery.c.status == "pending", webhook_delivery.c.next_attempt_at > now
                    )
                ).scalar_one()
            if soonest is None:
                return LOOK_AGAIN_SECONDS  # an event, or the end of an attempt, wakes it sooner
            return min(max((as_utc(soonest) - now).total_seconds(), 0.0), LOOK_AGAIN_SECONDS)
        return 0.0

    def _next(self, now: datetime) -> list[tuple[int, _Receiver]]:
        """The delivery each webhook has waited longest with, if one is due; whose turn it is first."""
        due_at = func.coalesce(webhook_delivery.c.next_attempt_at, webhook_delivery.c.created_at)
        place = func.row_number().over(
            partition_by=webhook_delivery.c.webhook_id, order_by=(due_at, webhook_delivery.c.id)
        )
        due = (
            select(
                webhook_delivery.c.id,
                webhook_delivery.c.webhook_id,
                webhook.c.created_at,
                due_at.label("due_at"),
                place.label("place"),
            )
            .join(webhook, webhook.c.id == webhook_delivery.c.webhook_id)
            .where(webhook_delivery.c.status == "pending", _due(now))
            .subquery()
        )
        with connection() as conn:
            rows = conn.execute(
                select(due.c.id, due.c.webhook_id, due.c.created_at)
                .where(due.c.place == 1)
                .order_by(due.c.due_at, due.c.id)
            ).all()
        found = [(row.id, (row.webhook_id, row.created_at)) for row in rows]
        with self._lock:
            waiting = {receiver for _, receiver in found}
            self._turns = {r: turn for r, turn in self._turns.items() if r in waiting or r in self._sending}
            return sorted(found, key=lambda each: (self._sending[each[1]], self._turns.get(each[1], 0)))

    def _start(self, delivery_id: int, receiver: _Receiver) -> bool:
        """Begin the delivery's next attempt if there is room for one; whether to look for more."""
        with self._lock:
            busy, total = self._sending[receiver], self._sending.total()
        if total >= SENDERS or busy >= PER_WEBHOOK or (busy and total >= SENDERS // 2):
            return False
        attempt = _claim(delivery_id)
        if attempt is None:
            return True  # another process has it, and this webhook may have more
        with self._lock:
            self._sending[receiver] += 1
            self._turn += 1
            self._turns[receiver] = self._turn
        sending = self._pool.submit(_make, attempt, limit=MAX_ATTEMPTS)
        self._running.add(sending)
        sending.add_done_callback(lambda done: self._ended(done, attempt, receiver))
        return True

    def _ended(self, sending: Future[None], attempt: _Attempt, receiver: _Receiver) -> None:
        self._running.discard(sending)
        failure = sending.exception()
        if failure is not None:  # not the receiver's doing: tried again when the claim runs out
            logger.error("Webhook delivery %s broke off", attempt.delivery_id, exc_info=failure)
        with self._lock:
            self._sending[receiver] -= 1
            self._sending += Counter()  # forgets the webhooks with none
        self.wake()


def response_label(status_code: int | None) -> str:
    if status_code is None:
        return ""
    try:
        return httpx.codes.get_reason_phrase(status_code)
    except Exception:  # noqa: BLE001
        return ""


# ------------------------------------------------------------------ test and redeliver
def send_test(webhook_id: int) -> WebhookDelivery:
    """Deliver a synthetic ``webhook.test`` event once, synchronously, and return the log row."""
    subscription = _row(webhook_id)
    payload = {
        "id": secrets.token_hex(16),
        "event": TEST_EVENT,
        "timestamp": datetime.now(UTC).isoformat(),
        "project_id": subscription["project_id"],
        "project": subscription["project_folder"],
        "org_id": subscription["org_id"],
        "target": None,
        "actor": {"user_id": None, "kind": "system", "session_id": None, "ip": None, "channel": "test"},
        "data": {
            "message": "Test delivery from VisioFirm",
            "webhook": subscription["name"] or shown_url(subscription["url"]),
        },
    }
    with atomic():  # claimed before anyone else can see it
        attempt = _claim(_insert_delivery(webhook_id, TEST_EVENT, payload))
    if attempt is None:
        raise NotFound("Webhook not found", webhook_id=webhook_id)
    _make(attempt, limit=1)
    return get_delivery(attempt.delivery_id)


def past_delivery(webhook_id: int, delivery_id: int) -> Mapping[str, Any]:
    """The subscription's own delivery of that id, payload included."""
    with connection() as conn:
        found = (
            conn.execute(
                select(webhook_delivery).where(
                    webhook_delivery.c.id == delivery_id,
                    webhook_delivery.c.webhook_id == webhook_id,
                )
            )
            .mappings()
            .first()
        )
    if found is None:
        raise NotFound("Delivery not found", webhook_id=webhook_id, delivery_id=delivery_id)
    return found


def redeliver(webhook_id: int, delivery_id: int) -> WebhookDelivery:
    """Deliver a past event again, keeping its payload and id, as a new delivery."""
    old = past_delivery(webhook_id, delivery_id)
    try:
        payload = json.loads(old["payload"])
    except json.JSONDecodeError:
        payload = {"id": old["event_id"], "event": old["event"], "data": {}}
    if not isinstance(payload, dict):
        payload = {"id": old["event_id"], "event": old["event"], "data": {}}
    new_id = _insert_delivery(webhook_id, old["event"], payload)
    after_commit(_wake)
    return get_delivery(new_id)


__all__ = [
    "EVENTS",
    "MAX_ATTEMPTS",
    "TEST_EVENT",
    "backoff_seconds",
    "create_webhook",
    "delete_webhook",
    "event_matches",
    "get_delivery",
    "get_webhook",
    "handle_event",
    "list_deliveries",
    "list_webhooks",
    "redeliver",
    "send_test",
    "sign_payload",
    "start",
    "stop",
    "update_webhook",
    "validate_events",
    "validate_url",
]
