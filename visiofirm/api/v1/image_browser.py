"""The image browser: images filtered, sorted, counted and in pages."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from visiofirm.accounts.user import initials_of
from visiofirm.api.deps import CurrentUser, ReadableProject, WritingUser
from visiofirm.api.v1.media import media_url, thumbnail_url
from visiofirm.core.filenames import MAX_NAME_BYTES
from visiofirm.db import settings as settings_store
from visiofirm.db.columns.stored import stored_values
from visiofirm.db.filters.sorting import cursor_of, order_of
from visiofirm.db.records import ImageFilter, ImageRow
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import QueueKind, Stage
from visiofirm.schemas.base import changed
from visiofirm.schemas.filters import FilterGroup, FilterNode
from visiofirm.schemas.images import (
    ColumnValueOut,
    GridView,
    ImageCountsOut,
    ImageOut,
    ImagePage,
    ImagePosition,
    SetAnnotator,
)
from visiofirm.services import workflow
from visiofirm.services.column_filters import ColumnFilter, parse_column_expression
from visiofirm.services.filter_operators import operators_help
from visiofirm.services.filter_rules import column_rules, image_rules
from visiofirm.services.filters import parse_filter_param

router = APIRouter(prefix="/projects/{name}", tags=["media"])

PAGE_LIMIT = 500


def image_filter(
    request: Request,
    user: CurrentUser,
    repo: ReadableProject,
    annotated: bool | None = Query(default=None, description="Filter on human annotations."),
    predicted: bool | None = Query(default=None, description="Filter on suggestions."),
    reviewed: bool | None = Query(default=None),
    has_class: str | None = Query(
        default=None, description="Carries an annotation or suggestion of this class."
    ),
    min_confidence: float | None = Query(
        default=None, ge=0, le=1, description="Has a suggestion at least this sure."
    ),
    max_confidence: float | None = Query(
        default=None, ge=0, le=1, description="Has a suggestion at most this sure."
    ),
    min_boxes: int | None = Query(default=None, ge=0),
    max_boxes: int | None = Query(default=None, ge=0),
    flagged: bool | None = Query(default=None, description="Has an open review flag."),
    origin: str | None = Query(
        default=None, description="Has an object with this in its origin; '*' is a wildcard."
    ),
    search: str | None = Query(default=None, max_length=200, description="Part of the filename."),
    text: str | None = Query(
        default=None, max_length=200, description="OCR: carries a transcription containing this text."
    ),
    status: Literal["done", "pre_annotated", "unannotated"] | None = Query(
        default=None,
        description="done: annotated or reviewed; pre_annotated: only suggestions; unannotated: neither.",
    ),
    stage: Stage | None = Query(default=None, description="Where the image stands in the team's workflow."),
    queue: QueueKind | None = Query(
        default=None, description="Only what your queue holds: annotate, or review. See `/queue`."
    ),
    split: str | None = Query(default=None, max_length=16, description="Images assigned to this split."),
    filter: list[str] = Query(
        default=[],
        alias="filter",
        description='Structured rules as JSON ({"op": "and", "rules": [...]}), or custom column filters '
        "col.<key>[__op]=value. The operators of each key: " + operators_help() + ".",
    ),
) -> ImageFilter:
    column_filters: list[ColumnFilter] = []
    trees: list[FilterNode] = []
    for expression in filter:
        if expression.strip().startswith(("{", "[")):
            trees.append(parse_filter_param(expression))
        else:
            column_filters.append(parse_column_expression(expression))
    for key, value in request.query_params.multi_items():
        if key.startswith("col.") and len(key) > len("col."):
            column_filters.append(parse_column_expression(f"{key}={value}"))
    return ImageFilter(
        annotated=annotated,
        predicted=predicted,
        reviewed=reviewed,
        has_class=has_class,
        min_confidence=min_confidence,
        max_confidence=max_confidence,
        min_boxes=min_boxes,
        max_boxes=max_boxes,
        flagged=flagged,
        origin=origin,
        search=search or None,
        text=text or None,
        status=status,
        stage=stage,
        split=split,
        queue=workflow.scope(repo, workflow.settings(repo), user.id, queue) if queue else None,
        attrs=tuple(
            (key[len("attr.") :], value)
            for key, value in request.query_params.multi_items()
            if key.startswith("attr.") and len(key) > len("attr.")
        ),
        columns=column_rules(repo, column_filters),
        rules=image_rules(repo, FilterGroup(op="and", rules=trees)) if trees else None,
    )


Filters = Annotated[ImageFilter, Depends(image_filter)]


Order = Annotated[
    str | None,
    Query(
        description="id (upload order), name, updated, min_confidence, max_confidence, confidence, "
        "agreement, agreement_ai, uncertainty, objects, comments, similarity, or col:<key>; reversed with a "
        "leading '-'. Without one: -similarity, the best match first, where the filter has one similarity "
        "rule and not under a not; else id."
    ),
]


Sort = Annotated[
    str | None,
    Query(
        description="The same sort tokens as order: id, name, updated, min_confidence, max_confidence, "
        "confidence, agreement, agreement_ai, uncertainty, objects, comments, similarity, col:<key> "
        "(or - for descending)."
    ),
]


ColumnsParam = Annotated[
    str | None,
    Query(description="Comma-separated custom column keys to include; all when omitted, none when empty."),
]


PositionOrder = Annotated[
    str | None,
    Query(
        description="Any image-page sort token: id, name, updated, confidence, agreement, uncertainty, "
        "objects, comments, similarity, col:<key>, reversed with a leading '-'. Without one: as the page."
    ),
]


def _images_out(repo: ProjectRepository, rows: Sequence[ImageRow], columns: str | None) -> list[ImageOut]:
    ids = [row.image_id for row in rows]
    values = stored_values(repo.project_scope, "image", ids, _requested_columns(columns))
    answers = repo.answers.of_images(ids)
    people = [row.reviewer_id for row in rows] + [a.user_id for row in rows for a in row.annotators]
    initials = initials_of(people)
    out = [_image_out(repo, row, values.get(row.image_id, {}), initials) for row in rows]
    for image in out:
        if image.id in answers:
            image.fields = dict(answers[image.id].values)
    return out


def _image_out(
    repo: ProjectRepository, row: ImageRow, column_values: dict[str, ColumnValueOut], initials: dict[int, str]
) -> ImageOut:
    filename = Path(row.path).name
    return ImageOut(
        id=row.image_id,
        filename=filename,
        url=media_url(repo.folder, "images", filename),
        thumbnail=thumbnail_url(repo.folder, filename, row.image_id),
        width=row.width,
        height=row.height,
        annotated=row.annotated,
        predicted=row.predicted,
        reviewed=row.reviewed,
        annotator=initials.get(row.reviewer_id or 0),
        objects=row.objects,
        predictions=row.predictions,
        max_confidence=row.max_confidence,
        min_confidence=row.min_confidence,
        uncertainty=row.uncertainty,
        pre_annotator=row.pre_annotator,
        classes=list(row.classes),
        transcription=row.text,
        updated_at=row.updated_at.isoformat() if row.updated_at else None,
        open_flags=row.open_flags,
        annotators=[
            SetAnnotator(user_id=a.user_id, initials=initials.get(a.user_id), status=a.status)
            for a in row.annotators
        ],
        open_comments=row.open_comments,
        agreement=row.agreement,
        agreement_ai=row.agreement_ai,
        stage=row.stage,
        assignees=[workflow.holder(h) for h in row.assignees],
        claims=[workflow.holder(h) for h in row.claims],
        open_issues=row.open_flags + row.open_issue_threads,
        columns=column_values,
        split=row.split,
    )


@router.get("/images", response_model=list[ImageOut], summary="List images")
def list_images(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    filters: Filters,
    order: Order = None,
    sort: Sort = None,
    columns: ColumnsParam = None,
    random: int | None = Query(default=None, ge=1, le=10_000, description="A random sample of this size."),
    seed: int | None = Query(default=None, description="Seed for a repeatable sample."),
    limit: int = Query(default=0, ge=0, le=10_000, description="0 returns everything."),
    offset: int = Query(default=0, ge=0),
    after: str | None = Query(default=None, description="Start after this cursor (see /images/page)."),
) -> list[ImageOut]:
    """A plain list, for scripts and the SDK. Filtering and slicing happen in SQL.

    The browser uses ``/images/page``, which is always bounded.
    """
    import random as random_module

    if random:
        ids = repo.browser.ids(filters)
        sample = random_module.Random(seed).sample(ids, min(random, len(ids)))
        rows = repo.browser.rows(sample[offset : offset + limit] if limit else sample[offset:])
    else:
        rows = repo.browser.page(
            filters, order=sort or order, after=after, offset=offset, limit=limit or None
        )
    return _images_out(repo, rows, columns)


@router.get("/images/page", response_model=ImagePage, summary="One page of images")
def image_page(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    filters: Filters,
    order: Order = None,
    sort: Sort = None,
    columns: ColumnsParam = None,
    limit: int = Query(default=100, ge=1, le=PAGE_LIMIT),
    after: str | None = Query(default=None, description="The previous page's next_cursor."),
    offset: int = Query(default=0, ge=0, description="Rows to skip, for jumping to a position."),
) -> ImagePage:
    """Bounded and cursor-based, so the millionth image costs what the first does. Custom columns
    sort with ``sort=col:<key>``/``-col:<key>`` and filter with ``filter=col.<key>[__op]=value``."""
    effective = order_of(filters, sort or order)
    rows = repo.browser.page(filters, order=effective, after=after, offset=offset, limit=limit)
    cursor = cursor_of(rows[-1], effective) if len(rows) == limit else None
    return ImagePage(items=_images_out(repo, rows, columns), next_cursor=cursor)


def _requested_columns(raw: str | None) -> list[str] | None:
    if raw is None:
        return None
    return [part.strip() for part in raw.split(",") if part.strip()]


@router.get("/grid-view", response_model=GridView, summary="My layout of the image browser")
def get_grid_view(name: str, user: CurrentUser, repo: ReadableProject) -> GridView:
    """Columns and cards per row, saved per person and per project."""
    key = settings_store.grid_view_key(repo.project_id)
    return GridView.model_validate(settings_store.get("user", user.id, key, {}))


@router.put("/grid-view", response_model=GridView, summary="Save my layout of the image browser")
def put_grid_view(name: str, view: GridView, user: WritingUser, repo: ReadableProject) -> GridView:
    """Anyone who can open the project may arrange it for themselves, viewers included."""
    saved = changed(get_grid_view(name, user, repo), view)
    settings_store.put("user", user.id, settings_store.grid_view_key(repo.project_id), saved.model_dump())
    return saved


@router.get("/images/counts", response_model=ImageCountsOut, summary="Image totals by status")
def image_counts(name: str, user: CurrentUser, repo: ReadableProject, filters: Filters) -> ImageCountsOut:
    counts = repo.browser.counts()
    matching = counts.total if filters == ImageFilter() else repo.browser.count(filters)
    return ImageCountsOut(**asdict(counts), matching=matching)


@router.get("/images/position", response_model=ImagePosition, summary="Where an image is in the list")
def image_position(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    filters: Filters,
    filename: str = Query(..., max_length=MAX_NAME_BYTES),
    order: PositionOrder = None,
    sort: Sort = None,
) -> ImagePosition:
    return ImagePosition(index=repo.browser.position(filters, sort or order, Path(filename).name))
