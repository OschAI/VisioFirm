"""An item's answers as they are stored: what an export takes of them, and the tag that tells two states apart."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence

from pydantic import JsonValue
from typing_extensions import TypedDict

from visiofirm.db.answers import Answer, TimelineItem, TimelineKind
from visiofirm.db.repository import ProjectRepository
from visiofirm.schema.document import ProjectSchemaDocument


class TimelineRow(TypedDict):
    """An event or segment for an export."""

    task: str
    kind: TimelineKind
    label: str
    frame: int
    end_frame: int | None
    values: dict[str, JsonValue]


def timeline_items_for_export(repo: ProjectRepository, video_id: int, fps: float) -> list[TimelineRow]:
    return [
        {
            "task": item.task,
            "kind": item.kind,
            "label": item.label,
            "frame": item.frame,
            "end_frame": item.end_frame,
            "values": dict(item.values),
        }
        for item in repo.answers.timeline(video_id)
    ]


def tag_of(answer: Answer | None, timeline: Sequence[TimelineItem], doc: ProjectSchemaDocument) -> str:
    """The tag of what is stored, also where nobody answered yet."""
    if answer is None:
        return response_etag({}, timeline, doc.version)
    return response_etag(answer.values, timeline, answer.schema_version)


def response_etag(
    values: Mapping[str, JsonValue], timeline: Sequence[TimelineItem], schema_version: int
) -> str:
    material = {
        "values": values,
        "schema_version": schema_version,
        "events": [_told(item) for item in timeline if item.kind == "event"],
        "segments": [
            {**_told(item), "end_frame": item.end_frame} for item in timeline if item.kind == "segment"
        ],
    }
    digest = hashlib.sha1(json.dumps(material, sort_keys=True, default=str).encode()).hexdigest()[:20]
    return f'"{digest}"'


def _told(item: TimelineItem) -> dict[str, object]:
    return {
        "task": item.task,
        "label": item.label,
        "frame": item.frame,
        "values": item.values,
        "confidence": item.confidence,
    }
