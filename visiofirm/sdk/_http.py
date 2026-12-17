"""What the sync and async clients share: URLs, query strings, retries, and errors.

Neither client builds a URL or reads an error envelope on its own, so a
script sees the same exceptions, with the same ids in them, from both.
"""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import IO
from urllib.parse import quote

import httpx
from pydantic import JsonValue

from visiofirm.errors import (
    AdminRequired,
    AuthenticationFailed,
    AuthorizationFailed,
    Conflict,
    InferenceFailed,
    NotFound,
    PayloadTooLarge,
    PreconditionFailed,
    ProjectArchived,
    QuotaExceeded,
    StorageFull,
    TwoFactorRequired,
    Unreachable,
    ValidationFailed,
    VisioFirmError,
)

API = "/api/v1"
REQUEST_ID = "X-Request-ID"
# Reads: sending one again after a lost answer changes nothing. A write is resent
# only when the SDK knows it is harmless (an upload's batch or chunk), or when
# the connection was never made, so the server cannot have acted on it.
READS = frozenset({"GET", "HEAD", "OPTIONS"})
NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout)
RETRY_STATUSES = frozenset({502, 503, 504})

QueryValue = str | int | float | bool | None | Sequence[str | int | float]
Query = Mapping[str, QueryValue]
FileContent = bytes | IO[bytes]
Files = Sequence[tuple[str, tuple[str, FileContent] | tuple[str, FileContent, str]]]
Form = Mapping[str, str | int]

# The envelope's ``error`` code first, since it is precise; the status when the
# code is one this version does not know.
_BY_CODE: dict[str, type[VisioFirmError]] = {
    error.code: error
    for error in (
        ValidationFailed,
        AuthenticationFailed,
        AuthorizationFailed,
        AdminRequired,
        TwoFactorRequired,
        NotFound,
        Conflict,
        ProjectArchived,
        PreconditionFailed,
        QuotaExceeded,
        PayloadTooLarge,
        StorageFull,
        InferenceFailed,
    )
}
_BY_STATUS: dict[int, type[VisioFirmError]] = {
    400: ValidationFailed,
    401: AuthenticationFailed,
    403: AuthorizationFailed,
    404: NotFound,
    409: Conflict,
    412: PreconditionFailed,
    413: PayloadTooLarge,
    422: ValidationFailed,
    429: QuotaExceeded,
    502: Unreachable,
    503: Unreachable,
    504: Unreachable,
    507: StorageFull,
}


@dataclass(frozen=True, slots=True)
class Retry:
    """How often, and how patiently, a failed request is tried again."""

    attempts: int = 3
    backoff: float = 0.5

    def delay(self, attempt: int, response: httpx.Response | None) -> float:
        """Seconds before try ``attempt + 1``: the server's Retry-After, else exponential with jitter."""
        after = response.headers.get("Retry-After", "") if response is not None else ""
        if after.isdigit():
            return min(float(after), 60.0)
        return self.backoff * 2**attempt * random.uniform(0.5, 1.5)

    def wait(
        self, attempt: int, *, resend: bool, answer: httpx.Response | httpx.TransportError
    ) -> float | None:
        """Seconds to wait before trying again after ``answer``, or None to stop: it succeeded,
        was refused, may have been acted on and is not safe to ``resend``, or ran out of tries."""
        if attempt >= self.attempts:
            return None
        if isinstance(answer, httpx.Response):
            return self.delay(attempt, answer) if resend and answer.status_code in RETRY_STATUSES else None
        return self.delay(attempt, None) if resend or isinstance(answer, NOT_SENT) else None


def url(route: str, path: Mapping[str, str | int]) -> str:
    """``/projects/{name}/images/{filename}`` with each value escaped, so a ``#`` or a space stays in its segment."""
    return API + route.format_map({key: quote(str(value), safe="") for key, value in path.items()})


def query(params: Query | None) -> dict[str, str | list[str]]:
    """The query string: None leaves a parameter out, booleans are spelled as the API spells them."""

    def text(value: str | int | float | bool) -> str:
        return str(value).lower() if isinstance(value, bool) else str(value)

    found: dict[str, str | list[str]] = {}
    for key, value in (params or {}).items():
        if value is None:
            continue
        found[key] = (
            text(value) if isinstance(value, str | int | float | bool) else [text(item) for item in value]
        )
    return found


def decode(response: httpx.Response) -> JsonValue | bytes:
    """A success's body: JSON decoded, a file as bytes, an empty reply as None."""
    if not response.content:
        return None
    if response.headers.get("content-type", "").startswith("application/json"):
        found: JsonValue = response.json()
        return found
    return response.content


def error(response: httpx.Response) -> VisioFirmError:
    """The exception for a refusal: its type from the envelope's code, with the request and incident ids."""
    try:
        envelope: JsonValue = response.json()
    except ValueError:
        envelope = None
    payload = envelope if isinstance(envelope, dict) else {}
    code, detail, context = payload.get("error"), payload.get("detail"), payload.get("context")
    kind = (_BY_CODE.get(code) if isinstance(code, str) else None) or _BY_STATUS.get(
        response.status_code, VisioFirmError
    )
    found: dict[str, JsonValue] = dict(context) if isinstance(context, dict) else {}
    for key, value in (("incident", payload.get("incident")), ("request_id", payload.get("request_id"))):
        if isinstance(value, str | int):
            found[key] = value
    request_id = response.headers.get(REQUEST_ID)
    if request_id and "request_id" not in found:
        found["request_id"] = request_id
    message = detail if isinstance(detail, str) else (response.text[:200] or response.reason_phrase)
    return kind(message, **found)


def unreachable(base_url: str, exc: httpx.TransportError) -> Unreachable:
    return Unreachable(f"Cannot reach {base_url}", cause=f"{type(exc).__name__}: {exc}"[:200])
