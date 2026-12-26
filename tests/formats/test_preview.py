"""What the preview of an upload says of files agrees with what their import does."""

from __future__ import annotations

from pathlib import Path

import pytest

from formats.foreign import FOREIGN
from formats.projects import empty_project
from formats.shapes import CLASSES
from visiofirm.domain import Media
from visiofirm.schemas.uploads import AnnotationSummary
from visiofirm.services.imports.preview import summary_of
from visiofirm.services.imports.project import import_annotations

LATER = "not shown before the import, which reads it if the project's task takes this format"


def _preview(files: dict[str, str], folder: Path) -> AnnotationSummary:
    for name, text in files.items():
        (folder / Path(name).name).write_text(text, encoding="utf-8")
    return summary_of(folder, CLASSES[::-1])


@pytest.mark.parametrize(("kind", "media", "name"), FOREIGN)
def test_a_file_that_an_import_reads_is_not_called_unreadable(
    kind: str, media: Media, name: str, tmp_path: Path
) -> None:
    shown = _preview(FOREIGN[kind, media, name], tmp_path)
    rejected = []
    assert import_annotations(empty_project(kind, media, CLASSES[::-1]), tmp_path, rejected=rejected)
    refused = {file.filename for file in rejected}
    said = {file.filename for file in shown.ignored_files if not file.skipped and LATER not in file.reason}
    assert said <= refused


@pytest.mark.parametrize(
    ("kind", "name", "title"),
    [
        ("box", "LABEL_STUDIO", "Label Studio"),
        ("polygon", "LABELME", "LabelMe"),
        ("box", "CVAT_XML", "XML"),
        ("obb", "DOTA", "DOTA"),
    ],
)
def test_a_format_that_is_not_previewed_is_named(kind: str, name: str, title: str, tmp_path: Path) -> None:
    shown = _preview(FOREIGN[kind, "image", name], tmp_path)
    assert f"{title}: {LATER}" in [file.reason for file in shown.ignored_files]


def test_many_files_of_a_format_are_one_line(tmp_path: Path) -> None:
    files = {f"{n}.json": '{"shapes": [], "imagePath": "a.png"}' for n in range(3)}
    [only] = _preview(files, tmp_path).ignored_files
    assert (only.filename, only.reason) == ("0.json and 2 more", f"LabelMe: {LATER}")
