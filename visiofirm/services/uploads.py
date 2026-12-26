"""Uploads waiting on the server, each in a folder of its own until it is imported or discarded.

An upload is a staging area identified by a server-issued id; projects are then created or extended *from*
that id, which is validated on every use. It belongs to whoever started it: to anyone else its id names nothing.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from visiofirm.accounts.administrators import is_admin
from visiofirm.config import (
    VALID_IMAGE_EXTENSIONS,
    VALID_SCENE_EXTENSIONS,
    VALID_VIDEO_EXTENSIONS,
    get_settings,
)
from visiofirm.core.filenames import safe_filename
from visiofirm.errors import Conflict, NotFound, ValidationFailed
from visiofirm.services.imports.files import ANNOTATION_SUFFIXES, ARCHIVE_SUFFIXES

logger = logging.getLogger(__name__)

UPLOAD_ID = re.compile(r"^[0-9a-f]{32}$")
CHUNKED_NAME = "filename"  # beside a file's chunks
STALE_AFTER_SECONDS = 3600
_NOBODY = "nobody"  # the owner of an upload that was discarded while a file in it was open


def accepted_suffixes() -> set[str]:
    """Everything an import can use: media, 3D scenes, annotation files and archives of them."""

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
        except FileNotFoundError:  # discarded this very moment
            return False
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

    def keep(self) -> None:
        """Something was sent: the sweep goes by the age of this folder, which a chunk further down leaves alone."""
        os.utime(self.path)

    def moved_on(self) -> Conflict | NotFound:
        """What to tell whoever sends a chunk whose folder went this very moment."""
        if not self._is_discarded():
            return Conflict("This file is being assembled: send the chunk again", upload_id=self.upload_id)
        return NotFound("Upload not found", upload_id=self.upload_id)

    def discard(self) -> None:
        """Out of the way at once: an upload whose owner file went first would be the next one's who asks."""
        gone = self.path.with_name(f".discarded-{self.upload_id}")
        try:
            self.path.rename(gone)
        except FileNotFoundError:  # by another request, this very moment
            return
        except OSError:  # Windows moves no folder with an open file in it: what it can remove goes
            shutil.rmtree(self.path, ignore_errors=True)
            if self.path.is_dir():
                self._owner_file.write_text(_NOBODY)
            return
        shutil.rmtree(gone, ignore_errors=True)

    def _is_discarded(self) -> bool:
        try:
            return self._owner_file.read_text() == _NOBODY
        except FileNotFoundError:
            return not self.path.is_dir()

    @contextmanager
    def unless_discarded(self) -> Iterator[None]:
        """For work that has a file open in here. NotFound if the upload is discarded meanwhile, which ends then."""
        try:
            yield
        except FileNotFoundError:
            if not self._is_discarded():
                raise
        if self._is_discarded():
            self.discard()
            raise NotFound("Upload not found", upload_id=self.upload_id)


def sweep_stale_uploads() -> int:
    """Delete staging areas that nothing was sent to for more than an hour."""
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
