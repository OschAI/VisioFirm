"""The files of metadata beside an upload: which shapes are read, what they say of which item, and what is refused."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from conftest import ensure_organisation

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.errors import LimitExceeded, ValidationFailed
from visiofirm.services.responses import answers, metadata, sidecars

ROWS = [{"file": "a.png", "site": "north"}, {"site": "nowhere"}, "no row", {"image": "b.png", "floor": 2}]
OF_ROWS = {"a.png": {"site": "north"}, "b.png": {"floor": 2}}


def _read(folder: Path, name: str, text: str) -> dict[str, dict[str, object]]:
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return sidecars.parse_metadata_file(path)


@pytest.mark.parametrize(
    ("name", "content", "found"),
    [
        ("metadata.json", {"a.png": {"site": "north"}, "note": "x"}, {"a.png": {"site": "north"}}),
        ("metadata.json", ROWS, OF_ROWS),
        ("meta.json", {"items": ROWS}, OF_ROWS),
        ("a.png.meta.json", {"site": {"in": ["x"]}}, {"a.png": {"site": {"in": ["x"]}}}),
        ("a.png.meta.json", {"items": ROWS}, OF_ROWS),
        ("a.png.meta.json", {"items": [1], "x": 2}, {"a.png": {"items": [1], "x": 2}}),
        ("a.png.meta.json", ROWS, OF_ROWS),
    ],
)
def test_the_shapes_of_json(tmp_path: Path, name: str, content: object, found: dict[str, object]) -> None:
    assert _read(tmp_path, name, json.dumps(content)) == found


@pytest.mark.parametrize(
    ("name", "text", "found"),
    [
        ("metadata.csv", "\ufeffFile , site ,floor\na.png, north ,\n,south,1\nb.png,,2,3\n", OF_ROWS),
        ("a.meta.csv", "site,floor\nnorth,\n", {"a": {"site": "north"}}),
        ("a.meta.csv", "site,floor\n,\n", {}),
        ("a.meta.csv", "site,floor\n", {}),
        ("metadata.csv", "", {}),
    ],
)
def test_the_shapes_of_csv(tmp_path: Path, name: str, text: str, found: dict[str, dict[str, object]]) -> None:
    texts = {item: {key: str(value) for key, value in meta.items()} for item, meta in found.items()}
    assert _read(tmp_path, name, text) == texts


@pytest.mark.parametrize(
    ("name", "text", "reason"),
    [
        ("metadata.csv", "site,floor\nnorth,1\n", "A metadata CSV needs a filename column"),
        ("metadata.json", "{no", "Metadata JSON could not be read"),
        ("metadata.json", '"a"', "A metadata JSON file is an object of filename -> metadata or a list"),
        ("metadata.json", json.dumps({"a.png": {"": 1}}), "Metadata keys are 1 to 64 characters"),
        ("metadata.json", json.dumps({"a.png": {"k" * 65: 1}}), "Metadata keys are 1 to 64 characters"),
        ("metadata.json", json.dumps([{"file": "a.png"} | dict.fromkeys(map(str, range(201)), 1)]), "200"),
    ],
)
def test_what_is_refused(tmp_path: Path, name: str, text: str, reason: str) -> None:
    with pytest.raises(ValidationFailed, match=reason) as refused:
        _read(tmp_path, name, text)
    assert refused.value.context["file"] == name


@pytest.mark.parametrize(
    ("name", "one"),
    [
        ("metadata.json", True),
        ("META.CSV", True),
        ("a.png.meta.json", True),
        ("a.Meta.csv", True),
        ("a.json", False),
        ("labels.csv", False),
    ],
)
def test_which_files_they_are(name: str, one: bool) -> None:
    assert sidecars.is_meta_file(Path(name)) is one


def test_an_item_is_found_by_its_name_or_by_a_stem_that_only_it_has(tmp_path: Path) -> None:
    name = f"side-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        tmp_path / name, name=name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    repo.images.add([(str(repo.images.path(file)), 8, 8) for file in ("a.png", "b.png", "c.png", "c.jpg")])
    given = {"sub/a.png": {"n": 1}, "b": {"n": 2}, "c": {"n": 3}, "d.png": {"n": 4}}
    assert metadata.apply_upload_metadata(repo, given) == 2
    assert metadata.apply_upload_metadata(repo, {}) == 0
    ids = repo.images.ids_named(["a.png", "b.png", "c.png", "c.jpg"])
    stored = {file: answers.get_response(repo, item).meta for file, item in ids.items()}
    assert stored == {"a.png": {"n": 1}, "b.png": {"n": 2}, "c.png": {}, "c.jpg": {}}


def test_a_picture_with_a_hash_in_its_name_is_found(tmp_path: Path) -> None:
    name = f"side-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        tmp_path / name, name=name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    repo.images.add([(str(repo.images.path("a#1.png")), 8, 8)])
    assert metadata.apply_upload_metadata(repo, {"a#1.png": {"n": 1}}) == 1


@pytest.mark.parametrize("name", ["metadata.json", "metadata.csv"])
def test_a_file_that_is_no_utf_8_is_refused(tmp_path: Path, name: str) -> None:
    (tmp_path / name).write_bytes("file,site\na.png,café\n".encode("latin-1"))
    with pytest.raises(ValidationFailed, match="could not be read") as refused:
        sidecars.parse_metadata_file(tmp_path / name)
    assert refused.value.context["file"] == name


def test_a_cell_too_long_for_the_reader_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailed, match="Metadata CSV could not be read"):
        _read(tmp_path, "metadata.csv", f"file,note\na.png,{'x' * 200_000}\n")


def test_json_with_a_mark_of_its_encoding_is_read(tmp_path: Path) -> None:
    assert _read(tmp_path, "metadata.json", "\ufeff" + json.dumps(ROWS)) == OF_ROWS


@pytest.mark.parametrize("levels", [600, 200_000])
def test_json_nested_too_deep_is_refused_by_name(tmp_path: Path, levels: int) -> None:
    with pytest.raises(LimitExceeded, match="nested") as refused:
        _read(tmp_path, "metadata.json", '{"a.png": {"n": ' + "[" * levels + "]" * levels + "}}")
    assert refused.value.context["file"] == "metadata.json"
    assert refused.value.status_code == 422
