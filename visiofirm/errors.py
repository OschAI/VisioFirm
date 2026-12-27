"""Typed error hierarchy.

Failures the application raises on purpose carry an HTTP status and a message
that is safe to show a client.  Anything else is a bug. How both are answered
over HTTP is :mod:`visiofirm.api.errors`.
"""

from __future__ import annotations

from typing import ClassVar

from pydantic import ValidationError


def validation_detail(exc: ValueError) -> object:
    """A pydantic ValidationError's errors as JSON-safe dicts, else the exception text."""
    if isinstance(exc, ValidationError):
        return exc.errors(include_url=False, include_context=False)
    return str(exc)


def problems_in(exc: ValidationError) -> list[str]:
    """Each thing that is wrong, in a line that starts with where unless it is the whole."""
    return [": ".join(filter(None, (".".join(map(str, e["loc"])), e["msg"]))) for e in exc.errors()]


class VisioFirmError(Exception):
    """Base class for every deliberate failure.

    ``detail`` is client-facing. ``context`` is structured data for logs and
    for clients that want to react programmatically; keep secrets out of it.
    """

    status_code: ClassVar[int] = 500
    code: ClassVar[str] = "internal_error"
    # Whether an administrator has something to look at when it is answered with a 5xx: an incident is filed then.
    is_ours: ClassVar[bool] = True
    # Seconds after which the same request may well succeed: sent as ``Retry-After``.
    retry_after: int | None = None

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


class InvalidSettings(VisioFirmError):
    """A setting in the environment or a settings file cannot be used; no value is in ``problems``."""

    code = "invalid_settings"

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


class ValidationFailed(VisioFirmError):
    """Client sent something the domain rejects."""

    status_code = 400
    code = "invalid_request"


class LimitExceeded(ValidationFailed):
    """A hard limit was reached (for example more than 10 custom columns)."""

    status_code = 422
    code = "limit_exceeded"


class NumberTooLarge(ValidationFailed):
    """A number that the database's integers do not hold; in an address it names nothing (``api/errors.py``)."""

    status_code = 422


class UnfitName(ValidationFailed):
    """Nothing new can be called this: the name is too long, or an address with it leads elsewhere."""

    status_code = 422


class IncompleteScope(ValidationFailed):
    """What to change is named by halves, frames without their video for example: nothing is taken for "all"."""

    status_code = 422
    code = "incomplete_scope"


class AuthenticationFailed(VisioFirmError):
    """No credentials, or credentials that do not verify."""

    status_code = 401
    code = "unauthenticated"


class AnotherAccount(AuthenticationFailed):
    """The request is of a page made for somebody else than who is signed in now: nothing of it was done."""

    code = "another_account"

    def __init__(self) -> None:
        super().__init__("This page is another person's: somebody else is signed in now")


class WrongCredential(AuthenticationFailed):
    """The password or passkey a signed-in person gave is not right; their session is as it was."""

    code = "wrong_credential"


class TooManyAttempts(AuthenticationFailed):
    """Too many wrong passwords or codes: the next try has to wait ``context["retry_after"]`` seconds."""

    status_code = 429
    code = "too_many_attempts"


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


class AlreadyStored(Conflict):
    """The database has a row like this one: somebody stored it after this request looked."""


class ProjectArchived(Conflict):
    """The project is archived: it can be read, unarchived, transferred or deleted, nothing else."""

    code = "archived"


class ClassesLocked(Conflict):
    """The class list is locked for the caller: nothing was changed.

    ``context`` has the ``changes`` refused, and with ``can_ask`` each can be asked for as it is
    (``POST /projects/{name}/classes/requests``); ``decided_by`` says who decides.
    """

    code = "classes_locked"

    @property
    def changes(self) -> list[dict[str, object]]:
        """The changes refused, each as ``request_class_change`` takes it."""
        found = self.context.get("changes")
        return [dict(change) for change in found] if isinstance(found, list) else []


class FramesChanged(Conflict):
    """Somebody saved some of these frames since they were read: ``context["frames"]``. Nothing was stored."""

    code = "frames_changed"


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


class EndpointFailed(InferenceFailed):
    """The language model of somebody's LLM endpoint did not answer, or not as one does. This server is well."""

    status_code = 502
    code = "endpoint_failed"
    is_ours = False


class NothingThere(ValidationFailed):
    """Where a person pointed there is nothing to take; ``detail`` says what to do instead."""

    status_code = 422
    code = "nothing_there"


class AllLeftOut(VisioFirmError):
    """A run had pictures to do and did none of them; what kept it from each one is in ``detail``."""

    status_code = 422
    code = "all_left_out"


class ModelUnavailable(InferenceFailed):
    """A model cannot run here at all: its package or its weights are missing."""


class NotInstalled(ModelUnavailable):
    """The packages of a model are not installed. This server is well: ``detail`` has the command."""

    status_code = 501
    code = "not_installed"
    is_ours = False


class OutOfGpuMemory(InferenceFailed):
    """The graphics card is full. The same work can go on on the CPU."""

    status_code = 503
    code = "cuda_oom"

    def __init__(self, detail: str = "The GPU ran out of memory.", **context: object) -> None:
        super().__init__(
            detail, **{"hint": "run it again on the CPU, or close what else uses the card", **context}
        )


class DatabaseBusy(VisioFirmError):
    """Another writer held the database for longer than a request waits."""

    status_code = 503
    code = "database_busy"
    retry_after = 1


class StorageUnavailable(VisioFirmError):
    """The object storage that keeps the media failed or did not answer."""

    status_code = 503
    code = "storage_unavailable"
    retry_after = 5


# What stops work on a project's files whatever the file: the next one would fail as well.
NO_FILES = (StorageFull, StorageUnavailable)
# The same of the model that looks at them.
NO_MODEL = (ModelUnavailable, OutOfGpuMemory)


class PluginIncomplete(VisioFirmError):
    """An installed plugin lacks something this version calls: the server does not start with it."""

    code = "plugin_incomplete"


class Unreachable(VisioFirmError):
    """Raised by the SDK: the server refused the connection, timed out, or answered 502-504 to every retry."""

    status_code = 503
    code = "unreachable"


# What a refused If-Match means to a script: someone changed the data since it was read.
Stale = PreconditionFailed
