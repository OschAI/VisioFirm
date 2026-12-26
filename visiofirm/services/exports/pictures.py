"""The pictures an archive holds beside their labels."""

from __future__ import annotations

import logging
import zipfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from visiofirm.domain import ImageRecord
from visiofirm.services.exports.archive import export_file, note_missing

logger = logging.getLogger(__name__)


def _content(path: str) -> bytes | None:
    reason: OSError | None = None
    for _ in range(2):  # as above, between finding and reading it
        found = export_file(path)
        if found is None:
            return None
        try:
            return Path(found).read_bytes()
        except OSError as exc:
            reason = exc
    logger.warning("Could not read %s for an export: %s", path, reason)
    note_missing(Path(path).name)
    return None


def with_pictures(
    archive: zipfile.ZipFile,
    folder: str,
    records: Iterable[ImageRecord],
    named: Callable[[ImageRecord], str] = lambda record: Path(record.path).name,
) -> Iterator[ImageRecord]:
    """The records whose picture is there, each once it is in the archive's ``folder``, ``named`` so.

    One that is gone is left out with its labels: a trainer would stop at labels without a picture.
    """
    for record in records:
        data = _content(record.path)
        if data is not None:
            archive.writestr(f"{folder}/{named(record)}", data)
            yield record


@contextmanager
def pictures_listed_last(
    archive: zipfile.ZipFile, folder: str, records: Iterable[ImageRecord]
) -> Iterator[list[ImageRecord]]:
    """:func:`with_pictures`, for tables that the archive lists before the pictures.

    Which pictures are there is known only once they are in it, and fetching each twice would be slow:
    the archive's table of contents is put in order, not its bytes.
    """
    listed = archive.filelist
    start = len(listed)
    present = list(with_pictures(archive, folder, records))
    end = len(listed)
    yield present
    listed[start:] = listed[end:] + listed[start:end]
