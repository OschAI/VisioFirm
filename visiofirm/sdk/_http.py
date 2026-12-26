"""What the sync and async clients share: URLs, query strings, retries, and errors.

Neither client builds a URL or reads an error envelope on its own, so a
script sees the same exceptions, with the same ids in them, from both.
"""

from __future__ import annotations

import inspect
import math
import random
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import IO
from urllib.parse import quote, unquote

import httpx
from pydantic import JsonValue
from typing_extensions import TypedDict

from visiofirm.core.addresses import fits_header, shown, shown_in
from visiofirm.errors import (
    AdminRequired,
    AuthenticationFailed,
    AuthorizationFailed,
    ClassesLocked,
    Conflict,
    EndpointFailed,
    FramesChanged,
    InferenceFailed,
    NotFound,
    OutOfGpuMemory,
    PayloadTooLarge,
    PreconditionFailed,
    ProjectArchived,
    QuotaExceeded,
    StorageFull,
    TooManyAttempts,
    TwoFactorRequired,
    Unreachable,
    ValidationFailed,
    VisioFirmError,
)
from visiofirm.schemas.exports import MISSING_HEADER, MISSING_LIST, MissingFiles

API = "/api/v1"
SDK = Path(__file__).parent
REQUEST_ID = "X-Request-ID"
VERSION = "X-VisioFirm-Version"  # in every answer, from 2.0 on
# Reads: sending one again after a lost answer changes nothing. A write is resent
# only when the SDK knows it is harmless (an upload's batch or chunk), or when
# the connection was never made, so the server cannot have acted on it.
READS = frozenset({"GET", "HEAD", "OPTIONS"})
NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
RETRY_STATUSES = frozenset({502, 503, 504})

# JSON to send: unlike ``JsonValue``, a ``dict[str, str | None]`` is one too, as nothing is put into it.
Json = str | int | float | bool | None | Sequence["Json"] | Mapping[str, "Json"]
QueryValue = str | int | float | bool | None | Sequence[str | int | float]
Query = Mapping[str, QueryValue]
FileContent = bytes | IO[bytes]
Files = Sequence[tuple[str, tuple[str, FileContent] | tuple[str, FileContent, str]]]
Form = Mapping[str, str | int]
PathParams = Mapping[str, str | int]


# What an archive may be called; the server says the first.
ZIP_TYPES = frozenset({"application/zip", "application/x-zip-compressed", "application/octet-stream"})


class Sent(TypedDict, total=False):
    """What a request carries besides its method and URL."""

    params: Query | None
    json: Json
    data: Form | None
    files: Files | None
    headers: Mapping[str, str] | None
    timeout: float | None
    # Whether a write may be sent again after a lost answer; reads always are.
    resend: bool | None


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
        ClassesLocked,
        FramesChanged,
        PreconditionFailed,
        QuotaExceeded,
        TooManyAttempts,
        PayloadTooLarge,
        StorageFull,
        InferenceFailed,
        EndpointFailed,
        OutOfGpuMemory,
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
        asked = asked_wait(response) if response is not None else None
        if asked is not None:
            return min(asked, 60.0)
        return self.backoff * 2.0**attempt * random.uniform(0.5, 1.5)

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


# Values the server takes to the end of the address, slashes and all (``/tags/{tag:path}``).
WHOLE_REST = frozenset({"tag"})


def url(route: str, path: PathParams) -> str:
    """``/projects/{name}/images/{filename}`` with each value escaped, so a ``#`` or a space stays in its segment.

    A value that would make it another route's address is refused: ``..`` as a column's key is the project.
    """
    return API + route.format_map({key: _segment(key, str(value)) for key, value in path.items()})


def _segment(name: str, value: str) -> str:
    # The server reads an escaped slash as a slash.
    if _leads_away(value) or ("/" in value and name not in WHOLE_REST):
        raise ValidationFailed(
            f"{name} cannot be {value!r}: it would lead to another address", **{name: value}
        )
    return quote(value, safe="")


def _leads_away(address: str) -> bool:
    """Whether a segment is empty or dots, also to a proxy that reads ``\\`` as ``/`` or drops what follows ``;``."""
    segments = address.replace("\\", "/").split("/")
    return "" in address.split("/") or any(part.partition(";")[0] in {".", ".."} for part in segments)


def by_hand(path: str) -> str:
    """The address of a path the caller wrote, refused where a value put into it leads elsewhere."""
    try:
        httpx.URL(path)
    except httpx.InvalidURL as exc:  # a line end, a tab
        raise ValidationFailed(str(exc), path=path) from None
    before_query = path.partition("?")[0]
    _, slash, segments = unquote(before_query).partition("/")
    if "#" in before_query or (slash and _leads_away(segments)):
        raise ValidationFailed(f"{path!r} would lead to another address", path=path)
    return API + path


def bearer(api_key: str | None) -> dict[str, str]:
    """The header that signs in with a key, none for a blank one. A key out of a file often ends in a new line."""
    key = (api_key or "").strip()
    if not fits_header(key):
        raise ValidationFailed("The API key holds a character that a header cannot carry")
    return {"Authorization": f"Bearer {key}"} if key else {}


def carried(headers: Mapping[str, str] | None) -> Mapping[str, str] | None:
    """The headers, refused by name where httpx would refuse them with their value, which may be a key."""
    for name, value in (headers or {}).items():
        if not fits_header(value):
            raise ValidationFailed(f"{name} holds a character that a header cannot carry", header=name)
    return headers


def asked_wait(response: httpx.Response) -> float | None:
    """The seconds ``Retry-After`` asks for, which may be spelled as a date."""
    after = response.headers.get("Retry-After", "").strip()
    if after.isascii() and after.isdigit():
        return float(after)
    try:
        until = parsedate_to_datetime(after)
    except ValueError:
        return None
    if until.tzinfo is None:
        until = until.replace(tzinfo=UTC)
    return max(0.0, (until - datetime.now(UTC)).total_seconds())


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
    _expect_visiofirm(response)
    warn_of_missing(response)
    if not response.content:
        return None
    if _media_type(response) != "application/json":
        return response.content
    try:
        found: JsonValue = response.json()
    except ValueError:
        raise something_else(response, "with JSON that cannot be read") from None
    return found


def _media_type(response: httpx.Response) -> str:
    kind: str = response.headers.get("content-type", "")
    return kind.partition(";")[0].strip().lower()


def something_else(response: httpx.Response, how: str) -> Unreachable:
    """The error for an answer that VisioFirm does not give: a proxy's, a sign-in page's, or half of one."""
    return Unreachable(f"{_place(response.url)} did not answer as VisioFirm does, but {how}")


def _place(url: httpx.URL) -> str:
    """Where an address is, without what may be secret in it."""
    return f"{url.scheme}://{url.netloc.decode()}"


def _expect_visiofirm(response: httpx.Response) -> None:
    if response.has_redirect_location:
        to = response.url.join(response.headers["location"])
        raise something_else(response, f"sent on to {shown(str(to))}")
    if _media_type(response) == "text/html":
        raise something_else(response, "with a web page")


def expect_zip(response: httpx.Response) -> None:
    """Refuse what is no archive before any of it is kept."""
    _expect_visiofirm(response)
    if response.status_code not in (200, 206) or _media_type(response) not in ZIP_TYPES:
        kind = _media_type(response) or "nothing"
        raise something_else(response, f"with {kind} (status {response.status_code}) for an archive")


class MissingFilesWarning(UserWarning):
    """An archive came without some files of the project, as the server does not have them."""


def _callers_level() -> int:
    """The ``stacklevel`` at which a warning of the function that asks names the script, not the SDK."""
    level, frame = 0, inspect.currentframe()
    while frame is not None and Path(frame.f_code.co_filename).is_relative_to(SDK):
        level, frame = level + 1, frame.f_back
    return level


def warn_of_missing(response: httpx.Response) -> None:
    """Say which files an archive lacks: it is still useful, and a training run should not start unaware."""
    said = response.headers.get(MISSING_HEADER)
    if said is None:
        return
    missing = MissingFiles.model_validate_json(said)
    more = ", ..." if missing.count > len(missing.names) else ""
    warnings.warn(
        f"{missing.count} file(s) are neither on the server nor in its storage, so the archive lacks them "
        f"(all in its {MISSING_LIST}): {', '.join(missing.names)}{more}",
        MissingFilesWarning,
        stacklevel=_callers_level(),
    )


# How a server refuses a field, an address or a method that it does not know.
_NOT_KNOWN = frozenset({404, 405, 422})
_OLDER = (
    "The server does not say its version, as VisioFirm 1.x does not, and this SDK works with 2.x: "
    "upgrade the server, or use the SDK of its version (pip install 'visiofirm<2')"
)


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
    if response.status_code in _NOT_KNOWN and VERSION not in response.headers:
        message = f"{message.rstrip('.')}. {_OLDER}"
    refusal = kind(message, **found)
    wait = asked_wait(response)
    if wait is not None:
        refusal.retry_after = math.ceil(wait)
    return refusal


def unreachable(base_url: str, exc: httpx.TransportError) -> Unreachable:
    return Unreachable(
        f"Cannot reach {shown(base_url)}", cause=shown_in(f"{type(exc).__name__}: {exc}")[:200]
    )
