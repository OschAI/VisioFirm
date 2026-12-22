"""DOTA: oriented bounding boxes as ``x1 y1 x2 y2 x3 y3 x4 y4 label difficult``.

Each image gets ``labelTxt/<stem>.txt`` with one row per oriented box, its
four corners in pixels and its class name, and the image is written under
``images/<split>/``. The importer matches ``labelTxt`` files by stem, turns
the corners back into the box's centre form and rotation (the inverse of
:func:`visiofirm.utils.export_utils.rotated_corners`) and keeps only the
project's classes.

The last number of a row marks a hard object. It is the class's true/false
attribute ``difficult``: for a class without one, rows are written as 0 and
an import drops the mark and says so.
"""

from __future__ import annotations

import contextlib
import logging
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any

from visiofirm.domain import Annotation, AnnotationKind, BBox, ImageRecord
from visiofirm.errors import ValidationFailed
from visiofirm.fields import ClassSchema, load_values
from visiofirm.schemas import RejectedFile
from visiofirm.utils.export_text import one_token
from visiofirm.utils.export_utils import _add_image, _context, rotated_corners
from visiofirm.utils.formats import obb_from_corners

if TYPE_CHECKING:  # pragma: no cover - typing only
    from visiofirm.db.repository import ProjectRepository

logger = logging.getLogger(__name__)

DIFFICULT = "difficult"


def _dota_line(annotation: Annotation) -> str | None:
    if annotation.kind is not AnnotationKind.OBBOX or annotation.box is None:
        return None
    corners = rotated_corners(annotation)
    if len(corners) != 8:
        return None
    coordinates = " ".join(repr(float(value)) for value in corners)
    difficult = load_values(annotation.attributes).get(DIFFICULT) is True
    return f"{coordinates} {one_token(annotation.label)} {int(difficult)}"


def generate_dota_export(repo: ProjectRepository, splits: dict[str, list[ImageRecord]]) -> BytesIO:
    """DOTA labels and images: ``labelTxt/<stem>.txt`` and ``images/<split>/<name>``."""
    context = _context(repo, splits)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for split_name, records in context.splits.items():
            for record in records:
                name = Path(record.path).name
                _add_image(archive, f"images/{split_name}/{name}", record.path)
                lines = [
                    line for annotation in context.of(record) if (line := _dota_line(annotation)) is not None
                ]
                archive.writestr(
                    f"labelTxt/{Path(name).stem}.txt", "\n".join(lines) + ("\n" if lines else "")
                )
    buffer.seek(0)
    return buffer


def _parse_line(line: str) -> tuple[list[float], str, bool] | None:
    parts = line.split()
    if len(parts) != 10:
        return None
    try:
        corners = [float(token) for token in parts[:8]]
    except ValueError:
        return None
    return corners, parts[8], parts[9] != "0"


def _class_names(files: Iterable[Path]) -> set[str]:
    """Every class the label files name: there is a file per image, and no list of them."""
    names: set[str] = set()
    for path in files:
        with contextlib.suppress(OSError), path.open(encoding="utf-8-sig", errors="replace") as lines:
            names.update(parsed[1] for line in lines if (parsed := _parse_line(line)) is not None)
    return names


def import_dota_files(
    repo: ProjectRepository,
    files: Sequence[Path],
    by_name: Mapping[str, ImageRecord],
    matcher: Any,
    schemas: Mapping[str, ClassSchema],
    rejected: list[RejectedFile] | None = None,
) -> dict[int, list[Annotation]]:
    """Read DOTA label files into oriented boxes keyed by image id."""
    from visiofirm.services.importing import _bump, _ignore_file, _report_skips
    from visiofirm.utils.file_utils import BAD_GEOMETRY, MALFORMED, NO_CLASS, NO_MATCHING_IMAGE
    from visiofirm.utils.formats import apply_attributes, looks_like_dota_line

    pending: dict[int, list[Annotation]] = {}
    by_stem: dict[str, ImageRecord] = {Path(record.path).stem.lower(): record for record in by_name.values()}
    root = Path(files[0]).parent if files else Path(".")
    matcher = matcher.among(sorted(_class_names(files)))
    for path in files:
        filename = str(path.relative_to(root)) if path.is_relative_to(root) else path.name
        try:
            lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError as exc:
            _ignore_file(rejected, filename, f"could not be read: {exc.strerror or exc}")
            continue
        rows = [line for line in lines if line.strip() and not line.lstrip().startswith("#")]
        if rows and not any(looks_like_dota_line(line) for line in rows):
            _ignore_file(rejected, filename, "not a DOTA label file")
            continue
        record = by_stem.get(path.stem.lower())
        counts: dict[str, int] = {}
        imported = unkept = 0
        found: list[Annotation] = []
        total = 0
        for line in rows:
            parsed = _parse_line(line)
            if parsed is None:
                # DOTA 1.0 headers (imagesource:..., gsd:...) are not annotations.
                if ":" not in line:
                    total += 1
                    _bump(counts, MALFORMED)
                continue
            total += 1
            corners, raw_label, difficult = parsed
            label = matcher.match(raw_label)
            if not label:
                _bump(counts, NO_CLASS)
                continue
            if record is None:
                _bump(counts, NO_MATCHING_IMAGE)
                continue
            try:
                (x, y, w, h), rotation = obb_from_corners(corners)
                annotation = Annotation(
                    label=label,
                    kind=AnnotationKind.OBBOX,
                    box=BBox(x, y, w, h),
                    rotation=rotation,
                )
            except (ValueError, ValidationFailed):
                _bump(counts, BAD_GEOMETRY)
                continue
            schema = schemas.get(label)
            found.append(apply_attributes(annotation, {DIFFICULT: difficult}, schema))
            unkept += difficult and not any(d.key == DIFFICULT for d in (schema.attributes if schema else ()))
            imported += 1
        if found and record is not None:
            pending.setdefault(record.image_id, []).extend(found)
        _report_skips(rejected, filename, total, counts, imported=imported)
        if unkept:
            marks = "mark" if unkept == 1 else "marks"
            reason = f"{unkept} difficult {marks} dropped: the class has no true/false attribute 'difficult'"
            logger.warning("%s: %s", filename, reason)
            if rejected is not None:
                rejected.append(RejectedFile(filename=filename, reason=reason))
    return pending


__all__ = ["generate_dota_export", "import_dota_files"]
