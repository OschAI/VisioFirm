"""An image's files: uploaded, small, drawn on, and deleted."""

from __future__ import annotations

from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, File, Query, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageOps

from visiofirm.api.deps import CurrentUser, MediaProject, Picture, ReadableProject
from visiofirm.api.v1.uploads import save_new
from visiofirm.config import VALID_IMAGE_EXTENSIONS, VALID_SCENE_EXTENSIONS
from visiofirm.core.filenames import safe_filename
from visiofirm.core.pictures import UNREADABLE
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas.base import Deleted
from visiofirm.schemas.images import DeleteImagesRequest
from visiofirm.schemas.uploads import RejectedFile, UploadResult
from visiofirm.services.media import deletion, incoming, placing
from visiofirm.services.scenes.stored import failure_path
from visiofirm.services.versions import reading, refs
from visiofirm.storage import THUMBNAIL_SIDE, atomic_write, thumbnail_path, with_file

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


# One transparent pixel: what stands for the thumbnail of a scene being converted.
_EMPTY_WEBP = bytes.fromhex("524946461a000000574542505650384c0d0000002f00000010071011118888fe0700")
THUMBNAIL_MAX_AGE = 365 * 24 * 3600


@router.get(
    "/images/{filename}/thumbnail",
    summary="A small preview of the image",
    response_class=Response,
    responses={
        200: {"content": {"image/webp": {}}},
        202: {"content": {"image/webp": {}}, "description": "A 3D scene being converted: one empty pixel"},
    },
)
async def image_thumbnail(
    name: str, filename: str, request: Request, user: CurrentUser, repo: ReadableProject
) -> Response:
    """A WebP no larger than 256 px, made on first request and kept beside the project.

    It never changes, so browsers may keep it for a year. A 3D scene's is drawn when it is
    converted: until then the answer is 202 with one empty pixel, to be asked for again.
    """
    record = await run_in_threadpool(lambda: repo.images.named(filename))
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
        try:
            await with_file(Path(record.path), lambda source: _make_thumbnail(source, target))
        except FileNotFoundError:
            raise NotFound("Image file is missing or unreadable", filename=filename) from None
    stat = target.stat()
    etag = f'"{int(stat.st_mtime)}-{stat.st_size}"'
    headers = {"ETag": etag, "Cache-Control": f"private, max-age={THUMBNAIL_MAX_AGE}, immutable"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return FileResponse(target, media_type="image/webp", headers=headers)


def _make_thumbnail(source: Path, target: Path) -> None:
    try:
        with Image.open(source) as image:
            image.draft("RGB", (THUMBNAIL_SIDE * 2, THUMBNAIL_SIDE * 2))
            preview = ImageOps.exif_transpose(image)
            preview.thumbnail((THUMBNAIL_SIDE, THUMBNAIL_SIDE))
            if preview.mode not in ("RGB", "RGBA"):
                preview = preview.convert("RGBA" if "A" in preview.getbands() else "RGB")
            with atomic_write(target) as partial:
                preview.save(partial, format="WEBP", quality=75, method=4)
    except UNREADABLE as exc:
        raise NotFound("Image file is missing or unreadable", filename=source.name) from exc


def _numbers(crop: str) -> list[float]:
    try:
        return [float(number) for number in crop.split(",")]
    except ValueError:
        raise ValidationFailed("crop is x,y,width,height, in image pixels", crop=crop[:100]) from None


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
    repo: ReadableProject,
    record: Picture,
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

    if ref and ref != refs.MAIN:
        items = reading.annotations_at(repo, record.image_id, ref) if overlay != "none" else []
    else:
        image_id, wanted = record.image_id, {"annotations": False, "predictions": True, "both": None}
        items = [] if overlay == "none" else repo.annotations.of_image(image_id, predictions=wanted[overlay])
    data, transform = render(
        record.path,
        items,
        max_side=max_side,
        numbered=numbered,
        crop=_numbers(crop) if crop else None,
        style=repo.project.info().annotation_style,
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
def upload_images(
    name: str,
    user: CurrentUser,
    repo: MediaProject,
    files: list[UploadFile] = File(..., description="One or more image files."),
) -> UploadResult:
    """Straightforward path for scripts and the SDK.
    Browsers use the resumable ``/uploads`` endpoints instead, which survive a
    dropped connection mid-file.
    """
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    allowed = {e.lower() for e in VALID_IMAGE_EXTENSIONS}
    refused: list[RejectedFile] = []

    def refuse(name: str, reason: str) -> None:
        refused.append(RejectedFile(filename=name, reason=reason))

    named: list[tuple[UploadFile, Path]] = []
    for upload in files:
        try:
            filename = safe_filename(upload.filename or "")
        except ValidationFailed as exc:
            refuse((upload.filename or "<unnamed>")[:80], exc.detail)
            continue
        if Path(filename).suffix.lower() in allowed:
            named.append((upload, repo.images_dir / filename))
        else:
            refuse(upload.filename or "<unnamed>", "not a supported image format")

    taken = placing.recorded(repo, {place for _, place in named})
    with placing.placing(repo) as placed:
        for upload, destination in named:
            free = destination not in taken and placed.announce(destination)
            if free and save_new(upload, destination):
                placed.origins[destination] = None
            else:
                refused.append(placing.already_there(destination.name))
        incoming.add_pictures(repo, placed, refused)
    names, advice = [one.filename for one in refused], placing.advice(refused)
    added = len(placed.paths)
    return UploadResult(added=added, received=len(files), rejected=names, reasons=refused, advice=advice)


@router.delete("/images", response_model=Deleted, summary="Delete images")
def delete_images(name: str, body: DeleteImagesRequest, user: CurrentUser, repo: MediaProject) -> Deleted:
    """Remove images from disk and the database; annotations cascade."""
    if body.dry_run:
        return Deleted(deleted=0, dry_run=True, would_delete=len(deletion.images_named(repo, body.images)))
    return Deleted(deleted=deletion.remove_images(repo, body.images))
