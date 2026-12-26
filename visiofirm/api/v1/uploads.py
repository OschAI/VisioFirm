"""Resumable uploads.

A browser uploading a multi-gigabyte video cannot hold it in one request, so
files arrive as numbered chunks and are assembled server-side, in the staging
area of :mod:`visiofirm.services.uploads`.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, UploadFile, status

from visiofirm.api.deps import CurrentUser, WritingUser
from visiofirm.config import get_settings
from visiofirm.core.filenames import safe_filename
from visiofirm.errors import StorageFull, ValidationFailed
from visiofirm.schemas.uploads import (
    AnnotationSummary,
    BatchStored,
    ChunkAccepted,
    FileAssembled,
    RejectedFile,
    UploadCreated,
    UploadStatus,
)
from visiofirm.services import assembling
from visiofirm.services.imports.preview import summary_of
from visiofirm.services.uploads import CHUNKED_NAME, UploadArea, accepted_suffixes, sweep_stale_uploads

router = APIRouter(prefix="/uploads", tags=["uploads"])

CHUNK_BYTES = 1024 * 1024
# Starlette parses at most 1000 parts per form; a batch stays far below it.
MAX_BATCH_FILES = 200


@router.post("", response_model=UploadCreated, status_code=status.HTTP_201_CREATED, summary="Start an upload")
def start_upload(user: WritingUser) -> UploadCreated:
    sweep_stale_uploads()
    return UploadCreated(upload_id=UploadArea.create(user.id).upload_id)


@router.put("/{upload_id}/chunks", response_model=ChunkAccepted, summary="Send one chunk")
def put_chunk(
    upload_id: str,
    user: WritingUser,
    file_id: str = Form(..., description="Client-chosen id, stable across a file's chunks."),
    chunk_index: int = Form(..., ge=0),
    chunk: UploadFile = File(...),
    filename: str | None = Form(
        default=None, description="The file's name, for GET /uploads/{id} to list it by until it is whole."
    ),
) -> ChunkAccepted:
    area = UploadArea.open(upload_id, user.id)
    chunk_dir = area.chunks(file_id)
    try:
        chunk_dir.mkdir(exist_ok=True)
        if filename is not None:
            (chunk_dir / CHUNKED_NAME).write_text(safe_filename(filename), encoding="utf-8")
        free = shutil.disk_usage(area.path).free
    except FileNotFoundError:
        raise area.moved_on() from None
    target = chunk_dir / f"chunk-{chunk_index:06d}"
    written = 0
    try:
        with target.open("wb") as sink:
            while block := chunk.file.read(CHUNK_BYTES):
                written += len(block)
                if written > free:
                    raise StorageFull("Not enough disk space for this chunk", needed=written, free=free)
                sink.write(block)
        area.keep()
    except FileNotFoundError:
        raise area.moved_on() from None
    except (StorageFull, OSError):
        # The free-space check cannot see a quota, nor space taken by others meanwhile.
        target.unlink(missing_ok=True)
        raise
    return ChunkAccepted(file_id=file_id, chunk_index=chunk_index, received=written)


@router.post("/{upload_id}/files", response_model=FileAssembled, summary="Assemble a file")
def assemble(
    upload_id: str,
    user: WritingUser,
    file_id: str = Form(...),
    filename: str = Form(...),
    total_chunks: int = Form(..., gt=0),
    checksum: str | None = Form(default=None, description="Optional MD5 of the whole file."),
) -> FileAssembled:
    """Concatenate a file's chunks in order and verify it arrived intact.

    Asked twice, as after a time-out, it is done once: the second gets the same answer, or a 409 while the
    file is still being assembled.
    """
    area = UploadArea.open(upload_id, user.id)
    target = area.assembled(filename)
    with area.unless_discarded():
        size = assembling.assemble(area.chunks(file_id), target, total=total_chunks, checksum=checksum)
    return FileAssembled(filename=target.name, size=size)


def save_new(upload: UploadFile, place: Path) -> bool:
    """Write an uploaded image to a place that has no file yet; False when there is one."""
    limit, written = get_settings().max_upload_bytes, 0
    try:
        sink = place.open("xb")
    except FileExistsError:
        return False
    try:
        with sink:
            while block := upload.file.read(CHUNK_BYTES):
                written += len(block)
                if written > limit:
                    raise ValidationFailed(
                        "Image exceeds the upload limit", filename=place.name, limit_bytes=limit
                    )
                sink.write(block)
    except BaseException:
        place.unlink(missing_ok=True)
        raise
    return True


@router.post("/{upload_id}/batch", response_model=BatchStored, summary="Send several small files at once")
def put_batch(
    upload_id: str,
    user: WritingUser,
    files: list[UploadFile] = File(..., description="Whole files, each under the upload limit."),
) -> BatchStored:
    """Store a batch of whole files in one request.

    Importing hundreds of photos one request per file is slow and, behind a
    proxy, fragile; the browser groups small files into batches of a few
    megabytes and sends only large ones as chunks. Each file is judged on its
    own: one with an unusable name, type or size is reported in ``rejected``
    and the rest of the batch is still stored.
    """
    if len(files) > MAX_BATCH_FILES:
        raise ValidationFailed("Too many files in one batch", limit=MAX_BATCH_FILES, given=len(files))
    from visiofirm.services.responses.sidecars import is_meta_file

    area = UploadArea.open(upload_id, user.id)
    limit = get_settings().max_upload_bytes
    allowed = accepted_suffixes()
    result = BatchStored()

    for upload in files:
        name = upload.filename or ""
        if Path(name).suffix.lower() not in allowed and not is_meta_file(Path(name)):
            result.rejected.append(RejectedFile(filename=name[:120], reason="unsupported file type"))
            continue
        try:
            target = area.assembled(name)
        except ValidationFailed as exc:
            result.rejected.append(RejectedFile(filename=name[:120], reason=exc.detail.lower()))
            continue

        free = shutil.disk_usage(area.path).free
        written = 0
        try:
            with target.open("wb") as sink:
                while written <= min(limit, free) and (block := upload.file.read(CHUNK_BYTES)):
                    written += len(block)
                    sink.write(block)
        except OSError:
            target.unlink(missing_ok=True)
            raise
        if written > free:
            target.unlink(missing_ok=True)
            raise StorageFull("Not enough disk space for this batch", needed=written, free=free)
        if written > limit:
            target.unlink(missing_ok=True)
            result.rejected.append(RejectedFile(filename=name[:120], reason="larger than the upload limit"))
            continue
        result.stored.append(FileAssembled(filename=target.name, size=written))
    return result


@router.get("/{upload_id}", response_model=UploadStatus, summary="Inspect an upload")
def upload_status(upload_id: str, user: CurrentUser) -> UploadStatus:
    area = UploadArea.open(upload_id, user.id)
    return UploadStatus(
        upload_id=upload_id,
        files=area.files(),
        pending_chunks=area.pending(),
        pending_names=area.pending_names(),
    )


@router.get(
    "/{upload_id}/annotations",
    response_model=AnnotationSummary,
    summary="Preview the annotation files in an upload",
)
def inspect_annotations(
    upload_id: str,
    user: CurrentUser,
    classes: Annotated[
        str,
        Query(description="The project's classes, separated by commas; by line ends where a name has one."),
    ] = "",
) -> AnnotationSummary:
    """Report what the uploaded annotation files contain, before importing.

    ZIP and TAR archives are looked into. ``classes`` of the answer can be sent with
    ``attributes`` to ``POST /projects``: the import then finds every class it needs.
    """
    area = UploadArea.open(upload_id, user.id)
    names = classes.split("\n") if "\n" in classes else classes.replace(";", ",").split(",")
    wanted = [name.strip() for name in names if name.strip()]
    return summary_of(area.path, wanted)


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Discard an upload")
def discard_upload(upload_id: str, user: WritingUser) -> None:
    UploadArea.open(upload_id, user.id).discard()
