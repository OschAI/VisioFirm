"""Wire contracts for team work: a project's rules, assignments, queues and reviews."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from visiofirm.domain import QueueKind, RejectRouting, SkipRouting, Stage
from visiofirm.schemas.base import Schema
from visiofirm.schemas.comments import IssueCategory
from visiofirm.schemas.images import TaskHolder


class AnnotatorSettings(Schema):
    """How several people annotating the same image work together, per project."""

    blind: bool = Field(
        default=True, description="Annotators see no one else's set of an image before submitting their own."
    )


class WorkflowSettings(Schema):
    """How a shared project's work is handed out, reviewed and sent back, per project."""

    overlap: int = Field(
        default=1,
        ge=1,
        le=10,
        description="People who annotate each image, each on their own pass; more than one needs a "
        "project type that compares passes.",
    )
    review: Literal["off", "all", "sample"] = Field(
        default="off",
        description="off: a submitted image is done. all: every one waits for a reviewer. sample: "
        "review_sample percent of them do. Several passes always wait for a reviewer to merge them.",
    )
    review_sample: int = Field(
        default=20, ge=1, le=100, description="Percent of images reviewed, with 'sample'."
    )
    self_review: bool = Field(default=False, description="A reviewer may review their own work.")
    skip: SkipRouting = Field(
        default="requeue",
        description="requeue: a skipped image comes back at the end of the person's queue. others: it "
        "goes to someone else. ignore: it leaves every queue.",
    )
    skip_comment: bool = Field(default=False, description="Skipping needs a reason.")
    reject: RejectRouting = Field(
        default="same",
        description="Where a rejected image goes: back to whoever submitted it (same), to someone "
        "else (others), or to no queue, for the reviewer to fix (none).",
    )
    task_limit: int | None = Field(
        default=None, ge=1, le=1_000_000, description="Images one person may submit in the project."
    )


class AssignmentCreate(Schema):
    """Hand images to people, or back to the pool."""

    images: list[str] = Field(min_length=1, max_length=10_000, description="Filenames.")
    to: list[str] = Field(
        default_factory=list,
        max_length=200,
        description="Usernames. Empty: back to the pool, where anyone may take them.",
    )
    kind: QueueKind = Field(default="annotate", description="To annotate, or to review.")
    split: bool = Field(
        default=False,
        description="Share the images evenly among the people, instead of giving each all of them.",
    )


class AssignmentResult(Schema):
    images: int = Field(description="Images assigned, or returned to the pool.")
    tasks: int = Field(description="Tasks opened: one per image and person.")


class QueueOut(Schema):
    """Your queue in a project."""

    kind: QueueKind
    remaining: int = Field(
        description="Images the queue would hand you, the one you have open included. To annotate: those "
        "assigned to you, begun by you or sent back to you while any is assigned; else also those assigned "
        "to nobody."
    )
    assigned: int = Field(description="Of those, assigned to you by name.")
    submitted: int = Field(description="Images you submitted in this project.")
    task_limit: int | None
    limit_reached: bool


class ImageTask(Schema):
    """One image in the team's workflow, as the caller sees it."""

    image: str
    stage: Stage
    submitted_by: str | None = Field(description="Who submitted it last.")
    assignees: list[TaskHolder]
    claims: list[TaskHolder] = Field(description="Who has it open now, the caller included.")
    can_review: bool = Field(description="The caller may accept or reject it now.")


class NextTask(Schema):
    """The next image of your queue, claimed for you; null when the queue is empty or you reached the limit."""

    image: ImageTask | None
    queue: QueueOut


class SkipRequest(Schema):
    reason: str = Field(default="", max_length=2000, description="Why: posted as a comment on the image.")
    kind: QueueKind = Field(default="annotate", description="The queue to skip it in.")


class ReviewDecision(Schema):
    decision: Literal["accept", "reject"]
    comment: str = Field(
        default="", max_length=10_000, description="Required to reject: filed as an issue on the image."
    )
    category: IssueCategory | None = Field(default=None, description="The rejection's issue category.")
    assignee: str | None = Field(
        default=None, description="Rejecting: give the rework to this username instead of the project's rule."
    )
