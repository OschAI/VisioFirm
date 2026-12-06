"""Resumable uploads.

A browser uploading a multi-gigabyte video cannot hold it in one request, so
files arrive as numbered chunks and are assembled server-side.  An upload is a
staging area identified by a server-issued id; projects are then created or
extended *from* that id.

The id is minted here and validated on every use.  The previous endpoints took
``upload_id`` straight from the client and joined it onto a path, so a crafted
value addressed any directory under the cache root.
"""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, File, Form, UploadFile, status
from werkzeug.utils import secure_filename

from visiofirm.api.deps import MAX_NAME_BYTES, CurrentUser
from visiofirm.config import get_settings
from visiofirm.errors import NotFound, StorageFull, ValidationFailed
from visiofirm.schemas import (
    AnnotationSummary,
    ChunkAccepted,
    FileAssembled,
    UploadCreated,
    UploadStatus,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/uploads", tags=["uploads"])

UPLOAD_ID = re.compile(r"^[0-9a-f]{32}$")
# A longer path component raises ENAMETOOLONG from deep inside pathlib; the
# bound is the same one project names are held to.
MAX_FILENAME_BYTES = MAX_NAME_BYTES
CHUNK_BYTES = 1024 * 1024
STALE_AFTER_SECONDS = 3600


@dataclass(frozen=True, slots=True)
class UploadArea:
    """Staging directory for one upload."""

    root: Path
    upload_id: str

    @classmethod
    def create(cls) -> UploadArea:
        area = cls(get_settings().uploads_dir, uuid.uuid4().hex)
        area.path.mkdir(parents=True, exist_ok=True)
        return area

    @classmethod
    def open(cls, upload_id: str) -> UploadArea:
        """Resolve an existing upload, rejecting anything not server-issued."""
        if not UPLOAD_ID.match(upload_id or ""):
            raise ValidationFailed("Malformed upload id", upload_id=upload_id)
        area = cls(get_settings().uploads_dir, upload_id)
        if not area.path.is_dir():
            raise NotFound("Upload not found", upload_id=upload_id)
        return area

    @property
    def path(self) -> Path:
        return self.root / self.upload_id

    def chunks(self, file_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", file_id or ""):
            raise ValidationFailed("Malformed file id", file_id=file_id)
        return self.path / f".chunks-{file_id}"

    def assembled(self, filename: str) -> Path:
        safe = secure_filename(filename or "")
        if not safe:
            raise ValidationFailed("Malformed filename", filename=(filename or "")[:80])
        if len(safe.encode("utf-8")) > MAX_FILENAME_BYTES:
            raise ValidationFailed(
                "Filename is too long", limit_bytes=MAX_FILENAME_BYTES, given=len(safe)
            )
        return self.path / safe

    def files(self) -> dict[str, int]:
        return {
            f.name: f.stat().st_size
            for f in sorted(self.path.iterdir())
            if f.is_file() and not f.name.startswith(".")
        }

    def pending(self) -> dict[str, int]:
        return {
            d.name.removeprefix(".chunks-"): len(list(d.glob("chunk-*")))
            for d in sorted(self.path.iterdir())
            if d.is_dir() and d.name.startswith(".chunks-")
        }

    def discard(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)


def sweep_stale_uploads() -> int:
    """Delete staging areas abandoned more than an hour ago."""
    uploads = get_settings().uploads_dir
    if not uploads.is_dir():
        return 0
    cutoff = time.time() - STALE_AFTER_SECONDS
    removed = 0
    for entry in uploads.iterdir():
        try:
            if entry.is_dir() and entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
        except OSError as exc:
            logger.warning("Could not sweep %s: %s", entry.name, exc)
    return removed


@router.post("", response_model=UploadCreated, status_code=status.HTTP_201_CREATED,
             summary="Start an upload")
async def start_upload(user: CurrentUser) -> UploadCreated:
    sweep_stale_uploads()
    return UploadCreated(upload_id=UploadArea.create().upload_id)


@router.put("/{upload_id}/chunks", response_model=ChunkAccepted, summary="Send one chunk")
async def put_chunk(
    upload_id: str,
    user: CurrentUser,
    file_id: str = Form(..., description="Client-chosen id, stable across a file's chunks."),
    chunk_index: int = Form(..., ge=0),
    chunk: UploadFile = File(...),
) -> ChunkAccepted:
    area = UploadArea.open(upload_id)
    chunk_dir = area.chunks(file_id)
    chunk_dir.mkdir(parents=True, exist_ok=True)

    free = shutil.disk_usage(area.path).free
    target = chunk_dir / f"chunk-{chunk_index:06d}"
    written = 0
    with target.open("wb") as sink:
        while block := await chunk.read(CHUNK_BYTES):
            written += len(block)
            if written > free:
                target.unlink(missing_ok=True)
                raise StorageFull("Not enough disk space for this chunk", needed=written, free=free)
            sink.write(block)
    return ChunkAccepted(file_id=file_id, chunk_index=chunk_index, received=written)


@router.post("/{upload_id}/files", response_model=FileAssembled, summary="Assemble a file")
async def assemble(
    upload_id: str,
    user: CurrentUser,
    file_id: str = Form(...),
    filename: str = Form(...),
    total_chunks: int = Form(..., gt=0),
    checksum: str | None = Form(default=None, description="Optional MD5 of the whole file."),
) -> FileAssembled:
    """Concatenate a file's chunks in order and verify it arrived intact."""
    area = UploadArea.open(upload_id)
    chunk_dir = area.chunks(file_id)
    target = area.assembled(filename)

    parts = [chunk_dir / f"chunk-{i:06d}" for i in range(total_chunks)]
    missing = [i for i, part in enumerate(parts) if not part.is_file()]
    if missing:
        raise ValidationFailed("Upload is incomplete", filename=filename, missing_chunks=missing)

    digest = hashlib.md5()
    with target.open("wb") as sink:
        for part in parts:
            data = part.read_bytes()
            digest.update(data)
            sink.write(data)

    if checksum and digest.hexdigest() != checksum:
        target.unlink(missing_ok=True)
        raise ValidationFailed("File corrupted in transit", filename=filename)

    shutil.rmtree(chunk_dir, ignore_errors=True)
    return FileAssembled(filename=target.name, size=target.stat().st_size)


@router.get("/{upload_id}", response_model=UploadStatus, summary="Inspect an upload")
async def upload_status(upload_id: str, user: CurrentUser) -> UploadStatus:
    area = UploadArea.open(upload_id)
    return UploadStatus(upload_id=upload_id, files=area.files(), pending_chunks=area.pending())


@router.get("/{upload_id}/annotations", response_model=AnnotationSummary,
            summary="Preview the annotation files in an upload")
async def inspect_annotations(
    upload_id: str,
    user: CurrentUser,
    classes: str = "",
) -> AnnotationSummary:
    """Report what the uploaded annotation files contain, before importing.

    Lets the project wizard show which classes were recognised while the user
    can still correct them.
    """
    from visiofirm.utils.file_utils import CocoAnnotationParser, NameMatcher, YoloAnnotationParser

    area = UploadArea.open(upload_id)
    wanted = [c.strip() for c in classes.replace(";", ",").split(",") if c.strip()]
    matcher = NameMatcher(wanted)
    summary = AnnotationSummary()

    for path in sorted(area.path.iterdir()):
        if path.suffix.lower() == ".json":
            try:
                parser = CocoAnnotationParser(str(path))
            except Exception as exc:  # noqa: BLE001 - one bad file must not hide the rest
                logger.warning("Skipping unreadable COCO file %s: %s", path.name, exc)
                continue
            summary.coco_files.append(path.name)
            for image_id, annotations in parser.annotations_by_image.items():
                if parser.images_dict.get(image_id):
                    summary.annotated_images += 1
                for annotation in annotations:
                    name = parser.categories.get(annotation["category_id"], "unknown")
                    summary.class_mapping[name] = matcher.match(name)
        elif path.suffix.lower() in {".yaml", ".yml"}:
            try:
                parser = YoloAnnotationParser(str(path), str(area.path))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Skipping unreadable YOLO config %s: %s", path.name, exc)
                continue
            summary.yolo_files.append(path.name)
            for name in parser.classes:
                summary.class_mapping[name] = matcher.match(name)
    return summary


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Discard an upload")
async def discard_upload(upload_id: str, user: CurrentUser) -> None:
    UploadArea.open(upload_id).discard()
