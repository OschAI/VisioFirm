"""How a failure is answered over HTTP: the handlers that render :mod:`visiofirm.errors`.

A deliberate failure is told to the client as it is.  Anything else is a bug:
it is logged with a full traceback, filed as an incident
(:mod:`visiofirm.observability.incidents`) and the client is told only the
incident's id. Every error envelope carries the request's id too, as does its
``X-Request-ID`` header.
That keeps ``detail=str(e)`` -- which used to leak SQL, filesystem paths and
stack internals straight into HTTP responses -- out of the API surface while
leaving every traceback greppable in the logs.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from visiofirm.core.scratch import full_disk
from visiofirm.errors import (
    AuthenticationFailed,
    NotFound,
    NumberTooLarge,
    ValidationFailed,
    VisioFirmError,
)
from visiofirm.observability.context import HEADER, current_request_id, new_request_id
from visiofirm.observability.incidents import places, recording
from visiofirm.schemas.base import ErrorResponse

logger = logging.getLogger(__name__)
Documented = dict[int | str, dict[str, object]]
ErrorPage = Callable[[Request, int, str], Response]  # of a status and what to tell the person
_FRAMEWORK_CODES = {404: NotFound.code, 405: "method_not_allowed"}
_NO_ID = 2**31  # an id is an integer of PostgreSQL's, of four bytes


def refusals(*errors: type[VisioFirmError]) -> Documented:
    """What a route's ``responses`` say of the errors it may answer, beside those that any route may."""
    codes: dict[int, list[str]] = {}
    for error in errors:
        codes.setdefault(error.status_code, []).append(f"`{error.code}`")
    return {
        status: {
            "model": ErrorResponse,
            "description": f"Refused; `error` is {', '.join(dict.fromkeys(said))}.",
        }
        for status, said in codes.items()
    }


def request_id_of(request: Request) -> str:
    """The id the request-id middleware gave this request."""
    return request.scope.get("state", {}).get("request_id") or current_request_id() or new_request_id()


def error_response(
    request: Request, status_code: int, payload: dict[str, object], *, retry_after: int | None = None
) -> JSONResponse:
    """The error envelope, with the request id in the body and the ``X-Request-ID`` header."""
    request_id = request_id_of(request)
    return JSONResponse(
        status_code=status_code,
        content={**payload, "request_id": request_id},
        headers={HEADER: request_id} | ({} if retry_after is None else {"Retry-After": str(retry_after)}),
    )


def _names_nothing(request: Request) -> bool:
    """Whether a number in the address is larger than any id. ``7.0`` is taken for a 7 there too."""
    route = request.scope.get("route")
    if not isinstance(route, APIRoute):
        return False
    numbers = [field.name for field in route.dependant.path_params if field.field_info.annotation is int]
    return any(abs(float(request.path_params[name])) >= _NO_ID for name in numbers)


async def _record(request: Request, exc: Exception, status_code: int) -> str:
    """File the error as a server incident, off the event loop; its id."""

    def record() -> str:
        try:
            where = places.where_from_request(request, status_code)
        except Exception:  # describing the request must not stop the incident
            logger.exception("Could not describe the failed request")
            where = places.Where(request_id=request_id_of(request), method=request.method, status=status_code)
        return recording.record_exception(
            "server", exc, culprit=f"{request.method} {where.route}", where=where
        )

    return await run_in_threadpool(record)


async def _answer_known(request: Request, exc: VisioFirmError) -> JSONResponse:
    """A failure in its own words; an incident too where it is the server that fails."""
    payload = exc.as_payload()
    if exc.status_code >= 500 and exc.is_ours and exc.retry_after is None:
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


async def answer_unexpected(request: Request, exc: Exception) -> JSONResponse:
    """A bug: logged with its traceback, filed as an incident, answered without internals.

    A full disk is none, wherever it was met, and is answered as what it is.
    """
    if full := full_disk(exc):
        return await _answer_known(request, full)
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


def _opens_a_page(request: Request) -> bool:
    """Whether a person is to see the answer: a browser going to a page, not a script or a page's own request."""
    return (
        request.method == "GET"
        and not request.url.path.startswith("/api/")
        and "text/html" in request.headers.get("accept", "")
    )


def install_error_handlers(app: FastAPI, page: ErrorPage) -> None:
    """Register the renderers of failures: JSON, and ``page`` for a person whose browser opens an address."""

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

    @app.exception_handler(HTTPException)
    async def _handle_framework(request: Request, exc: HTTPException) -> Response:
        """The framework's own refusals: a body that cannot be read, no such address, another method."""
        if full := full_disk(exc):  # a large file of a form waits on the disk
            return await _answer_known(request, full)
        logger.warning("%s on %s %s: %s", exc.status_code, request.method, request.url.path, exc.detail)
        code = _FRAMEWORK_CODES.get(exc.status_code, ValidationFailed.code)
        answer: Response = error_response(request, exc.status_code, {"error": code, "detail": exc.detail})
        if _opens_a_page(request):
            answer = page(request, exc.status_code, exc.detail)
        answer.headers.update(exc.headers or {})
        return answer

    @app.exception_handler(VisioFirmError)
    async def _handle_known(request: Request, exc: VisioFirmError) -> Response:
        if isinstance(exc, AuthenticationFailed) and _opens_a_page(request):
            wanted = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            return RedirectResponse(f"/auth/login?next={quote(wanted, safe='/')}", status_code=303)
        if isinstance(exc, NumberTooLarge) and _names_nothing(request):
            exc = NotFound("Nothing has the number in this address")
        answer = await _answer_known(request, exc)
        return page(request, exc.status_code, exc.detail) if _opens_a_page(request) else answer

    # Also the request-id middleware's answer; this registration covers anything outside it.
    app.add_exception_handler(Exception, answer_unexpected)
