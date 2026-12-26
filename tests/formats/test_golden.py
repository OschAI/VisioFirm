"""Every format an export can be written as, compared with the files under ``golden``.

There is a project for each annotation type and medium, and a text for each format with all that is in the
archive.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from formats.golden import compare, names_in
from formats.projects import inputs, places, seeded
from formats.whole import WHOLE
from formats.written import written
from visiofirm.annotypes import all_types, export_formats
from visiofirm.db.repository import ProjectRepository
from visiofirm.exporter import VFExporter
from visiofirm.services.scenes import support

WHOLE_PROJECT = ("VISIOFIRM_JSONL", "VISIOFIRM_PARQUET")
# One picture in each of the first two, none in the third; the one of "hold" keeps to it.
SPLITS = {"split_choices": ["train", "val", "test"], "split_ratios": {"train": 50, "val": 50, "test": 0}}
# What the videos' formats can be asked for besides.
VIDEO_OPTIONS = {
    "COCO_VIDEO": ({"extract_frames": True},),
    "MOT": ({"extract_frames": True},),
    "MASK_SEQUENCE": ({"extract_frames": True, "semantic": True},),
}


@dataclass(frozen=True)
class Case:
    project: str
    format: str
    options: dict[str, object] = field(default_factory=dict, hash=False)

    @property
    def name(self) -> str:
        flags = "".join(f"+{name}" for name, value in self.options.items() if value is True)
        return f"{self.project}/{self.format}{flags}"


def _cases() -> Iterator[Case]:
    for kind in all_types():
        for media in ("image", "scene", "video"):
            formats = export_formats(kind, media) if media in kind.media else []
            for name in (*formats, *(("VISIOFIRM_JSONL",) if formats and media != "scene" else ())):
                options = {} if media == "video" else SPLITS
                yield Case(f"{kind.key}-{media}", name, options)
                for asked in VIDEO_OPTIONS.get(name, ()) if media == "video" else ():
                    yield Case(f"{kind.key}-{media}", name, asked)
    for project in WHOLE:
        for name in WHOLE_PROJECT:
            yield Case(project, name)
    yield Case("everything-image", "tasks", {"tasks": {"box": "YOLO", "weather": "CSV"}, **SPLITS})


CASES = list(_cases())


@pytest.fixture(scope="module")
def project() -> Callable[[str], ProjectRepository]:
    made: dict[str, ProjectRepository] = {}

    def get(name: str) -> ProjectRepository:
        if name not in made:
            made[name] = WHOLE[name]() if name in WHOLE else seeded(*name.split("-"))
        return made[name]

    return get


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name.replace("/", "-"))
def test_an_export_is_what_it_was(case: Case, project, tmp_path) -> None:
    if case.project.endswith("scene") and support.missing_modules():
        pytest.skip("the scenes extra is not installed")
    if case.format == "VISIOFIRM_PARQUET":
        pytest.importorskip("pyarrow")
    repo = project(case.project)
    asked = None if "tasks" in case.options else case.format
    archive = Path(VFExporter(project=repo, path=str(tmp_path), format=asked, **case.options).export())
    compare(f"written/{case.name}", f"{archive.name}\n{written(archive, inputs(repo), places(repo))}")


def test_there_is_no_text_of_a_format_that_is_gone() -> None:
    assert names_in("written") == {case.name for case in CASES}
