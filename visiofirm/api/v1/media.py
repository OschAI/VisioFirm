"""Images, videos and video frames."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, Response

from visiofirm import events
from visiofirm.api.deps import MAX_NAME_BYTES, CurrentUser, Projects, ReadableProject, safe_filename
from visiofirm.config import VALID_IMAGE_EXTENSIONS, get_settings
from visiofirm.db.repository import ImageFilter, ImageRow, ProjectRepository
from visiofirm.domain import ImageRecord
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.models.user import user_initials
from visiofirm.schemas import (
    Deleted,
    DeleteImagesRequest,
    FrameOut,
    ImageCountsOut,
    ImageOut,
    ImagePage,
    ImagePosition,
    UploadResult,
    VideoOut,
)
from visiofirm.services import versioning
from visiofirm.storage import atomic_write, local_path, removed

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


def thumbnail_path(repo: ProjectRepository, image_id: int) -> Path:
    return repo.root / "thumbnails" / f"{image_id}.webp"


THUMBNAIL_SIDE = 256
THUMBNAIL_MAX_AGE = 365 * 24 * 3600
PAGE_LIMIT = 500


def image_filter(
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
    status: Literal["done", "pre_annotated", "unannotated"] | None = Query(
        default=None,
        description="done: annotated or reviewed; pre_annotated: only predictions; unannotated: neither.",
    ),
) -> ImageFilter:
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
        status=status,
    )


Filters = Annotated[ImageFilter, Depends(image_filter)]
Order = Annotated[
    Literal["id", "-id", "name", "-name"],
    Query(description="id (upload order), name, or either reversed with a leading '-'."),
]


def _image_out(repo: ProjectRepository, row: ImageRow) -> ImageOut:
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
        annotator=user_initials(row.reviewer_id),
    )


@router.get("/images", response_model=list[ImageOut], summary="List images")
def list_images(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    filters: Filters,
    order: Order = "id",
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
        rows = repo.image_page(filters, order=order, after=after, offset=offset, limit=limit or None)
    return [_image_out(repo, row) for row in rows]


@router.get("/images/page", response_model=ImagePage, summary="One page of images")
def image_page(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    filters: Filters,
    order: Order = "id",
    limit: int = Query(default=100, ge=1, le=PAGE_LIMIT),
    after: str | None = Query(default=None, description="The previous page's next_cursor."),
    offset: int = Query(default=0, ge=0, description="Rows to skip, for jumping to a position."),
) -> ImagePage:
    """Bounded and cursor-based, so the millionth image costs what the first does."""
    rows = repo.image_page(filters, order=order, after=after, offset=offset, limit=limit)
    cursor = repo.page_cursor(rows[-1], order) if len(rows) == limit else None
    return ImagePage(items=[_image_out(repo, row) for row in rows], next_cursor=cursor)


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
    order: Order = "id",
) -> ImagePosition:
    return ImagePosition(index=repo.image_position(filters, order, Path(filename).name))


@router.get(
    "/images/{filename}/thumbnail",
    summary="A small preview of the image",
    response_class=Response,
    responses={200: {"content": {"image/webp": {}}}},
)
def image_thumbnail(
    name: str, filename: str, request: Request, user: CurrentUser, repo: ReadableProject
) -> Response:
    """A WebP no larger than 256 px, made on first request and kept beside the project.

    Grids show hundreds of these at once; sending the originals cost megabytes
    per screen. The file never changes for a given image, so browsers may
    keep it for a year.
    """
    record = repo.require_image(repo.image_path(filename))
    target = thumbnail_path(repo, record.image_id)
    if not target.is_file():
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
    from visiofirm.services.depth import depth_path
    from visiofirm.services.scenes import converted_path, failure_path

    deleted = 0
    for image in images_named(repo, filenames):
        if repo.delete_image(image.image_id):
            path = Path(image.path)
            path.unlink(missing_ok=True)
            removed(path)
            # The depth_map row cascades; the PNG beside it does not.
            depth_path(repo, image.image_id).unlink(missing_ok=True)
            converted_path(repo, image.image_id).unlink(missing_ok=True)
            failure_path(repo, image.image_id).unlink(missing_ok=True)
            thumbnail_path(repo, image.image_id).unlink(missing_ok=True)
            deleted += 1
    events.emit("images.deleted", project_id=repo.project_id, count=deleted, images=filenames[:100])
    return deleted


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
async def list_videos(name: str, user: CurrentUser, repo: Projects) -> list[VideoOut]:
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
async def list_frames(name: str, video_id: int, user: CurrentUser, repo: Projects) -> list[FrameOut]:
    repo.require_video(video_id)
    return [
        FrameOut(frame_number=f.frame_number, timestamp=f.timestamp, subsampled=f.subsampled)
        for f in repo.frames(video_id)
    ]
