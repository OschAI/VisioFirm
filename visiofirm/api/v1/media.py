"""Images, videos and video frames."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, Response

from visiofirm import events, settings_store
from visiofirm.api.deps import (
    MAX_NAME_BYTES,
    CurrentUser,
    Projects,
    ReadableProject,
    WritingUser,
    safe_filename,
)
from visiofirm.config import VALID_IMAGE_EXTENSIONS, VALID_SCENE_EXTENSIONS, get_settings
from visiofirm.db.repository import ImageFilter, ImageRow, ProjectRepository
from visiofirm.db.tables import as_utc
from visiofirm.domain import ImageRecord, QueueKind, Stage
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.models.user import initials_of
from visiofirm.schemas import (
    ColumnValueOut,
    Deleted,
    DeleteImagesRequest,
    FrameOut,
    GridView,
    ImageCountsOut,
    ImageOut,
    ImagePage,
    ImagePosition,
    SetAnnotator,
    UploadResult,
    VideoOut,
    changed,
)
from visiofirm.services import columns as columns_service
from visiofirm.services import image_deletion, versioning, workflow
from visiofirm.services.scenes import failure_path
from visiofirm.storage import atomic_write, local_path, thumbnail_path

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{name}", tags=["media"])


def media_url(folder: str, kind: str, filename: str) -> str:
    """A URL for one of a project's files.

    ``folder`` is the directory name, not the display name: a project called
    "Highway Traffic" lives in ``Highway_Traffic``, and a URL built from the
    display name 404s on every thumbnail.
    """
    return f"/projects/{quote(folder)}/{kind}/{quote(filename)}"


def thumbnail_url(folder: str, filename: str, image_id: int) -> str:
    """The small cached preview of one of a project's images.

    The id makes the URL unique to this image, so an image deleted and
    imported again under the same name is never shown from a stale cache.
    """
    return f"/api/v1/projects/{quote(folder)}/images/{quote(filename)}/thumbnail?v={image_id}"


THUMBNAIL_SIDE = 256
# One transparent pixel: what stands for the thumbnail of a scene being converted.
_EMPTY_WEBP = bytes.fromhex("524946461a000000574542505650384c0d0000002f00000010071011118888fe0700")
THUMBNAIL_MAX_AGE = 365 * 24 * 3600
PAGE_LIMIT = 500


def image_filter(
    request: Request,
    user: CurrentUser,
    repo: ReadableProject,
    annotated: bool | None = Query(default=None, description="Filter on human annotations."),
    predicted: bool | None = Query(default=None, description="Filter on model or agent predictions."),
    reviewed: bool | None = Query(default=None),
    has_class: str | None = Query(
        default=None, description="Carries an annotation or prediction of this class."
    ),
    min_confidence: float | None = Query(
        default=None, ge=0, le=1, description="Has a prediction at least this sure."
    ),
    max_confidence: float | None = Query(
        default=None, ge=0, le=1, description="Has a prediction at most this sure."
    ),
    min_boxes: int | None = Query(default=None, ge=0),
    max_boxes: int | None = Query(default=None, ge=0),
    flagged: bool | None = Query(default=None, description="Has an open review flag."),
    origin: str | None = Query(default=None, description="Has a row from this origin; '*' is a wildcard."),
    search: str | None = Query(default=None, max_length=200, description="Part of the filename."),
    text: str | None = Query(
        default=None, max_length=200, description="OCR: carries a transcription containing this text."
    ),
    status: Literal["done", "pre_annotated", "unannotated"] | None = Query(
        default=None,
        description="done: annotated or reviewed; pre_annotated: only predictions; unannotated: neither.",
    ),
    stage: Stage | None = Query(default=None, description="Where the image stands in the team's workflow."),
    queue: QueueKind | None = Query(
        default=None, description="Only what your queue holds: annotate, or review."
    ),
    split: str | None = Query(default=None, max_length=16, description="Images assigned to this split."),
    filter: list[str] = Query(
        default=[],
        alias="filter",
        description='Structured rules as JSON ({"op": "and", "rules": [...]}) for class, attribute, '
        "tag, annotator, reviewer, status, stage, confidence, agreement, comments, size, origin, updated, "
        "similarity, col, field, meta, split...; or custom column filters col.<key>[__op]=value.",
    ),
) -> ImageFilter:
    from visiofirm.schemas import FilterGroup, FilterNode
    from visiofirm.services import filters as filter_service

    column_filters: list[tuple[str, str, str]] = []
    trees: list[FilterNode] = []
    for expression in filter:
        if expression.strip().startswith(("{", "[")):
            trees.append(filter_service.parse_filter_param(expression))
        else:
            column_filters.append(_parse_column_filter(expression))
    for key, value in request.query_params.multi_items():
        if key.startswith("col.") and len(key) > len("col."):
            column_filters.append(_parse_column_filter(f"{key}={value}"))
    rules: FilterNode | None
    if len(trees) == 1:
        rules = trees[0]
    elif trees:
        rules = FilterGroup(op="and", rules=trees)
    else:
        rules = None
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
        queue=workflow.scope(workflow.settings(repo), user.id, queue) if queue else None,
        attrs=tuple(
            (key[len("attr.") :], value)
            for key, value in request.query_params.multi_items()
            if key.startswith("attr.") and len(key) > len("attr.")
        ),
        columns=tuple(column_filters),
        rules=rules,
    )


def _parse_column_filter(expression: str) -> tuple[str, str, str]:
    from visiofirm.services.filters import parse_column_expression

    return parse_column_expression(expression)


Filters = Annotated[ImageFilter, Depends(image_filter)]
Order = Annotated[
    str,
    Query(
        description="id (upload order), name, updated, min_confidence, max_confidence, confidence, "
        "agreement, agreement_ai, uncertainty, objects, comments, or col:<key>; reversed with a leading '-'."
    ),
]
Sort = Annotated[
    str | None,
    Query(
        description="The same sort tokens as order: id, name, updated, min_confidence, max_confidence, "
        "confidence, agreement, agreement_ai, uncertainty, objects, comments, col:<key> (or - for descending)."
    ),
]
ColumnsParam = Annotated[
    str | None,
    Query(description="Comma-separated custom column keys to include; all when omitted, none when empty."),
]
PositionOrder = Annotated[
    str,
    Query(
        description="Any image-page sort token: id, name, updated, confidence, agreement, uncertainty, "
        "objects, comments, col:<key>, reversed with a leading '-'."
    ),
]


def _images_out(repo: ProjectRepository, rows: Sequence[ImageRow], columns: str | None) -> list[ImageOut]:
    values = columns_service.values_for_images(
        repo, [row.image_id for row in rows], _requested_columns(columns)
    )
    people = [row.reviewer_id for row in rows] + [a.user_id for row in rows for a in row.annotators]
    initials = initials_of(people)
    return [_image_out(repo, row, values.get(row.image_id, {}), initials) for row in rows]


def _image_out(
    repo: ProjectRepository,
    row: ImageRow,
    column_values: dict[str, ColumnValueOut],
    initials: dict[int, str],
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
        updated_at=as_utc(row.updated_at).isoformat() if row.updated_at else None,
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
    order: Order = "id",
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
        ids = repo.image_ids(filters)
        sample = random_module.Random(seed).sample(ids, min(random, len(ids)))
        rows = repo.rows_by_id(sample[offset : offset + limit] if limit else sample[offset:])
    else:
        rows = repo.image_page(filters, order=sort or order, after=after, offset=offset, limit=limit or None)
    return _images_out(repo, rows, columns)


@router.get("/images/page", response_model=ImagePage, summary="One page of images")
def image_page(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    filters: Filters,
    order: Order = "id",
    sort: Sort = None,
    columns: ColumnsParam = None,
    limit: int = Query(default=100, ge=1, le=PAGE_LIMIT),
    after: str | None = Query(default=None, description="The previous page's next_cursor."),
    offset: int = Query(default=0, ge=0, description="Rows to skip, for jumping to a position."),
) -> ImagePage:
    """Bounded and cursor-based, so the millionth image costs what the first does. Custom columns
    sort with ``sort=col:<key>``/``-col:<key>`` and filter with ``filter=col.<key>[__op]=value``."""
    effective = sort or order
    rows = repo.image_page(filters, order=effective, after=after, offset=offset, limit=limit)
    cursor = repo.page_cursor(rows[-1], effective) if len(rows) == limit else None
    return ImagePage(items=_images_out(repo, rows, columns), next_cursor=cursor)


def _requested_columns(raw: str | None) -> list[str] | None:
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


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
    counts = repo.image_counts()
    matching = counts.total if filters == ImageFilter() else repo.count_images(filters)
    return ImageCountsOut(
        total=counts.total,
        done=counts.done,
        pre_annotated=counts.pre_annotated,
        unannotated=counts.unannotated,
        matching=matching,
    )


@router.get("/images/position", response_model=ImagePosition, summary="Where an image is in the list")
def image_position(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    filters: Filters,
    filename: str = Query(..., max_length=MAX_NAME_BYTES),
    order: PositionOrder = "id",
    sort: Sort = None,
) -> ImagePosition:
    return ImagePosition(index=repo.image_position(filters, sort or order, Path(filename).name))


@router.get(
    "/images/{filename}/thumbnail",
    summary="A small preview of the image",
    response_class=Response,
    responses={
        200: {"content": {"image/webp": {}}},
        202: {"content": {"image/webp": {}}, "description": "A 3D scene being converted: one empty pixel"},
    },
)
def image_thumbnail(
    name: str, filename: str, request: Request, user: CurrentUser, repo: ReadableProject
) -> Response:
    """A WebP no larger than 256 px, made on first request and kept beside the project.

    Grids show hundreds of these at once; sending the originals cost megabytes
    per screen. The file never changes for a given image, so browsers may
    keep it for a year. A 3D scene's is drawn when it is converted: until then
    the answer is 202 with one empty pixel, to be asked for again.
    """
    record = repo.require_image(repo.image_path(filename))
    target = thumbnail_path(repo, record.image_id)
    if not target.is_file():
        is_scene = Path(record.path).suffix.lower() in VALID_SCENE_EXTENSIONS
        if is_scene and not failure_path(repo, record.image_id).is_file():
            return Response(
                _EMPTY_WEBP,
                status_code=202,
                media_type="image/webp",
                headers={"Cache-Control": "no-store"},
            )
        _make_thumbnail(Path(local_path(record.path)), target)
    stat = target.stat()
    etag = f'"{int(stat.st_mtime)}-{stat.st_size}"'
    headers = {"ETag": etag, "Cache-Control": f"private, max-age={THUMBNAIL_MAX_AGE}, immutable"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return FileResponse(target, media_type="image/webp", headers=headers)


def _make_thumbnail(source: Path, target: Path) -> None:
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(source) as image:
            image.draft("RGB", (THUMBNAIL_SIDE * 2, THUMBNAIL_SIDE * 2))
            preview = ImageOps.exif_transpose(image)
            preview.thumbnail((THUMBNAIL_SIDE, THUMBNAIL_SIDE))
            if preview.mode not in ("RGB", "RGBA"):
                preview = preview.convert("RGBA" if "A" in preview.getbands() else "RGB")
            with atomic_write(target) as partial:
                preview.save(partial, format="WEBP", quality=75, method=4)
    except (FileNotFoundError, UnidentifiedImageError, OSError) as exc:
        raise NotFound("Image file is missing or unreadable", filename=source.name) from exc


@router.get(
    "/images/{filename}/render",
    summary="The image with its annotations drawn, as a JPEG",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
)
def render_image(
    name: str,
    filename: str,
    user: CurrentUser,
    repo: Projects,
    overlay: Literal["annotations", "predictions", "both", "none"] = Query(default="both"),
    max_side: int = Query(default=1024, ge=64, le=4096),
    numbered: bool = Query(default=True, description="Label each box with its annotation id."),
    crop: str | None = Query(default=None, description="x,y,width,height in image pixels, to zoom in."),
    ref: str | None = Query(default=None, description="Draw a branch, tag or commit instead of main."),
) -> Response:
    """Each box carries its id (``#14 person 0.83``), so a vision model can
    refer to exactly one row. Response headers give the transform back to
    image pixels: ``image = rendered / X-Render-Scale + X-Render-Offset``."""
    from visiofirm.services.render import render

    record = repo.require_image(repo.image_path(filename))
    if ref and ref != versioning.MAIN:
        items = versioning.annotations_at(repo, record.image_id, ref) if overlay != "none" else []
    else:
        wanted = {"annotations": False, "predictions": True, "both": None}
        items = [] if overlay == "none" else repo.annotations(record.image_id, predictions=wanted[overlay])
    box = [float(v) for v in crop.split(",")] if crop else None
    data, transform = render(
        local_path(record.path),
        items,
        max_side=max_side,
        numbered=numbered,
        crop=box,
        style=repo.info().annotation_style,
    )
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={
            "X-Render-Scale": f"{transform['scale']:.6f}",
            "X-Render-Offset": f"{transform['offset_x']:.1f},{transform['offset_y']:.1f}",
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/images",
    response_model=UploadResult,
    status_code=status.HTTP_201_CREATED,
    summary="Upload images directly",
)
async def upload_images(
    name: str,
    user: CurrentUser,
    repo: Projects,
    files: list[UploadFile] = File(..., description="One or more image files."),
) -> UploadResult:
    """Straightforward path for scripts and the SDK.

    Browsers use the resumable ``/uploads`` endpoints instead, which survive a
    dropped connection mid-file.
    """
    from visiofirm.services.importing import measure

    settings = get_settings()
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    allowed = {e.lower() for e in VALID_IMAGE_EXTENSIONS}
    entries: list[tuple[str, int, int]] = []
    rejected: list[str] = []

    for upload in files:
        try:
            filename = safe_filename(upload.filename or "")
        except ValidationFailed:
            rejected.append((upload.filename or "<unnamed>")[:80])
            continue
        if Path(filename).suffix.lower() not in allowed:
            rejected.append(upload.filename or "<unnamed>")
            continue

        destination = repo.images_dir / filename
        if destination.exists():
            # Writing over it would put new pixels under the old image's annotations.
            rejected.append(filename)
            continue
        written = 0
        try:
            with destination.open("wb") as sink:
                while chunk := await upload.read(1024 * 1024):
                    written += len(chunk)
                    if written > settings.max_upload_bytes:
                        raise ValidationFailed(
                            "Image exceeds the upload limit",
                            filename=filename,
                            limit_bytes=settings.max_upload_bytes,
                        )
                    sink.write(chunk)
        except ValidationFailed:
            destination.unlink(missing_ok=True)
            raise
        measured = measure([destination])
        if not measured:
            destination.unlink(missing_ok=True)
            rejected.append(filename)
            continue
        entries.extend(measured)

    return UploadResult(added=repo.add_images(entries), received=len(files), rejected=rejected)


def remove_images(repo: ProjectRepository, filenames: list[str]) -> int:
    """Remove images from disk and the database; their annotations cascade."""
    names = image_deletion.delete_images(repo, [i.image_id for i in images_named(repo, filenames)])
    events.emit("images.deleted", project_id=repo.project_id, count=len(names), images=names[:100])
    return len(names)


def images_named(repo: ProjectRepository, filenames: list[str]) -> list[ImageRecord]:
    return [image for f in filenames if (image := repo.image_by_path(repo.image_path(f)))]


@router.delete("/images", response_model=Deleted, summary="Delete images")
async def delete_images(name: str, body: DeleteImagesRequest, user: CurrentUser, repo: Projects) -> Deleted:
    """Remove images from disk and the database; annotations cascade."""
    if body.dry_run:
        return Deleted(deleted=0, dry_run=True, would_delete=len(images_named(repo, body.images)))
    return Deleted(deleted=remove_images(repo, body.images))


@router.post("/images/archive", summary="Download images as a zip")
def archive_images(
    name: str,
    body: DeleteImagesRequest,
    user: CurrentUser,
    repo: ReadableProject,
    background: BackgroundTasks,
) -> FileResponse:
    """Zip the selected images. Sync so the zip runs off the event loop."""
    from visiofirm.imagedownloader import VFImageDownloader

    settings = get_settings()
    settings.tmp_dir.mkdir(parents=True, exist_ok=True)
    downloader = VFImageDownloader(repo, str(settings.tmp_dir), selected_images=body.images)
    archive = Path(downloader.download())
    background.add_task(archive.unlink, missing_ok=True)
    return FileResponse(archive, media_type="application/zip", filename=archive.name)


@router.get("/videos", response_model=list[VideoOut], summary="List videos")
def list_videos(name: str, user: CurrentUser, repo: Projects) -> list[VideoOut]:
    return [
        VideoOut(
            id=v.video_id,
            name=v.name,
            url=media_url(repo.folder, "videos", Path(v.path).name),
            duration=v.duration,
            fps=v.fps,
            frame_count=v.frame_count,
            width=v.width,
            height=v.height,
        )
        for v in repo.videos()
    ]


@router.get("/videos/{video_id}/frames", response_model=list[FrameOut], summary="List registered frames")
def list_frames(name: str, video_id: int, user: CurrentUser, repo: Projects) -> list[FrameOut]:
    repo.require_video(video_id)
    return [
        FrameOut(frame_number=f.frame_number, timestamp=f.timestamp, subsampled=f.subsampled)
        for f in repo.frames(video_id)
    ]
