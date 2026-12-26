"""Files of other programs, with what is broken in them: what is read, and what is said of the rest."""

from __future__ import annotations

import json

import numpy as np
import pytest
from PIL import Image

from formats.foreign import FOREIGN, PLAIN
from formats.golden import compare, names_in
from formats.projects import empty_project
from formats.rows import rows
from formats.shapes import CLASSES
from formats.written import laid_out
from visiofirm.annotypes import all_types
from visiofirm.domain import Media
from visiofirm.services.imports.project import import_annotations


def _read(kind: str, media: Media, folder, caplog) -> str:
    """Every object read, the files refused or read in part, and the warnings in the log."""
    repo = empty_project(kind, media, CLASSES[::-1])
    rejected = []
    caplog.clear()
    images = import_annotations(repo, folder, rejected=rejected)
    parts = [f"{images} pictures or frames"]
    for item, objects in rows(repo).items():
        parts += [f"==== {item}", *(laid_out(row) for row in objects)]
    parts += ["==== refused", *sorted(f"{file.filename}: {file.reason}" for file in rejected)]
    warnings = [entry.getMessage() for entry in caplog.records if entry.name.startswith("visiofirm.")]
    parts += ["==== log", *sorted(warnings)]
    return "\n".join(parts) + "\n"


@pytest.mark.parametrize(("kind", "media", "name"), FOREIGN)
def test_a_foreign_file_is_read_as_it_was(kind: str, media: Media, name: str, tmp_path, caplog) -> None:
    for path, text in FOREIGN[kind, media, name].items():
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    caplog.set_level("WARNING")
    compare(f"read/{kind}-{media}/{name}", _read(kind, media, tmp_path, caplog))


@pytest.mark.parametrize("named", [True, False], ids=["classes.json", "by number"])
def test_a_label_map_is_read_as_it_was(named: bool, tmp_path, caplog) -> None:
    """Numbers 1 and 3 side by side, 9 that no class has and 255 that says nothing."""
    (tmp_path / "labels").mkdir()
    labels = np.zeros((24, 32), dtype=np.uint8)
    for column, number in enumerate((1, 3, 9, 255)):
        labels[2:6, column * 4 : column * 4 + 4] = number
    Image.fromarray(labels).save(tmp_path / "labels" / PLAIN)
    Image.fromarray(labels[:9]).save(tmp_path / "labels" / "nothing drawn.png")  # of another size
    if named:
        names = {1: "=2+3", 3: 'r&d <x>, "1"', 255: "unused"}
        entries = [*({"id": number, "name": name} for number, name in names.items()), {"id": "9"}]
        (tmp_path / "classes.json").write_text(json.dumps(entries), encoding="utf-8")
    caplog.set_level("WARNING")
    name = "MASK" if named else "MASK-without-names"
    compare(f"read/mask-image/{name}", _read("mask", "image", tmp_path, caplog))


def test_every_format_that_is_read_is_here() -> None:
    known = {(kind.key, name) for kind in all_types() for name in kind.importers}
    here = {(kind, name) for kind, _, name in FOREIGN} - {("box", "YOLO-without-names")}
    assert here | {("mask", "MASK")} == known


def test_there_is_no_text_of_a_file_that_is_gone() -> None:
    here = {f"{kind}-{media}/{name}" for kind, media, name in FOREIGN}
    assert names_in("read") == here | {"mask-image/MASK", "mask-image/MASK-without-names"}
