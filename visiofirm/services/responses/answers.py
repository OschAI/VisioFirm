"""An item's answers as clients read them, and what a save of others would be told."""

from __future__ import annotations

from visiofirm.db.answers import TimelineItem
from visiofirm.db.repository import ProjectRepository
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.labels import (
    ItemResponseOut,
    ItemResponseSave,
    ResponseValidation,
    TimelineItemIn,
    TimelineItemOut,
)
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.responses.checking import evaluate
from visiofirm.services.responses.items import ItemRef, check_set, item_ref
from visiofirm.services.responses.stored import tag_of


def get_response(
    repo: ProjectRepository, item_id: int, *, set_id: int = 0, user_id: int | None = None
) -> ItemResponseOut:
    item = item_ref(repo, item_id)
    check_set(repo, item, set_id, user_id=user_id)
    return out_response(repo, item, set_id, read_schema(repo))


def validate_response(
    repo: ProjectRepository,
    item_id: int,
    body: ItemResponseSave,
    *,
    set_id: int = 0,
    user_id: int | None = None,
) -> ResponseValidation:
    item = item_ref(repo, item_id)
    check_set(repo, item, set_id, user_id=user_id)
    doc = read_schema(repo)
    issues = evaluate(doc, item.kind, item.meta, body).issues
    return ResponseValidation(
        valid=not any(issue.severity == "blocking" for issue in issues),
        schema_version=doc.version,
        issues=issues,
    )


def out_response(
    repo: ProjectRepository, item: ItemRef, set_id: int, doc: ProjectSchemaDocument, *, draft: bool = False
) -> ItemResponseOut:
    """What is stored of an item, and what is wrong with it by the schema ``doc``."""
    answer = repo.answers.get(item.kind, item.item_id, set_id)
    timeline = repo.answers.timeline(item.item_id) if item.kind == "video" else []
    values = dict(answer.values) if answer else {}
    events = [found for found in timeline if found.kind == "event"]
    segments = [found for found in timeline if found.kind == "segment"]
    sent = ItemResponseSave(
        values=values, events=[_as_sent(e) for e in events], segments=[_as_sent(s) for s in segments]
    )
    return ItemResponseOut(
        item_id=item.item_id,
        kind=item.kind,
        set_id=set_id,
        values=values,
        fields=values,
        events=[_timeline_out(event, item.fps) for event in events],
        segments=[_timeline_out(segment, item.fps) for segment in segments],
        schema_version=answer.schema_version if answer else doc.version,
        current_schema_version=doc.version,
        etag=tag_of(answer, timeline, doc),
        origin=answer.origin if answer else None,
        confidence=answer.confidence if answer else None,
        run_id=answer.run_id if answer else None,
        updated_at=answer.updated_at.isoformat() if answer and answer.updated_at else None,
        meta=item.meta,
        validation=evaluate(doc, item.kind, item.meta, sent, draft=draft).issues,
    )


def _as_sent(item: TimelineItem) -> TimelineItemIn:
    return TimelineItemIn.model_validate(
        {
            "task": item.task,
            "label": item.label,
            "frame": item.frame,
            "end_frame": item.end_frame,
            "values": item.values,
        }
    )


def _timeline_out(item: TimelineItem, fps: float) -> TimelineItemOut:
    end = item.end_frame
    return TimelineItemOut(
        id=item.item_id,
        task=item.task,
        kind=item.kind,
        label=item.label,
        frame=item.frame,
        end_frame=end,
        seconds=round(item.frame / fps, 3) if fps > 0 else 0.0,
        end_seconds=round(end / fps, 3) if fps > 0 and end is not None else None,
        values=dict(item.values),
        schema_version=item.schema_version,
        origin=item.origin,
        confidence=item.confidence,
        run_id=item.run_id,
    )
