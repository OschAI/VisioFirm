"""What the other contracts build on: the base class, shared field types, and answers any route may give."""

from __future__ import annotations

from typing import Annotated, Literal, TypeVar

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, JsonValue
from pydantic.json_schema import SkipJsonSchema

Confidence = Annotated[float, Field(ge=0.0, le=1.0)]
# How sure a detector has to be of an object where nobody says otherwise, in every interface.
BOX_THRESHOLD = 0.2


class Schema(BaseModel):
    """Base: reject unknown fields on input so typos surface as 422s.

    A minimum length, even of 0, has pydantic check that a text is whole: half of a surrogate pair is a
    422 too, and not an error of the database.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True, str_min_length=0)


T = TypeVar("T")
M = TypeVar("M", bound=BaseModel)


def _said(value: object) -> object:
    """Runs only on what was sent: a field that is left out is not asked."""
    if value is None:
        raise ValueError("It needs a value, not null; leave it out to keep the one it has")
    return value


# A field of a change to what always has a value: left out it stays, which reads as None here, and null is refused.
Kept = Annotated[T | SkipJsonSchema[None], BeforeValidator(_said)]


def changed(current: M, changes: M) -> M:
    """``current`` with the fields ``changes`` was given; one left out keeps its value, None is a value."""
    given = changes.model_fields_set
    return current.model_copy(update={name: value for name, value in changes if name in given})


class ErrorResponse(Schema):
    error: str = Field(description="Stable machine-readable code.")
    detail: str
    context: dict[str, object] | None = None
    request_id: str = Field(
        description="The request's id, also in the X-Request-ID header; the server's log has it on every line."
    )
    incident: str | None = Field(
        default=None, description="Set for unexpected failures; quote it in bug reports."
    )


class JobCounts(Schema):
    done: int = Field(ge=0)
    total: int = Field(ge=0)
    items: str | None = Field(default=None, description="What is counted: 'images', 'frames'.")


class JobStatus(Schema):
    id: str
    kind: str
    target: str | None = Field(
        default=None,
        description="What the job works on, e.g. 'preannotate:<project>'; one live job per target.",
    )
    state: Literal["pending", "running", "completed", "failed", "cancelled"]
    progress: float = Field(ge=0.0, le=100.0)
    detail: str | None = Field(
        default=None, description="What it is doing, or why it failed, in words to show."
    )
    result: dict[str, JsonValue] | None = Field(
        default=None,
        description="What the finished job reported: counters and identifiers, e.g. "
        "{'processed': 12, 'by_class': {'car': 30}} or a bulk action's counts and export link.",
    )
    request_id: str | None = Field(default=None, description="The request that started the job.")
    started_at: float | None = Field(default=None, description="When a worker started it, in Unix seconds.")
    eta_s: float | None = Field(default=None, description="Seconds left at the pace so far, while it runs.")
    counts: JobCounts | None = None
    error_code: str | None = Field(
        default=None, description="Why it failed: an error code such as 'cuda_oom' or 'internal_error'."
    )
    incident: str | None = Field(
        default=None,
        description="The incident an unexpected failure was filed under, for the administrator.",
    )


class Deleted(Schema):
    deleted: int
    dry_run: bool = False
    would_delete: int | None = None


class Health(Schema):
    status: str
    version: str


class Saved(Schema):
    """Acknowledgement for a write with nothing else to report."""

    saved: bool = True
