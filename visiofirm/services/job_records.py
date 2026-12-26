"""A job as Redis keeps it: a hash of text, where an empty one stands for ``None``."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import get_args

from pydantic import JsonValue

from visiofirm.services.jobs import Job, JobState, Right


def dump_job(job: Job) -> dict[str, str]:
    return {
        "id": job.id,
        "kind": job.kind,
        "key": job.key,
        "state": str(job.state),
        "progress": str(job.progress),
        "detail": job.detail or "",
        "result": json.dumps(None if job.result is None else dict(job.result)),
        "created_at": str(job.created_at),
        "started_at": _text(job.started_at),
        "finished_at": _text(job.finished_at),
        "owner_id": _text(job.owner_id),
        "token_id": _text(job.token_id),
        "project": job.project or "",
        "right": job.right or "",
        "request_id": job.request_id or "",
        "done": _text(job.done),
        "total": _text(job.total),
        "items": job.items or "",
        "error_code": job.error_code or "",
        "incident": job.incident or "",
    }


def load_job(record: Mapping[str, str]) -> Job:
    return Job(
        id=record["id"],
        kind=record["kind"],
        key=record["key"],
        state=JobState(record["state"]),
        progress=_number(record, "progress") or 0.0,
        detail=record.get("detail") or None,
        result=_result(record),
        created_at=_number(record, "created_at") or 0.0,
        started_at=_number(record, "started_at"),
        finished_at=_number(record, "finished_at"),
        owner_id=_count(record, "owner_id"),
        token_id=_count(record, "token_id"),
        project=record.get("project") or None,
        right=_right(record),
        request_id=record.get("request_id") or None,
        done=_count(record, "done"),
        total=_count(record, "total"),
        items=record.get("items") or None,
        error_code=record.get("error_code") or None,
        incident=record.get("incident") or None,
    )


def _text(number: float | None) -> str:
    return "" if number is None else str(number)


def _number(record: Mapping[str, str], name: str) -> float | None:
    return float(record[name]) if record.get(name) else None


def _count(record: Mapping[str, str], name: str) -> int | None:
    return int(record[name]) if record.get(name) else None


def _result(record: Mapping[str, str]) -> dict[str, JsonValue] | None:
    try:
        found: JsonValue = json.loads(record.get("result") or "null")
    except json.JSONDecodeError:
        return None
    return found if isinstance(found, dict) else None


def _right(record: Mapping[str, str]) -> Right | None:
    """What it needs; a job queued by an earlier version does not say, and most of them write."""
    known: dict[str, Right | None] = {"": None, **{right: right for right in get_args(Right)}}
    return known.get(record.get("right", "write"), "write")
