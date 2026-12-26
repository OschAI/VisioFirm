"""Wire contracts for exports."""

from __future__ import annotations

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from visiofirm.schemas.base import Schema

# Files that are gone: an archive names them all in MISSING_LIST, one a line; the answer that is the
# archive has a MissingFiles as JSON in the header MISSING_HEADER. Neither is there when it is whole.
MISSING_LIST = "missing_files.txt"
MISSING_HEADER = "X-Missing-Files"
# What an archive of images holds, an ExportContents as JSON: the comment of the archive, and a header of the answer.
CONTENTS_HEADER = "X-Export-Contents"


class MissingFiles(BaseModel):
    """Files that an archive should hold and does not, as they are gone.

    No :class:`Schema`: a disk can have names that are no whole text, and they are named as they are.
    """

    model_config = ConfigDict(extra="forbid")

    count: int = 0
    names: list[str] = Field(default_factory=list, description="The first of them.")


class ExportContents(Schema):
    """How many images an archive holds, and which are left out as nobody annotated them."""

    images: int = Field(description="In the archive: the annotated, the empty and the unannotated ones.")
    annotated: int = Field(description="With annotations of people.")
    empty: int = Field(description="Approved or done with nothing on them: true negatives.")
    unannotated: int = Field(description="In the archive although nobody annotated them, as asked.")
    left_out: int = Field(description="Of those asked for, not in the archive as nobody annotated them.")

    @classmethod
    def said_in(cls, comment: bytes) -> Self | None:
        """What the comment of an archive says; None for one that is not of images, or of an earlier version."""
        try:
            return cls.model_validate_json(comment)
        except ValueError:
            return None


class ExportScope(Schema):
    """Which images an export is of."""

    format: str | None = Field(
        default=None,
        description="Every task's format; or 'VISIOFIRM_JSONL' / 'VISIOFIRM_PARQUET' for every task in one file.",
    )
    tasks: dict[str, str] | None = Field(
        default=None,
        description="Task key to format, for the tasks to export; omit for every task, in ``format``. "
        "An image that only another task annotated is not annotated for these.",
    )
    images: list[str] | None = Field(
        default=None, description="Image filenames (or server paths) to export; all when omitted."
    )
    unannotated: bool = Field(
        default=False,
        description="Also the images that nobody annotated, without labels. Those approved or done with nothing "
        "on them are always in the archive.",
    )
    ref: str | None = Field(
        default=None, description="Export a tag, branch or commit instead of the live annotations."
    )


class ExportRequest(ExportScope):
    videos: list[str] | None = Field(
        default=None, description="Video filenames (or server paths) to export; all when omitted."
    )
    split_choices: list[str] = Field(default_factory=lambda: ["train"])
    split_ratios: dict[str, float] = Field(default_factory=lambda: dict[str, float](train=100))
    extract_frames: bool = False
    semantic: bool = False

    @model_validator(mode="after")
    def _some_format(self) -> Self:
        if self.format is None and not self.tasks:
            raise ValueError("Name a format, or a format per task")
        return self
