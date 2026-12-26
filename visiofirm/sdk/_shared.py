"""Request bodies and upload plans the sync and async clients build the same way."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Literal, TypeVar

from pydantic import BaseModel, JsonValue
from pydantic_core import to_jsonable_python
from typing_extensions import TypedDict

from visiofirm.core.fields import AttributeDef
from visiofirm.core.portions import chunked
from visiofirm.errors import ValidationFailed, VisioFirmError
from visiofirm.schemas.base import JobStatus
from visiofirm.schemas.classes import TaskCreate
from visiofirm.schemas.uploads import UploadStatus
from visiofirm.sdk._http import Json

T = TypeVar("T")


# A part of a multipart body: its field, and the name and content of its file.
OpenFile = tuple[str, tuple[str, IO[bytes]]]


class Unset:
    """Marks an argument the caller left out, where ``None`` means clear."""


UNSET = Unset()

# The browser's sizes: files up to this travel whole in batches, bigger ones in chunks of it.
UPLOAD_CHUNK_BYTES = 8 * 1024 * 1024
UPLOAD_BATCH_FILES = 50
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".avif"}
PAGE_SIZE = 200
# The job states that do not change any more.
TERMINAL = frozenset({"completed", "failed", "cancelled"})

Order = Literal["id", "-id", "name", "-name"] | str
# ``True`` draws a progress bar on the terminal; a function is called with (done, total).
Progress = bool | Callable[[int, int], None]
# The same while waiting for a job; a function is called with each status polled.
JobProgress = bool | Callable[[JobStatus], None]


class Where(TypedDict, total=False):
    """Which images: every key narrows it, as the image browser's filters do."""

    status: Literal["done", "pre_annotated", "unannotated"]
    annotated: bool
    predicted: bool
    reviewed: bool
    has_class: str
    min_confidence: float
    max_confidence: float
    min_boxes: int
    max_boxes: int
    flagged: bool
    origin: str
    search: str
    # Workflow stage and dataset split.
    stage: str
    split: str
    # Only what your own queue holds.
    queue: Literal["annotate", "review"]
    # OCR: images with a transcription containing this text.
    text: str
    # Structured filter tree: rules on class, attribute, tag, annotator,
    # reviewer, status, confidence, agreement, comments, size, origin, updated,
    # similarity and nested AND/OR/NOT groups (same shape as the filter= JSON).
    filter: Mapping[str, JsonValue]


# ``Where`` completes the filters that have a name; ``col.<key>`` and ``attr.<key>`` are the project's own.
Filters = Where | Mapping[str, Json]


def where_of(
    where: Filters | None, annotated: bool | None
) -> dict[str, str | int | float | bool | list[str]]:
    """The filters as query parameters; ``annotated`` is the 1.6 keyword.

    Custom column filters use ``col.<key>__gte=2`` keys (or ``col.<key>=value``).
    The structured ``filter`` tree travels as JSON, and so does a column with a
    list, whose values may have commas in them.
    """
    found: dict[str, str | int | float | bool | list[str]] = {}
    trees: list[JsonValue] = []
    for key, value in (where or {}).items():
        if value is None:
            continue
        if key.startswith("col.") and isinstance(value, (list, tuple)):
            trees.append({"key": key, "value": list(value)})
        elif isinstance(value, (dict, list)):
            found[key] = json.dumps(value, separators=(",", ":"))
        elif isinstance(value, (str, int, float)):
            found[key] = value
        else:
            found[key] = [str(item) for item in value] if isinstance(value, Iterable) else str(value)
    if trees:
        given = found.get("filter")
        sent = [str(given)] if given is not None else []
        found["filter"] = sent + [json.dumps(tree, separators=(",", ":")) for tree in trees]
    if annotated is not None:
        found["annotated"] = annotated
    return found


def bulk_body(
    action: str,
    *,
    images: Iterable[str] | None = None,
    filter_spec: Mapping[str, JsonValue] | None = None,
    params: Mapping[str, JsonValue] | None = None,
) -> dict[str, JsonValue]:
    """The JSON body of ``POST /images/bulk`` for the sync and async clients."""
    body: dict[str, JsonValue] = {
        "action": action,
        "images": listed(images),
        "filter": dict(filter_spec) if filter_spec is not None else None,
    }
    for key, value in (params or {}).items():
        if value is not None:
            body[key] = value
    return body


def listed(items: Iterable[T] | None) -> list[T] | None:
    """An optional filter as JSON: None (match everything) stays None."""
    return None if items is None else list(items)


def scope(
    images: Iterable[str] | None,
    annotation_ids: Iterable[int] | None,
    classes: Iterable[str] | None,
    *,
    kind: str,
    origin: str | None,
    run_id: str | None,
    dry_run: bool,
) -> dict[str, JsonValue]:
    """The JSON body of a bulk change; an omitted filter matches everything."""
    return {
        "images": listed(images),
        "annotation_ids": listed(annotation_ids),
        "classes": listed(classes),
        "kind": kind,
        "origin": origin,
        "run_id": run_id,
        "dry_run": dry_run,
    }


def export_body(
    fmt: str | None,
    *,
    tasks: Mapping[str, str] | None = None,
    ref: str | None,
    images: Iterable[str] | None,
    videos: Iterable[str] | None,
    splits: Mapping[str, float] | None,
    extract_frames: bool,
    semantic: bool,
    unannotated: bool = False,
) -> dict[str, JsonValue]:
    split = dict(splits or {"train": 100.0})
    return {
        # Each task its own format, or one for every task.
        "format": None if tasks else (fmt or "").upper(),
        "tasks": {key: value.upper() for key, value in tasks.items()} if tasks else None,
        "ref": ref,
        "images": listed(images),
        "videos": listed(videos),
        "split_choices": list(split),
        "split_ratios": dict(split),
        "extract_frames": extract_frames,
        "semantic": semantic,
        "unannotated": unannotated,
    }


def task_bodies(tasks: Iterable[TaskCreate | Mapping[str, object]] | None) -> list[JsonValue] | None:
    """A Multi-task project's tasks as JSON, each also as a dict; a preset has none."""
    if tasks is None:
        return None
    return [TaskCreate.model_validate(task).model_dump(mode="json") for task in tasks]


def attribute_bodies(
    attributes: Mapping[str, Iterable[AttributeDef | Mapping[str, object]]],
) -> dict[str, JsonValue]:
    """The attributes of each class as JSON, each also given as a dict."""
    return {
        name: [
            AttributeDef.model_validate(defn).model_dump(mode="json", exclude_defaults=True) for defn in defs
        ]
        for name, defs in attributes.items()
    }


def preannotate_body(
    *,
    mode: str,
    model: str,
    device: str,
    box_threshold: float,
    segmenter: str,
    images: Iterable[str] | None,
    classes: Iterable[str] | None,
    prompt_map: Mapping[str, str] | None,
    task: str | None = None,
    engine: str = "auto",
    languages: Iterable[str] | None = None,
    granularity: str = "line",
) -> dict[str, JsonValue]:
    return {
        "mode": mode,
        "model": model,
        "device": device,
        "box_threshold": box_threshold,
        "segmenter": segmenter,
        "images": listed(images),
        "classes": listed(classes),
        "prompt_map": dict(prompt_map) if prompt_map is not None else None,
        "task": task,
        "engine": engine,
        "languages": listed(languages),
        "granularity": granularity,
    }


def ocr_body(
    *,
    region: Mapping[str, JsonValue] | Sequence[float] | None,
    engine: str,
    languages: Iterable[str] | None,
    granularity: str,
    task: str | None,
) -> dict[str, JsonValue]:
    """The JSON body of a synchronous OCR read; a four-number region is a bbox."""
    if region is None:
        region_json: JsonValue = None
    elif isinstance(region, Mapping):
        region_json = dict(region)
    else:
        values = list(region)
        if len(values) != 4:
            raise ValidationFailed("A region bbox needs [x, y, width, height]")
        region_json = {"bbox": [float(v) for v in values]}
    return {
        "region": region_json,
        "engine": engine,
        "languages": listed(languages),
        "granularity": granularity,
        "task": task,
    }


def until(deadline: float, poll: float) -> float:
    """Seconds before asking again: ``poll``, but not past the ``deadline`` on the monotonic clock."""
    return max(0.0, min(poll, deadline - time.monotonic()))


def failure(job: JobStatus) -> dict[str, str]:
    """What a failed job's error carries: its id, and the incident and request to quote."""
    found = {"job_id": job.id}
    for key, value in (
        ("incident", job.incident),
        ("request_id", job.request_id),
        ("error_code", job.error_code),
    ):
        if value:
            found[key] = value
    return found


def _plain(value: object) -> JsonValue:
    found: JsonValue = to_jsonable_python(value)
    return found


def _dumped(value: object) -> JsonValue:
    return _plain(value.model_dump(mode="json") if isinstance(value, BaseModel) else value)


def schema_document_json(document: BaseModel | Mapping[str, JsonValue]) -> JsonValue:
    """A schema document (pydantic model or dict) as JSON for a request body."""
    if isinstance(document, BaseModel):
        return _plain(document.model_dump(mode="json", exclude_none=True))
    return _plain(document)


def timeline_json(items: Iterable[object] | None) -> list[JsonValue]:
    """Events/segments as the API reads them: ``Event``/``Segment`` builders or plain dicts."""
    return [
        _plain(item.model_dump(mode="json", by_alias=True, exclude_none=True))
        if isinstance(item, BaseModel)
        else _plain(item)
        for item in items or ()
    ]


def response_body(
    *,
    values: Mapping[str, JsonValue] | None,
    events: Iterable[object] | None,
    segments: Iterable[object] | None,
    schema_version: int | None,
    origin: str | None,
    confidence: float | None,
    run_id: str | None,
) -> dict[str, JsonValue]:
    body: dict[str, JsonValue] = {
        "values": dict(values or {}),
        "events": timeline_json(events),
        "segments": timeline_json(segments),
    }
    given: dict[str, JsonValue] = {
        "schema_version": schema_version,
        "origin": origin,
        "confidence": confidence,
        "run_id": run_id,
    }
    return body | {key: value for key, value in given.items() if value is not None}


# -------------------------------------------------------------------- uploads
def walk(path: Path) -> list[Path]:
    """A file, or every visible file under a folder, sorted."""
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise ValidationFailed("No such file or directory", path=str(path))
    return sorted(p for p in path.rglob("*") if p.is_file() and not p.name.startswith("."))


def images_under(path: Path) -> list[Path]:
    """One image file, or every image in a directory tree, sorted."""
    if path.is_dir():
        files = sorted(p for p in path.rglob("*") if p.suffix.lower() in IMAGE_SUFFIXES)
    elif path.is_file():
        files = [path]
    else:
        raise ValidationFailed("No such file or directory", path=str(path))
    if not files:
        raise ValidationFailed("No images found", path=str(path))
    return files


def file_id(path: Path) -> str:
    """The same id for the same file on every run, so a resumed upload finds its chunks."""
    stat = path.stat()
    return hashlib.sha1(f"{path.resolve()}:{stat.st_size}:{stat.st_mtime_ns}".encode()).hexdigest()


@dataclass
class UploadPlan:
    """What is left to send of some files, given what an earlier attempt already stored."""

    batches: list[Sequence[Path]] = field(default_factory=list)
    # Large files, each with the chunk to start from.
    large: list[tuple[Path, int]] = field(default_factory=list)
    total: int = 0
    done: int = 0
    skipped: int = 0


def plan_upload(sources: Iterable[str | Path], status: UploadStatus | None) -> UploadPlan:
    files = [f for source in sources for f in walk(Path(source))]
    stored = status.files if status is not None else {}
    pending = status.pending_chunks if status is not None else {}
    plan = UploadPlan(total=size_of(files))
    small: list[Path] = []
    for path in files:
        size = path.stat().st_size
        if stored.get(path.name) == size:
            plan.done += size
            plan.skipped += 1
        elif size <= UPLOAD_CHUNK_BYTES:
            small.append(path)
        else:
            # The last chunk counted may have been cut off mid-write: send it again.
            start = max(0, pending.get(file_id(path), 0) - 1)
            plan.large.append((path, start))
            plan.done += start * UPLOAD_CHUNK_BYTES
    plan.batches = list(chunked(small, UPLOAD_BATCH_FILES))
    return plan


def size_of(paths: Iterable[Path]) -> int:
    return sum(path.stat().st_size for path in paths)


def opened(field: str, paths: Iterable[Path]) -> list[OpenFile]:
    """The multipart parts that send ``paths`` from disk; hand them to :func:`close_all` after."""
    parts: list[OpenFile] = []
    try:
        for path in paths:
            parts.append((field, (path.name, path.open("rb"))))
    except OSError:
        close_all(parts)
        raise
    return parts


def name_upload(stopped: BaseException, upload_id: str) -> None:
    """Say in what stopped an upload which one it was, for whoever goes on with it or removes it."""
    stopped.add_note(
        f"Upload {upload_id} may still be on the server: go on with it by upload_id={upload_id!r}, "
        f"or remove it with discard_upload({upload_id!r})."
    )


@contextmanager
def naming_upload(upload_id: str) -> Iterator[None]:
    """While the server imports an upload: stopped now, it may be in use, so it is named and left."""
    try:
        yield
    except VisioFirmError:
        raise
    except BaseException as stopped:
        name_upload(stopped, upload_id)
        raise


def close_all(parts: Iterable[OpenFile]) -> None:
    for _, (_, handle) in parts:
        handle.close()


@contextmanager
def progress_of(
    progress: Progress, total: int, label: str, *, unit: str = "B"
) -> Iterator[Callable[[int], None]]:
    """A function to call with each step's size (bytes, or ``unit``), drawing ``progress`` as asked."""
    if progress is True:
        from tqdm import tqdm

        with tqdm(total=total, unit=unit, unit_scale=unit == "B", desc=label) as bar:

            def drawn(step: int) -> None:
                bar.update(step)

            yield drawn
        return
    done = 0

    def advance(step: int) -> None:
        nonlocal done
        done += step
        if callable(progress):
            progress(done, total)

    yield advance


def class_schema_body(
    attributes: Iterable[object] | None, skeleton: BaseModel | JsonValue | Unset
) -> dict[str, JsonValue]:
    """The PUT body for a class schema; omitted fields stay out so the server keeps them."""
    body: dict[str, JsonValue] = {}
    if attributes is not None:
        body["attributes"] = [_dumped(item) for item in attributes]
    if not isinstance(skeleton, Unset):
        body["skeleton"] = _dumped(skeleton)
    return body
