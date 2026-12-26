"""Wire contracts for chunked uploads, and what their annotation files hold."""

from __future__ import annotations

from typing import Annotated

from pydantic import BeforeValidator, Field

from visiofirm.core.fields import AttributeDef
from visiofirm.schemas.base import Schema


def _shown(name: str) -> str:
    r"""A disk can have names that are no whole text: \udc80 is said in their place, as JSON takes none of them."""
    return name.encode(errors="backslashreplace").decode()


class RejectedFile(Schema):
    """A file the server refused, and why, in words an annotator can act on."""

    filename: Annotated[str, BeforeValidator(_shown)]
    reason: str
    taken: bool = Field(
        default=False,
        description="The project already has a file with this name and keeps it. Nothing compares the two: "
        "they can differ.",
    )


class UploadCreated(Schema):
    upload_id: str


class UploadStatus(Schema):
    upload_id: str
    files: dict[str, int] = Field(description="Assembled filename to byte size.")
    pending_chunks: dict[str, int] = Field(default_factory=dict, description="file_id to chunks received.")
    pending_names: dict[str, str] = Field(
        default_factory=dict, description="file_id to filename, for the files whose sender gave it."
    )


class ChunkAccepted(Schema):
    file_id: str
    chunk_index: int
    received: int


class FileAssembled(Schema):
    filename: str
    size: int


class BatchStored(Schema):
    """Outcome of sending several small files in one request."""

    stored: list[FileAssembled] = Field(default_factory=list)
    rejected: list[RejectedFile] = Field(default_factory=list)


class IgnoredAnnotationFile(Schema):
    """An annotation file that was skipped, wholly or in part, and why."""

    filename: str
    reason: str = Field(description="Why the file or its entries were skipped, in words a person can read.")
    skipped: int = Field(
        default=0, ge=0, description="Annotation entries skipped; 0 when the whole file was ignored."
    )
    total: int = Field(
        default=0, ge=0, description="Annotation entries the file held; 0 when it could not be read."
    )


class FoundClass(Schema):
    """A class that an upload's annotation files list."""

    name: str
    attributes: list[AttributeDef] = Field(
        default_factory=list, description="Attributes that take the values the files have for this class."
    )


class AnnotationSummary(Schema):
    """What an upload's annotation files contain, before committing to import."""

    coco_files: list[str] = Field(default_factory=list)
    yolo_files: list[str] = Field(default_factory=list)
    annotated_images: int = 0
    class_mapping: dict[str, str | None] = Field(default_factory=dict)
    classes: list[FoundClass] = Field(
        default_factory=list,
        description="Every class the files list, in their order, also those that nothing has: a new project that "
        "takes them numbers them as the files do.",
    )
    ignored_files: list[IgnoredAnnotationFile] = Field(
        default_factory=list,
        description="Annotation files ignored or partly skipped, with the reason and entry count per file.",
    )


class UploadResult(Schema):
    added: int
    received: int
    rejected: list[str] = Field(default_factory=list)
    reasons: list[RejectedFile] = Field(
        default_factory=list, description="The files in ``rejected``, each with why it was refused."
    )
    advice: str | None = Field(
        default=None,
        description="What to do if the file of a taken name was lost; null when no name was taken.",
    )
