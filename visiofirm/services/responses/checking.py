"""Whether an answer fits the project's schema: its item fields, and a video's events and segments."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic import JsonValue

from visiofirm.core.fields import AttributeDef, clean_value, fill_defaults, is_empty, missing_required
from visiofirm.db.answers import TimelineItem, TimelineKind
from visiofirm.db.columns.items import ItemKind
from visiofirm.schema.document import ProjectSchemaDocument, TaskDoc
from visiofirm.schemas.labels import ItemResponseSave, TimelineItemIn, ValidationIssue

# What a draft may lack.
_INCOMPLETE = frozenset({"required", "count_mismatch"})


@dataclass(frozen=True, slots=True)
class Checked:
    """An answer with the values that fit, defaults filled in, and what is wrong with it."""

    values: dict[str, JsonValue]
    timeline: list[TimelineItem]
    issues: list[ValidationIssue]


def _blocking(
    code: str, message: str, *, field: str | None = None, task: str | None = None, label: str | None = None
) -> ValidationIssue:
    return ValidationIssue(
        severity="blocking", code=code, message=message, field=field, task=task, label=label
    )


@dataclass(frozen=True, slots=True)
class _Sent:
    kind: TimelineKind
    item: TimelineItemIn


class _Refused(Exception):
    """An event or segment that cannot be stored, and why."""

    def __init__(self, issue: ValidationIssue) -> None:
        super().__init__(issue.message)
        self.issue = issue


def evaluate(
    doc: ProjectSchemaDocument,
    item_kind: ItemKind,
    meta: Mapping[str, JsonValue],
    body: ItemResponseSave,
    *,
    draft: bool = False,  # it can be incomplete
) -> Checked:
    values, issues = _checked_values(doc.fields, body.values, meta=meta, unknown="unknown_field")
    timeline: list[TimelineItem] = []
    if item_kind == "video":
        events = [_Sent("event", item) for item in body.events]
        for sent in [*events, *(_Sent("segment", item) for item in body.segments)]:
            try:
                timeline.append(_checked_item(doc, sent.item, sent.kind, issues))
            except _Refused as refused:
                issues.append(refused.issue)
    elif body.events or body.segments:
        issues.append(_blocking("timeline_on_image", "Events and segments are only for video items"))
    issues += _miscounted(doc.fields, values, timeline)
    if draft:
        for issue in issues:
            if issue.code in _INCOMPLETE:
                issue.severity = "warning"
    return Checked(values, timeline, issues)


# ---------------------------------------------------------------------- values
# What a value of no field is, by the code it is refused with.
_UNKNOWN = {"unknown_field": "Unknown item field", "unknown_attribute": "Unknown attribute"}


def _checked_values(
    fields: Sequence[AttributeDef],
    sent: Mapping[str, JsonValue],
    *,
    unknown: str,
    meta: Mapping[str, JsonValue] | None = None,
) -> tuple[dict[str, JsonValue], list[ValidationIssue]]:
    by_key = {defn.key: defn for defn in fields}
    values: dict[str, JsonValue] = {}
    issues: list[ValidationIssue] = []
    for key, value in sent.items():
        defn = by_key.get(key)
        if defn is None:
            issues.append(_blocking(unknown, f"{_UNKNOWN[unknown]} '{key}'", field=key))
        elif not is_empty(defn, value):
            try:
                values[key] = clean_value(defn, value)
            except ValueError as exc:
                issues.append(_blocking("invalid_value", f"{key}: {exc}", field=key))
    fill_defaults(fields, values, meta)
    lacking = missing_required(fields, values)
    issues += [_blocking("required", f"{key} is required", field=key) for key in lacking]
    return values, issues


def _miscounted(
    fields: Sequence[AttributeDef], values: Mapping[str, JsonValue], timeline: Sequence[TimelineItem]
) -> list[ValidationIssue]:
    """The counts that are not those of the events they are derived from."""
    events = Counter(item.task for item in timeline if item.kind == "event")
    issues = []
    for defn in fields:
        said = values.get(defn.key)
        if defn.derive is None or isinstance(said, bool) or not isinstance(said, (int, float)):
            continue
        task = defn.derive.task
        if int(said) != events[task]:
            message = f"{defn.key} is {int(said)} but the event task '{task}' has {events[task]} event(s)"
            issue = _blocking("count_mismatch", message, field=defn.key, task=task)
            if defn.derive.mode != "must_match":
                issue.severity = "warning"
            issues.append(issue)
    return issues


# -------------------------------------------------------------------- timeline
def _checked_item(
    doc: ProjectSchemaDocument, item: TimelineItemIn, kind: TimelineKind, issues: list[ValidationIssue]
) -> TimelineItem:
    """An event or segment as it is stored; what is wrong with its values goes to ``issues``."""
    task = _task_of(doc, item, kind)
    attributes = next((c.attributes for c in task.classes if c.name == item.label), None)
    if attributes is None:
        message = f"Task '{task.key}' has no class '{item.label}'"
        raise _Refused(_blocking("unknown_label", message, task=task.key, label=item.label))
    end = _end_of(item, task) if kind == "segment" else None
    values, wrong = _checked_values(attributes, item.values, unknown="unknown_attribute")
    issues += [issue.model_copy(update={"task": task.key, "label": item.label}) for issue in wrong]
    return TimelineItem(
        task=task.key,
        kind=kind,
        label=item.label,
        frame=item.frame,
        end_frame=end,
        values=values,
        origin=item.origin,
        confidence=item.confidence,
        run_id=item.run_id,
    )


def _task_of(doc: ProjectSchemaDocument, item: TimelineItemIn, kind: TimelineKind) -> TaskDoc:
    """The task an event or segment names, else the only one that it can be of."""
    if item.task is None:
        of_kind = [task for task in doc.tasks if task.type == kind]
        having_it = [task for task in of_kind if any(c.name == item.label for c in task.classes)]
        for found in (having_it, of_kind):
            if len(found) == 1:
                return found[0]
        raise _Refused(
            _blocking("missing_task", f"Name the {kind} task for '{item.label}'", label=item.label)
        )
    task = next((task for task in doc.tasks if task.key == item.task), None)
    if task is None:
        message = f"Unknown task '{item.task}'"
        raise _Refused(_blocking("unknown_task", message, task=item.task, label=item.label))
    if task.type != kind:
        message = f"Task '{task.key}' is a {task.type} task, not {kind}"
        raise _Refused(_blocking("wrong_task_type", message, task=task.key, label=item.label))
    return task


def _end_of(segment: TimelineItemIn, task: TaskDoc) -> int:
    if segment.end_frame is None or segment.end_frame <= segment.frame:
        message = "A segment needs an end_frame greater than frame"
        raise _Refused(_blocking("invalid_span", message, task=task.key, label=segment.label))
    return segment.end_frame
