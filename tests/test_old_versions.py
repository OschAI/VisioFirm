"""Versions that 1.6.1 and the 2.0.0 beta made read, compare, export and merge as they did, and an undo brings back what it did.

``tests/v161/versions_*.zip`` were made by running those (see ``tests/v161/generate_versions.py``).
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from v161.unpacked import HEAD_OF_1_6_1, HEAD_OF_THE_BETA, HERE, ask, database_of, unpack

HEADS = {"1_6_1": HEAD_OF_1_6_1, "beta": HEAD_OF_THE_BETA}
FOLDERS = {"1_6_1": ["Boxes", "Outlines"], "beta": ["Boxes", "Outlines", "Tasks"]}
EACH = [(version, folder) for version, folders in FOLDERS.items() for folder in folders]


@pytest.fixture(scope="module")
def answers(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[dict, dict]]:
    """What each version said, and what this one does."""
    said = {}
    for version, head in HEADS.items():
        name = f"versions_{version}.zip"
        with zipfile.ZipFile(HERE / name) as install:
            expected = json.loads(install.read("expected.json"))
        cache: Path = unpack(name, tmp_path_factory.mktemp(f"versions{version}"))
        with database_of(cache, head) as url:
            now = ask("look_at_versions.py", cache, url, expected["key"], *FOLDERS[version])
        said[version] = (expected, now)
    return said


@pytest.mark.parametrize("part", ["annotations", "diffs", "logs", "exports"])
@pytest.mark.parametrize(("version", "folder"), EACH)
def test_a_version_answers_as_it_did(
    answers: dict[str, tuple[dict, dict]], version: str, folder: str, part: str
) -> None:
    then, now = answers[version]
    assert _untasked(now["before"][folder][part]) == _untasked(then["before"][folder][part])


@pytest.mark.parametrize("part", ["conflicts", "applied", "merged", "undone", "restored"])
@pytest.mark.parametrize(("version", "folder"), EACH)
def test_a_merge_and_an_undo_bring_back_what_they_did(
    answers: dict[str, tuple[dict, dict]], version: str, folder: str, part: str
) -> None:
    then, now = answers[version]
    assert now["after"][folder][part] == then["after"][folder][part]


def _untasked(answer: object) -> object:
    """Without the task of each object, which those versions named for some alone."""
    if isinstance(answer, dict):
        return {key: _untasked(value) for key, value in answer.items() if key != "task"}
    if isinstance(answer, list):
        return [_untasked(one) for one in answer]
    return answer
