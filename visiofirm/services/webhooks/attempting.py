"""One attempt at a delivery: made, and recorded as done, failed for good, or put off until the next."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

import httpx

from visiofirm.core import netguard, secretbox
from visiofirm.db import webhook_deliveries
from visiofirm.db.engine import NOT_NOW
from visiofirm.db.tables import _now
from visiofirm.db.webhook_deliveries import Attempt, Target
from visiofirm.schemas.webhooks import DeliveryStatus
from visiofirm.services.webhooks.sending import excerpt, post, redacted_error
from visiofirm.services.webhooks.signing import sign_payload

MAX_ATTEMPTS = 4
# Between attempts; VISIOFIRM_WEBHOOK_BACKOFF has others, seconds separated by commas.
DEFAULT_BACKOFF: tuple[float, ...] = (1.0, 5.0, 30.0)
LEASE = timedelta(seconds=90)  # longer than an attempt takes: past it, whoever was making one is gone
RECORD_SECONDS = 55.0  # to keep trying to store a result: with the attempt, less than the lease
USER_AGENT = "visiofirm-webhook/1.0"


@dataclass(frozen=True, slots=True)
class _Answer:
    """What an attempt that was sent gave, as the log keeps it."""

    response_status: int | None = None
    response_excerpt: str | None = None
    error: str | None = None
    duration_ms: int = 0

    @property
    def may_change(self) -> bool:
        """Whether the same delivery may do better later."""
        status = self.response_status
        return status is None or status == 429 or status >= 500

    @property
    def label(self) -> str:
        status = self.response_status
        if status is None:
            return "failed"
        return (
            f"{status} OK"
            if self.error is None
            else f"{status} {httpx.codes.get_reason_phrase(status)}".strip()
        )


def backoff_seconds() -> tuple[float, ...]:
    """The delays between attempts, from the environment or the defaults."""
    raw = os.environ.get("VISIOFIRM_WEBHOOK_BACKOFF", "")
    try:
        values = tuple(float(part) for part in raw.split(",") if part.strip())
    except ValueError:
        return DEFAULT_BACKOFF
    return values or DEFAULT_BACKOFF


def claim(delivery_id: int) -> Attempt | None:
    """The delivery's next attempt, for this process to make; None when it is not due."""
    now = _now()
    return webhook_deliveries.claim(delivery_id, now=now, until=now + LEASE)


def make(attempt: Attempt, *, limit: int) -> None:
    """Send one claimed attempt, unless there is a reason not to, and record how it ended."""
    target = webhook_deliveries.target(attempt)
    if target is None:
        return
    secret = secretbox.open_(target.secret) or ""
    if attempt.number > limit:
        _unsent(attempt, "Delivery attempts exhausted", "failed")
    elif not target.enabled:
        _unsent(attempt, "The webhook is disabled", "disabled")
    elif not secret:
        _unsent(attempt, "The webhook secret could not be decrypted", "secret error")
    else:
        try:
            answer = _send(attempt, target, secret)
        except (netguard.AddressRefused, httpx.InvalidURL):
            _unsent(attempt, "The webhook URL resolves to a disallowed address", "blocked address")
        else:
            _answered(attempt, answer, limit)


def _send(attempt: Attempt, target: Target, secret: str) -> _Answer:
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

    def took() -> int:
        return int((time.perf_counter() - started) * 1000)

    try:
        response = post(target.url, content=body, headers=headers, local=target.inside is not False)
    except netguard.AddressRefused:
        raise
    except httpx.HTTPError as exc:
        return _Answer(error=redacted_error(exc, target.url), duration_ms=took())
    return _Answer(
        response_status=response.status_code,
        response_excerpt=excerpt(response, target.url, signature),
        error=None if response.is_success else f"HTTP {response.status_code}",
        duration_ms=took(),
    )


def _answered(attempt: Attempt, answer: _Answer, limit: int) -> None:
    found = asdict(answer)
    if answer.error is None:
        _end(attempt, "success", answer.label, found)
    elif attempt.number >= limit or not answer.may_change:
        _end(attempt, "failed", answer.label, found)
    else:
        delays = backoff_seconds()
        delay = delays[min(attempt.number, len(delays)) - 1]
        _record(attempt, {**found, "next_attempt_at": _now() + timedelta(seconds=delay)})


def _unsent(attempt: Attempt, error: str, label: str) -> None:
    _end(attempt, "failed", label, {"error": error, "attempts": attempt.number - 1})


def _end(attempt: Attempt, status: DeliveryStatus, label: str, values: Mapping[str, object]) -> None:
    ended = {"status": status, "completed_at": _now(), "next_attempt_at": None}
    _record(attempt, {**values, **ended}, label)


def _record(attempt: Attempt, values: Mapping[str, object], label: str | None = None) -> None:
    """Store how the attempt ended. A database that is busy or away is asked again:
    forgetting an answer would send the event a second time."""
    _patiently(lambda: webhook_deliveries.record(attempt, values, label))


def _patiently(store: Callable[[], None]) -> None:
    give_up = time.monotonic() + RECORD_SECONDS
    pause = 0.1
    while True:
        try:
            store()
            return
        except NOT_NOW:  # locked, or away
            if time.monotonic() + pause > give_up:
                raise
            time.sleep(pause)
            pause = min(pause * 2, 2.0)
