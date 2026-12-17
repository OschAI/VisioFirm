"""Typed error hierarchy and the response handlers that render it.

Failures the application raises on purpose carry an HTTP status and a message
that is safe to show a client.  Anything else is a bug: it is logged with a
full traceback, filed as an incident (:mod:`visiofirm.observability.incidents`)
and the client is told only the incident's id. Every error envelope carries
the request's id too, as does its ``X-Request-ID`` header.
That keeps ``detail=str(e)`` -- which used to leak SQL, filesystem paths and
stack internals straight into HTTP responses -- out of the API surface while
leaving every traceback greppable in the logs.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:  # pragma: no cover - import-time typing only
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


def validation_detail(exc: BaseException) -> object:
    """A pydantic ValidationError's errors as JSON-safe dicts, else the exception text."""
    errors = getattr(exc, "errors", None)
    if callable(errors):
        try:
            return errors(include_url=False, include_context=False)
        except TypeError:
            return errors()
    return str(exc)


class VisioFirmError(Exception):
    """Base class for every deliberate failure.

    ``detail`` is client-facing. ``context`` is structured data for logs and
    for clients that want to react programmatically; keep secrets out of it.
    """

    status_code: ClassVar[int] = 500
    code: ClassVar[str] = "internal_error"
    # Seconds after which the same request may well succeed: sent as ``Retry-After``.
    retry_after: ClassVar[int | None] = None

    def __init__(self, detail: str, **context: object) -> None:
        super().__init__(detail)
        self.detail = detail
        self.context = context

    @property
    def request_id(self) -> str | None:
        """The server's id for the failed request, when the SDK raised this from a response."""
        value = self.context.get("request_id")
        return value if isinstance(value, str) else None

    @property
    def incident(self) -> str | None:
        """The incident an unexpected server error was filed under; quote it to an administrator."""
        value = self.context.get("incident")
        return value if isinstance(value, str) else None

    def __str__(self) -> str:
        """The message, then the ids to quote when it came from a server's response."""
        ids = [
            f"{name} {value}"
            for name, value in (("request", self.request_id), ("incident", self.incident))
            if value
        ]
        return f"{self.detail} [{', '.join(ids)}]" if ids else self.detail

    def as_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {"error": self.code, "detail": self.detail}
        if self.context:
            payload["context"] = self.context
        return payload


class ValidationFailed(VisioFirmError):
    """Client sent something the domain rejects."""

    status_code = 400
    code = "invalid_request"


class LimitExceeded(ValidationFailed):
    """A hard limit was reached (for example more than 10 custom columns)."""

    status_code = 422
    code = "limit_exceeded"


class AuthenticationFailed(VisioFirmError):
    """No credentials, or credentials that do not verify."""

    status_code = 401
    code = "unauthenticated"


class AuthorizationFailed(VisioFirmError):
    """Authenticated, but not allowed to touch this resource."""

    status_code = 403
    code = "forbidden"


class AdminRequired(AuthorizationFailed):
    """Install administration, refused.

    The caller is not an install administrator, came with a token that lacks
    the ``admin`` scope or is limited to some projects, or is an agent while
    agents may not administer. ``context["reason"]`` says which: ``not_admin``,
    ``token_scope``, ``token_projects`` or ``agents_off``.
    """

    code = "admin_required"


class TwoFactorRequired(AuthorizationFailed):
    """The install requires two-step sign-in and this account has not set it up yet."""

    code = "two_factor_required"


class NotFound(VisioFirmError):
    """Named resource does not exist."""

    status_code = 404
    code = "not_found"


class Conflict(VisioFirmError):
    """Request collides with current state (duplicate name, job already running)."""

    status_code = 409
    code = "conflict"


class ProjectArchived(Conflict):
    """The project is archived: it can be read, unarchived, transferred or deleted, nothing else."""

    code = "archived"


class PreconditionFailed(VisioFirmError):
    """The client's copy is stale: an If-Match did not match the current ETag."""

    status_code = 412
    code = "stale"


class QuotaExceeded(VisioFirmError):
    """A budget or rate limit refuses the request."""

    status_code = 429
    code = "quota_exceeded"


class PayloadTooLarge(VisioFirmError):
    status_code = 413
    code = "payload_too_large"


class StorageFull(VisioFirmError):
    status_code = 507
    code = "insufficient_storage"


class InferenceFailed(VisioFirmError):
    """A model failed to load or to run."""

    status_code = 500
    code = "inference_failed"


class DatabaseBusy(VisioFirmError):
    """Another writer held the database for longer than a request waits."""

    status_code = 503
    code = "database_busy"
    retry_after = 1


class Unreachable(VisioFirmError):
    """Raised by the SDK: the server refused the connection, timed out, or answered 502-504 to every retry."""

    status_code = 503
    code = "unreachable"


# What a refused If-Match means to a script: someone changed the data since it was read.
Stale = PreconditionFailed


def request_id_of(request: Request) -> str:
    """The id the request-id middleware gave this request."""
    from visiofirm.observability.context import current_request_id, new_request_id

    return request.scope.get("state", {}).get("request_id") or current_request_id() or new_request_id()


def error_response(
    request: Request, status_code: int, payload: dict[str, object], *, retry_after: int | None = None
) -> JSONResponse:
    """The error envelope, with the request id in the body and the ``X-Request-ID`` header."""
    from fastapi.responses import JSONResponse

    from visiofirm.observability.context import HEADER

    request_id = request_id_of(request)
    return JSONResponse(
        status_code=status_code,
        content={**payload, "request_id": request_id},
        headers={HEADER: request_id} | ({} if retry_after is None else {"Retry-After": str(retry_after)}),
    )


async def _record(request: Request, exc: Exception, status_code: int) -> str:
    """File the error as a server incident, off the event loop; its id."""
    from starlette.concurrency import run_in_threadpool

    from visiofirm.observability import incidents

    def record() -> str:
        try:
            where = incidents.where_from_request(request, status_code)
        except Exception:  # noqa: BLE001 - describing the request must not stop the incident
            logger.exception("Could not describe the failed request")
            where = incidents.Where(
                request_id=request_id_of(request), method=request.method, status=status_code
            )
        return incidents.record_exception(
            "server", exc, culprit=f"{request.method} {where.route}", where=where
        )

    return await run_in_threadpool(record)


async def answer_unexpected(request: Request, exc: Exception) -> JSONResponse:
    """A bug: logged with its traceback, filed as an incident, answered without internals."""
    logger.exception("unhandled error on %s %s", request.method, request.url.path)
    incident = await _record(request, exc, 500)
    return error_response(
        request,
        500,
        {
            "error": "internal_error",
            "detail": "An unexpected error occurred. The administrator can see it under Incidents.",
            "incident": incident,
        },
    )


def install_error_handlers(app: FastAPI) -> None:
    """Register the JSON renderers for :class:`VisioFirmError` and for bugs."""
    from fastapi.exceptions import RequestValidationError

    @app.exception_handler(RequestValidationError)
    async def _handle_invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        """Render FastAPI's own validation failures in the envelope above.

        Left alone, these come back as ``{"detail": [ ... ]}`` -- no ``error``
        code, and ``detail`` a list rather than a sentence. Both clients read
        ``detail`` as a message, so a rejected field reached the user as a
        stringified Python list.
        """
        problems = [
            {
                "field": ".".join(str(part) for part in error.get("loc", ()) if part != "body"),
                "message": error.get("msg", "invalid value"),
            }
            for error in exc.errors()
        ]
        summary = problems[0]["message"] if len(problems) == 1 else f"{len(problems)} fields are invalid"
        if len(problems) == 1 and problems[0]["field"]:
            summary = f"{problems[0]['field']}: {summary}"
        logger.warning("invalid_request on %s %s: %s", request.method, request.url.path, problems)
        return error_response(
            request, 422, {"error": "invalid_request", "detail": summary, "context": {"problems": problems}}
        )

    @app.exception_handler(VisioFirmError)
    async def _handle_known(request: Request, exc: VisioFirmError) -> JSONResponse:
        payload = exc.as_payload()
        if exc.status_code >= 500 and exc.retry_after is None:
            # Raised on purpose, but still the server failing: an administrator wants to see it.
            logger.error("%s on %s %s: %s", exc.code, request.method, request.url.path, exc.detail)
            payload["incident"] = await _record(request, exc, exc.status_code)
        else:
            logger.warning(
                "%s on %s %s: %s",
                exc.code,
                request.method,
                request.url.path,
                exc.detail,
                extra={"context": exc.context},
            )
        return error_response(request, exc.status_code, payload, retry_after=exc.retry_after)

    # Also the request-id middleware's answer; this registration covers anything outside it.
    app.add_exception_handler(Exception, answer_unexpected)
