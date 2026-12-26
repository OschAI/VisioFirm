"""The events a webhook may ask for, by name or by a glob such as ``annotations.*``."""

from __future__ import annotations

import fnmatch
import re

from visiofirm.errors import ValidationFailed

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
    # Video tracks, and model runs that ended
    "track.created",
    "track.updated",
    "track.deleted",
    "tracking.completed",
    "preannotation.completed",
    "ocr.completed",
    "depth.completed",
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
