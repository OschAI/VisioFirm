"""Storing an item's answers.

One row per item and annotation set (set 0 is the final answer), and one per event or segment of a video.
The answer is checked against the schema and the tag the client read, and the item's custom columns are
brought up to date, in one transaction.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from visiofirm import events
from visiofirm.core.actor import current as current_actor
from visiofirm.db import Connection
from visiofirm.db.answers import Answer, TimelineItem
from visiofirm.db.columns.stored import refresh_items
from visiofirm.db.item_meta import changing_items
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import get_run
from visiofirm.errors import ValidationFailed
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.labels import ItemResponseOut, ItemResponseSave, ValidationIssue
from visiofirm.services.etags import check_tag
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.responses.answers import out_response
from visiofirm.services.responses.checking import Checked, evaluate
from visiofirm.services.responses.items import ItemRef, check_set, item_kind, item_ref
from visiofirm.services.responses.stored import response_etag, tag_of
from visiofirm.services.responses.timeline_runs import with_runs


def save_response(
    repo: ProjectRepository,
    item_id: int,
    body: ItemResponseSave,
    *,
    set_id: int = 0,
    if_match: str | None = None,
    draft: bool = False,
    user_id: int | None = None,
) -> ItemResponseOut:
    """Replace an item's answers, unless they changed since ``if_match``; a ``draft`` can be incomplete."""
    with changing_items([(item_kind(repo), item_id)]) as conn:
        item = item_ref(repo, item_id)
        check_set(repo, item, set_id, user_id=user_id, write=True)
        if body.run_id is not None:
            get_run(repo.project_scope, body.run_id)
        if item.kind == "video":
            repo.tasks.hold(conn)  # its events and segments name them
        doc = read_schema(repo)  # held, the item is not fitted to another schema before this is stored
        checked = evaluate(doc, item.kind, item.meta, body, draft=draft)
        _refuse_blocking(checked.issues)
        _store(conn, repo, item, set_id, body, checked, doc, if_match)
        refresh_items(conn, repo.project_scope, item.kind, [item_id])
        stored = out_response(repo, item, set_id, doc, draft=draft)
    events.emit(
        "response.updated",
        project_id=repo.project_id,
        target=str(item_id),
        item_kind=item.kind,
        set=set_id,
        draft=draft,
        tasks=sorted({found.task for found in checked.timeline}),
    )
    return stored


def _refuse_blocking(issues: Sequence[ValidationIssue]) -> None:
    first = next((issue for issue in issues if issue.severity == "blocking"), None)
    if first is not None:
        raise ValidationFailed(
            f"Response validation failed on {first.field or first.label or 'the answer'}: {first.message}",
            issues=[issue.model_dump(mode="json") for issue in issues],
        )


def _store(
    conn: Connection,
    repo: ProjectRepository,
    item: ItemRef,
    set_id: int,
    body: ItemResponseSave,
    checked: Checked,
    doc: ProjectSchemaDocument,
    if_match: str | None,
) -> None:
    version = body.schema_version if body.schema_version is not None else doc.version
    if version > doc.version:
        raise ValidationFailed(
            "The response names a schema version newer than the project's", schema_version=version
        )
    before = repo.answers.timeline(item.item_id) if item.kind == "video" else []
    there = repo.answers.get(item.kind, item.item_id, set_id)
    check_tag(tag_of(there, before, doc), if_match, "This response changed since you read it")
    origin = body.origin or current_actor().origin
    timeline, made = with_runs(conn, repo, checked.timeline, before=before, of_all=body.run_id, origin=origin)
    run_id = body.run_id or made or _still_named(there, timeline)
    answer = Answer(
        values=checked.values,
        schema_version=version,
        origin=origin,
        confidence=body.confidence,
        run_id=run_id,
    )
    etag = response_etag(checked.values, checked.timeline, version)
    repo.answers.put(
        conn, item.kind, item.item_id, answer, etag=etag, set_id=set_id, replacing=there is not None
    )
    if item.kind == "image":
        repo.project_scope.touch(conn, [item.item_id])
        return
    timeline = [replace(found, origin=found.origin or origin, schema_version=version) for found in timeline]
    repo.answers.replace_timeline(conn, item.item_id, timeline, before=before)


def _still_named(there: Answer | None, timeline: Sequence[TimelineItem]) -> str | None:
    """The run that the stored answer names, while there is something of it."""
    return there.run_id if there and there.run_id in {found.run_id for found in timeline} else None
