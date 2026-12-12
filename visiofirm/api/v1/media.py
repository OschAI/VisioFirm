"""Images, videos and video frames."""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, File, Query, UploadFile, status
from fastapi.responses import FileResponse
from werkzeug.utils import secure_filename

from visiofirm.api.deps import MAX_NAME_BYTES, CurrentUser, Projects, ReadableProject
from visiofirm.config import get_settings
from visiofirm.errors import ValidationFailed
from visiofirm.models.user import user_initials
from visiofirm.schemas import (
    Deleted,
    DeleteImagesRequest,
    FrameOut,
    ImageOut,
    UploadResult,
    VideoOut,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{name}", tags=["media"])


def media_url(folder: str, kind: str, filename: str) -> str:
    """A URL for one of a project's files.

    ``folder`` is the directory name, not the display name: a project called
    "Highway Traffic" lives in ``Highway_Traffic``, and a URL built from the
    display name 404s on every thumbnail.
    """
    return f"/projects/{quote(folder)}/{kind}/{quote(filename)}"


@router.get("/images", response_model=list[ImageOut], summary="List images")
async def list_images(
    name: str,
    user: CurrentUser,
    repo: Projects,
    annotated: bool | None = Query(default=None, description="Filter on human annotations."),
    limit: int = Query(default=0, ge=0, le=10_000, description="0 returns everything."),
    offset: int = Query(default=0, ge=0),
) -> list[ImageOut]:
    sizes = {image.image_id: image for image in repo.images()}
    rows = [s for s in repo.image_statuses() if annotated is None or s.annotated is annotated]
    rows = rows[offset : offset + limit] if limit else rows[offset:]
    return [
        ImageOut(
            id=s.image_id,
            filename=Path(s.path).name,
            url=media_url(repo.folder, "images", Path(s.path).name),
            width=sizes[s.image_id].width,
            height=sizes[s.image_id].height,
            annotated=s.annotated,
            predicted=s.predicted,
            reviewed=s.reviewed,
            annotator=user_initials(s.reviewer_id),
        )
        for s in rows
        if s.image_id in sizes
    ]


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
    from PIL import Image, UnidentifiedImageError

    from visiofirm.config import VALID_IMAGE_EXTENSIONS

    settings = get_settings()
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    allowed = {e.lower() for e in VALID_IMAGE_EXTENSIONS}
    entries: list[tuple[str, int, int]] = []
    rejected: list[str] = []

    for upload in files:
        filename = secure_filename(upload.filename or "")
        if len(filename.encode("utf-8")) > MAX_NAME_BYTES:
            rejected.append((upload.filename or "")[:80])
            continue
        if not filename or Path(filename).suffix.lower() not in allowed:
            rejected.append(upload.filename or "<unnamed>")
            continue

        destination = repo.images_dir / filename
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
            with Image.open(destination) as image:
                image.verify()
            with Image.open(destination) as image:
                width, height = image.size
        except ValidationFailed:
            destination.unlink(missing_ok=True)
            raise
        except (UnidentifiedImageError, OSError):
            destination.unlink(missing_ok=True)
            rejected.append(filename)
            continue
        entries.append((str(destination.resolve()), width, height))

    return UploadResult(added=repo.add_images(entries), received=len(files), rejected=rejected)


@router.delete("/images", response_model=Deleted, summary="Delete images")
async def delete_images(name: str, body: DeleteImagesRequest, user: CurrentUser, repo: Projects) -> Deleted:
    """Remove images from disk and the database; annotations cascade."""
    from visiofirm.services.depth import depth_path

    deleted = 0
    for reference in body.images:
        path = (repo.images_dir / Path(reference).name).resolve()
        image = repo.image_by_path(str(path))
        if image is None:
            continue
        if repo.delete_image(image.image_id):
            path.unlink(missing_ok=True)
            # The depth_map row cascades; the PNG beside it does not.
            depth_path(repo, image.image_id).unlink(missing_ok=True)
            deleted += 1
    return Deleted(deleted=deleted)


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
