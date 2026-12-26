"""Files that are broken, empty, of another encoding or full of nonsense: refused or read in part, and named.

Every file that a format is read from is spoiled in each of these ways. An import never ends with an unexpected
error, never keeps a number that is none, and says of every file why nothing of it was used.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from formats.foreign import FOREIGN
from formats.projects import empty_project
from formats.shapes import CLASSES
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Media
from visiofirm.services.imports.preview import summary_of
from visiofirm.services.imports.project import import_annotations

SPOILED: dict[str, Callable[[str], bytes]] = {
    "empty": lambda text: b"",
    "blank": lambda text: b" \r\n\t\n",
    "a picture": lambda text: b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 8,
    "zeros": lambda text: bytes(4096),
    "cut off": lambda text: text.encode()[: len(text) * 2 // 3],
    "too deep": lambda text: b"[" * 200_000,
    "too deep an object": lambda text: b'{"a":' * 200_000,
    "too deep XML": lambda text: b"<annotations>" + b"<a>" * 200_000,
    "an entity": lambda text: (
        b'<!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/hosts">]><annotations>&x;</annotations>'
    ),
    "a number too long": lambda text: b'{"images": [' + b"9" * 5000 + b"]}",
    "one line": lambda text: text.replace("\n", " ").encode(),
}
# A label file of plain text may be empty, and lines that are none are counted in the log.
NOTHING_LEFT = SPOILED.keys() - {"cut off", "an entity", "one line"}
SAME: dict[str, Callable[[str], bytes]] = {
    "UTF-8 with a mark": lambda text: text.encode("utf-8-sig"),
    "UTF-16": lambda text: text.encode("utf-16"),
    "UTF-16 big-endian": lambda text: b"\xfe\xff" + text.encode("utf-16-be"),
    "Windows line ends": lambda text: text.replace("\n", "\r\n").encode(),
}
VALUES: tuple[object, ...] = (
    None,
    True,
    -1,
    1e308,
    10**400,
    math.nan,
    math.inf,
    "",
    "x",
    "NaN",
    "\0\ud800",
    [],
    [[]],
    [None],
    {},
    {"a": {}},
)
FORMATS = [key for key in FOREIGN if key[2] != "YOLO-without-names"]


def _write(files: dict[str, str], folder: Path, written: Callable[[str], bytes]) -> Path:
    for name, text in files.items():
        (folder / name).parent.mkdir(exist_ok=True, parents=True)
        (folder / name).write_bytes(written(text))
    return folder


def _is_sound(repo: ProjectRepository) -> bool:
    """Whether every number that was stored is one, and near the picture."""
    rows = [row for record in repo.images.all() for row in repo.annotations.rows(record.image_id)]
    numbers = [value for row in rows for value in row.values() if isinstance(value, float)]
    return all(abs(value) < 1e9 for value in numbers) and "e+" not in str([r["geometry"] for r in rows])


def _objects(repo: ProjectRepository) -> list[list[dict[str, object]]]:
    ours = ("id", "run_id", "task_id", "created_at", "updated_at", "track_id")
    return [
        [{k: v for k, v in row.items() if k not in ours} for row in repo.annotations.rows(record.image_id)]
        for record in repo.images.all()
    ]


@pytest.mark.parametrize(("kind", "media", "name"), FORMATS)
def test_a_spoiled_file_is_named(kind: str, media: Media, name: str, tmp_path: Path) -> None:
    repo = empty_project(kind, media, CLASSES[::-1])
    whole = {file for file in FOREIGN[kind, media, name] if not file.lower().endswith(".txt")}
    for how, spoil in SPOILED.items():
        folder, rejected = _write(FOREIGN[kind, media, name], tmp_path / how, spoil), []
        summary_of(folder, CLASSES)
        import_annotations(repo, folder, rejected=rejected)
        assert _is_sound(repo), how
        if how in NOTHING_LEFT:
            assert whole <= {file.filename for file in rejected if file.reason}, how


@pytest.mark.parametrize(("kind", "media", "name"), FORMATS)
def test_another_encoding_reads_the_same(kind: str, media: Media, name: str, tmp_path: Path) -> None:
    found = {}
    for how, written in {"plain": str.encode, **SAME}.items():
        repo = empty_project(kind, media, CLASSES[::-1])
        import_annotations(repo, _write(FOREIGN[kind, media, name], tmp_path / how, written))
        found[how] = _objects(repo)
    assert any(found["plain"])
    assert [how for how, objects in found.items() if objects != found["plain"]] == []


def test_text_of_an_unknown_encoding_is_read_and_said(tmp_path: Path) -> None:
    (tmp_path / "plain.txt").write_bytes("2,3,12,3,12,13,2,13,Café".encode("latin-1"))
    repo, rejected = empty_project("text_region", "image", ["text"]), []
    assert import_annotations(repo, tmp_path, rejected=rejected) == 1
    assert [(file.filename, file.reason) for file in rejected] == [
        ("plain.txt", "the file is not UTF-8: characters that could not be read were replaced")
    ]


def test_xml_is_read_in_the_encoding_that_it_names(tmp_path: Path) -> None:
    text = (
        '<?xml version="1.0" encoding="ISO-8859-1"?><annotations><image name="plain.png">'
        '<box label="Café" xtl="1" ytl="1" xbr="9" ybr="9"/></image></annotations>'
    )
    (tmp_path / "a.xml").write_bytes(text.encode("latin-1"))
    assert import_annotations(empty_project("box", "image", ["Café"]), tmp_path) == 1


def _with_nonsense(document: object, nonsense: object) -> Iterator[object]:
    """The document with one of its values after the other replaced."""
    yield nonsense
    if isinstance(document, dict):
        for key, value in document.items():
            yield from ({**document, key: other} for other in _with_nonsense(value, nonsense))
    elif isinstance(document, list):
        for place, value in enumerate(document[:4]):
            for other in _with_nonsense(value, nonsense):
                yield [*document[:place], other, *document[place + 1 :]]


JSON = [key for key in FORMATS if any(name.endswith(".json") for name in FOREIGN[key])]


@pytest.mark.parametrize(("kind", "media", "name"), JSON)
def test_nonsense_anywhere_in_json(
    kind: str, media: Media, name: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    text = next(text for file, text in FOREIGN[kind, media, name].items() if file.endswith(".json"))
    spoiled = (document for value in VALUES for document in _with_nonsense(json.loads(text), value))
    for number, document in enumerate(spoiled):
        (tmp_path / f"{number}.json").write_text(json.dumps(document), encoding="utf-8")
    repo = empty_project(kind, media, CLASSES[::-1])
    summary_of(tmp_path, CLASSES)
    import_annotations(repo, tmp_path, rejected=[])
    assert _is_sound(repo)
    caplog.text.encode()  # what is logged can be written anywhere, half a surrogate pair nowhere
