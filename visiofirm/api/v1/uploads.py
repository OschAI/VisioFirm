"""Resumable uploads.

A browser uploading a multi-gigabyte video cannot hold it in one request, so
files arrive as numbered chunks and are assembled server-side.  An upload is a
staging area identified by a server-issued id; projects are then created or
extended *from* that id.

The id is minted here and validated on every use.  The previous endpoints took
``upload_id`` straight from the client and joined it onto a path, so a crafted
value addressed any directory under the cache root.

An upload belongs to whoever started it: to anyone else its id names nothing.
"""

from __future__ import annotations

import errno
import hashlib
import logging
import re
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, File, Form, UploadFile, status

from visiofirm.admin import is_admin
from visiofirm.api.deps import CurrentUser, WritingUser, safe_filename
from visiofirm.config import (
    VALID_IMAGE_EXTENSIONS,
    VALID_SCENE_EXTENSIONS,
    VALID_VIDEO_EXTENSIONS,
    get_settings,
)
from visiofirm.errors import NotFound, StorageFull, ValidationFailed
from visiofirm.schemas import (
    AnnotationSummary,
    BatchStored,
    ChunkAccepted,
    FileAssembled,
    IgnoredAnnotationFile,
    RejectedFile,
    UploadCreated,
    UploadStatus,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/uploads", tags=["uploads"])

UPLOAD_ID = re.compile(r"^[0-9a-f]{32}$")
CHUNK_BYTES = 1024 * 1024
CHUNKED_NAME = "filename"  # beside a file's chunks
STALE_AFTER_SECONDS = 3600
# Starlette parses at most 1000 parts per form; a batch stays far below it.
MAX_BATCH_FILES = 200


def accepted_suffixes() -> set[str]:
    """Everything an import can use: media, 3D scenes, annotation files and archives of them."""
    from visiofirm.services.importing import ANNOTATION_SUFFIXES, ARCHIVE_SUFFIXES

    return (
        {e.lower() for e in VALID_IMAGE_EXTENSIONS}
        | VALID_VIDEO_EXTENSIONS
        | VALID_SCENE_EXTENSIONS
        | ANNOTATION_SUFFIXES
        | ARCHIVE_SUFFIXES
    )


@dataclass(frozen=True, slots=True)
class UploadArea:
    """Staging directory for one upload."""

    root: Path
    upload_id: str

    @classmethod
    def create(cls, user_id: int) -> UploadArea:
        area = cls(get_settings().uploads_dir, uuid.uuid4().hex)
        area.path.mkdir(parents=True, exist_ok=True)
        area._owner_file.write_text(str(user_id))
        return area

    @classmethod
    def open(cls, upload_id: str, user_id: int) -> UploadArea:
        """Resolve an upload of this person's, rejecting anything not server-issued."""
        if not UPLOAD_ID.match(upload_id or ""):
            raise ValidationFailed("Malformed upload id", upload_id=upload_id)
        area = cls(get_settings().uploads_dir, upload_id)
        if not area.path.is_dir():
            raise NotFound("Upload not found", upload_id=upload_id)
        if not area._belongs_to(user_id):
            raise NotFound("Upload not found", upload_id=upload_id)
        return area

    @property
    def _owner_file(self) -> Path:
        # Out of files() and of the import: no upload can name a hidden file.
        return self.path / ".owner"

    def _belongs_to(self, user_id: int) -> bool:
        """Whether it is this person's. One staged before uploads had an owner becomes its first user's."""
        try:
            return self._owner_file.read_text() == str(user_id)
        except FileNotFoundError:
            pass
        if is_admin(user_id):
            return True  # an administrator looking does not take it from whoever staged it
        try:
            with self._owner_file.open("x") as owner:
                owner.write(str(user_id))
        except FileExistsError:  # someone else used it first, this very moment
            return self._owner_file.read_text() == str(user_id)
        return True

    @property
    def path(self) -> Path:
        return self.root / self.upload_id

    def chunks(self, file_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", file_id or ""):
            raise ValidationFailed("Malformed file id", file_id=file_id)
        return self.path / f".chunks-{file_id}"

    def assembled(self, filename: str) -> Path:
        return self.path / safe_filename(filename)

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

    def pending_names(self) -> dict[str, str]:
        """The unfinished files' names, where their sender gave one."""
        return {
            kept.parent.name.removeprefix(".chunks-"): kept.read_text(encoding="utf-8")
            for kept in sorted(self.path.glob(f".chunks-*/{CHUNKED_NAME}"))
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


@router.post("", response_model=UploadCreated, status_code=status.HTTP_201_CREATED, summary="Start an upload")
async def start_upload(user: WritingUser) -> UploadCreated:
    sweep_stale_uploads()
    return UploadCreated(upload_id=UploadArea.create(user.id).upload_id)


@router.put("/{upload_id}/chunks", response_model=ChunkAccepted, summary="Send one chunk")
async def put_chunk(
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
    chunk_dir.mkdir(parents=True, exist_ok=True)
    if filename is not None:
        (chunk_dir / CHUNKED_NAME).write_text(safe_filename(filename), encoding="utf-8")

    free = shutil.disk_usage(area.path).free
    target = chunk_dir / f"chunk-{chunk_index:06d}"
    written = 0
    try:
        with target.open("wb") as sink:
            while block := await chunk.read(CHUNK_BYTES):
                written += len(block)
                if written > free:
                    target.unlink(missing_ok=True)
                    raise StorageFull("Not enough disk space for this chunk", needed=written, free=free)
                sink.write(block)
    except OSError as exc:
        # The free-space check cannot see a quota, nor space taken by others meanwhile.
        target.unlink(missing_ok=True)
        if exc.errno not in (errno.ENOSPC, errno.EDQUOT):
            raise
        raise StorageFull("Not enough disk space for this chunk", needed=written, free=free) from exc
    return ChunkAccepted(file_id=file_id, chunk_index=chunk_index, received=written)


@router.post("/{upload_id}/files", response_model=FileAssembled, summary="Assemble a file")
async def assemble(
    upload_id: str,
    user: WritingUser,
    file_id: str = Form(...),
    filename: str = Form(...),
    total_chunks: int = Form(..., gt=0),
    checksum: str | None = Form(default=None, description="Optional MD5 of the whole file."),
) -> FileAssembled:
    """Concatenate a file's chunks in order and verify it arrived intact."""
    area = UploadArea.open(upload_id, user.id)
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


@router.post("/{upload_id}/batch", response_model=BatchStored, summary="Send several small files at once")
async def put_batch(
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
    from visiofirm.services.responses import is_meta_file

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
        with target.open("wb") as sink:
            while written <= min(limit, free) and (block := await upload.read(CHUNK_BYTES)):
                written += len(block)
                sink.write(block)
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
    classes: str = "",
) -> AnnotationSummary:
    """Report what the uploaded annotation files contain, before importing.

    Lets the project wizard show which classes were recognised while the user
    can still correct them.
    """
    from visiofirm.utils.file_utils import (
        CocoAnnotationParser,
        NameMatcher,
        YoloAnnotationParser,
        coco_geometry_problem,
        describe_skip_counts,
        file_error_reason,
        format_skip_counts,
    )

    area = UploadArea.open(upload_id, user.id)
    wanted = [c.strip() for c in classes.replace(";", ",").split(",") if c.strip()]
    matcher = NameMatcher(wanted)
    summary = AnnotationSummary()

    for path in sorted(area.path.iterdir()):
        suffix = path.suffix.lower()
        if suffix == ".json":
            try:
                parser = CocoAnnotationParser(str(path))
            except Exception as exc:  # noqa: BLE001 - one bad file must not hide the rest
                reason = file_error_reason(exc)
                logger.warning("%s: ignored (%s)", path.name, reason)
                summary.ignored_files.append(IgnoredAnnotationFile(filename=path.name, reason=reason))
                continue
            skip_counts: dict[str, int] = dict(parser.skip_counts)
            usable_annotations = 0
            labels = matcher.among(parser.categories.values())
            for image_id, image_annotations in parser.annotations_by_image.items():
                usable = 0
                for annotation in image_annotations:
                    problem = coco_geometry_problem(annotation)
                    if problem is not None:
                        skip_counts[problem] = skip_counts.get(problem, 0) + 1
                        continue
                    usable += 1
                    name = parser.categories.get(annotation.get("category_id"), "unknown")
                    summary.class_mapping[name] = labels.match(name)
                if usable and parser.images_dict.get(image_id):
                    summary.annotated_images += 1
                usable_annotations += usable
            if usable_annotations or not parser.total_annotations:
                summary.coco_files.append(path.name)
            if any(skip_counts.values()):
                skipped = sum(skip_counts.values())
                total = parser.total_annotations
                logger.warning(
                    "%s: skipped %d of %d annotations (%s)",
                    path.name,
                    skipped,
                    total,
                    format_skip_counts(skip_counts),
                )
                summary.ignored_files.append(
                    IgnoredAnnotationFile(
                        filename=path.name,
                        reason=describe_skip_counts(skip_counts, total, captions=parser.is_captions),
                        skipped=skipped,
                        total=total,
                    )
                )
        elif suffix in {".yaml", ".yml"}:
            try:
                parser = YoloAnnotationParser(str(path), str(area.path))
            except Exception as exc:  # noqa: BLE001 - one bad file must not hide the rest
                reason = file_error_reason(exc)
                logger.warning("%s: ignored (%s)", path.name, reason)
                summary.ignored_files.append(IgnoredAnnotationFile(filename=path.name, reason=reason))
                continue
            summary.yolo_files.append(path.name)
            labels = matcher.among(parser.classes.values())
            for name in parser.classes.values():
                summary.class_mapping[name] = labels.match(name)
    return summary


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Discard an upload")
def discard_upload(upload_id: str, user: WritingUser) -> None:
    UploadArea.open(upload_id, user.id).discard()
